import asyncio
import contextlib
import uuid
from dataclasses import asdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from temporalio import activity
from temporalio.exceptions import ApplicationError

from docket.activities_schema import Classification as Classification
from docket.activities_schema import choice_schema as choice_schema
from docket.config import Category, Signal, load_records
from docket.core.candidates import Candidate, CandidateResult
from docket.core.candidates import shortlist as build_shortlist
from docket.core.extraction import (
    DocumentRejection,
    Rejected,
    extract_document,
    truncate_for_llm,
)
from docket.core.ledger import TERMINAL_STATUSES, append_event, transition
from docket.core.scoring import load_scoring_config, score_choice
from docket.core.storage import StorageConflict, build_key, filing_key
from docket.db import Document, Event, FiledDocument
from docket.failpoints import fire
from docket.llm.errors import UnreadableAnswer
from docket.parser import LIMITS, PARSE_LIMIT, Parsed, ParseQueue, ParserBusy, contained_parse
from docket.prompts import choose_request, choose_units_request, classify_request
from docket.runtime import Runtime
from docket.units import UNITS_UNREADABLE, UnitsUnreadable, building_code, document_units
from docket.workflows import activity_timeout

# A queued upload must leave room for its own parse inside the extract step's deadline.
PARSE_QUEUE_WAIT = activity_timeout("extract").total_seconds() - LIMITS.wall_seconds - 3


# Blocking work must run in a thread: a blocked event loop stops these beats, and
# Temporal retries the activity once the heartbeat timeout passes.
@contextlib.asynccontextmanager
async def heartbeats():
    async def beat():
        while True:
            activity.heartbeat()
            await asyncio.sleep(3)

    task = asyncio.create_task(beat())
    try:
        activity.heartbeat()
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


class Activities:
    def __init__(self, runtime: Runtime):
        self.runtime = runtime
        self.parse_queue = ParseQueue()

    def event(self, stage: dict, step: str, detail: dict) -> None:
        with Session(self.runtime.engine) as session, session.begin():
            append_event(session, uuid.UUID(stage["request"]["document_id"]), step, detail)

    @activity.defn(name="extract")
    async def extract(self, stage: dict) -> dict:
        async with heartbeats():
            if stage["request"].get("source") == "upload":
                return await self.extract_upload(stage)

            def work():
                with Session(self.runtime.engine) as session, session.begin():
                    transition(
                        session,
                        uuid.UUID(stage["request"]["document_id"]),
                        "processing",
                        "workflow_started",
                    )
                try:
                    result = extract_document(self.runtime.read(stage["request"]["raw_key"]))
                except DocumentRejection as exc:
                    # pypdf's own message can quote the file's bytes, so it is not chained
                    # into the failure Temporal stores and the worker logs.
                    raise ApplicationError(
                        str(exc), exc.reason.value, type="DocumentRejected", non_retryable=True
                    ) from None
                if isinstance(result, Rejected):
                    stage["rejected"] = result.reason.value
                else:
                    stage.update(text=result.text, llm_text=result.llm_text)
                self.event(
                    stage,
                    "extract",
                    {"rejected": stage.get("rejected"), "characters": len(stage.get("text", ""))},
                )
                return stage

            return await asyncio.to_thread(work)

    def units(self, stage: dict) -> list:
        """The visitor's units for an upload, as matching records. A failure is permanent
        and says nothing of the units, and its cause is dropped: the failure is stored in
        Temporal and logged by the worker."""
        try:
            return document_units(self.runtime, uuid.UUID(stage["request"]["document_id"]))
        except UnitsUnreadable:
            raise ApplicationError(
                UNITS_UNREADABLE, type="UnitsUnreadable", non_retryable=True
            ) from None

    def claim_parse(self, document_id: uuid.UUID) -> bool:
        with Session(self.runtime.engine) as session, session.begin():
            return append_event(session, document_id, "parse_started", {})

    async def extract_upload(self, stage: dict) -> dict:
        """A visitor's PDF, read once by the contained parser. The parse_started event is
        written before the child starts, so an attempt that finds it knows an earlier one
        died mid-parse, perhaps killed by that very file, and refuses it unread."""
        document_id = uuid.UUID(stage["request"]["document_id"])

        def begin() -> bool:
            with Session(self.runtime.engine) as session, session.begin():
                transition(session, document_id, "processing", "workflow_started")
                return (
                    session.scalar(
                        select(Event.id).where(Event.idem_key == f"{document_id}:parse_started")
                    )
                    is not None
                )

        if await asyncio.to_thread(begin):
            result = None
        else:
            try:
                async with self.parse_queue.slot(PARSE_QUEUE_WAIT):
                    content = await asyncio.to_thread(
                        self.runtime.read, stage["request"]["raw_key"]
                    )
                    # Two overlapping attempts can both pass begin(); only the one whose
                    # insert lands may parse.
                    if await asyncio.to_thread(self.claim_parse, document_id):
                        result = await contained_parse(content)
                    else:
                        result = None
            except ParserBusy:
                # Nothing was parsed, so a retry only queues again.
                raise ApplicationError("Every parse slot is busy", type="ParserBusy") from None
        if isinstance(result, Parsed):
            stage.update(text=result.text, llm_text=truncate_for_llm(result.text))
            detail = {"rejected": None, "characters": len(result.text), "pages": result.pages}
        else:
            stage["rejected"] = result.reason if result is not None else PARSE_LIMIT
            detail = {"rejected": stage["rejected"], "characters": 0, "pages": None}
        await asyncio.to_thread(self.event, stage, "extract", detail)
        return stage

    @activity.defn(name="shortlist")
    async def shortlist(self, stage: dict) -> dict:
        async with heartbeats():

            def work():
                # An upload is matched against the visitor's own units only; the sample
                # units belong to the samples. The units are read here, inside the activity,
                # so their text never enters Temporal: the stage carries only ids and scores.
                records = (
                    self.units(stage)
                    if stage["request"].get("source") == "upload"
                    else load_records()
                )
                result = build_shortlist(
                    records, text=stage["text"], filename=stage["request"]["filename"]
                )
                return records, result

            records, result = await asyncio.to_thread(work)
            stage.update(
                candidates=[asdict(candidate) for candidate in result.candidates],
                conflict=result.conflict,
                explicit_ids=list(result.explicit_ids),
                conflict_record_ids=list(result.conflict_record_ids),
                over_budget=result.over_budget,
                valid_ids=[record.record_id for record in records],
            )
            await asyncio.to_thread(
                self.event,
                stage,
                "shortlist",
                {"candidates": stage["candidates"], "conflict": result.conflict},
            )
            return stage

    @activity.defn(name="classify")
    async def classify(self, stage: dict) -> dict:
        async with heartbeats():
            gateway = self.runtime.gateway(stage["request"])
            try:
                result = await gateway.call(
                    **classify_request(stage["llm_text"]),
                    source=stage["request"]["source"],
                )
            except UnreadableAnswer as exc:
                # The API answered but the category cannot be used, so a person decides.
                # Score sends the document to review whatever the rules say.
                stage.update(
                    category="misc",
                    category_failure_reason=exc.reason,
                    refusal_category=exc.refusal_category,
                )
                detail = {
                    key: stage[key]
                    for key in ("category", "category_failure_reason", "refusal_category")
                }
                await asyncio.to_thread(self.event, stage, "classify", detail)
                return stage
            stage["category"] = result.category.value
            await asyncio.to_thread(self.event, stage, "classify", {"category": stage["category"]})
            return stage

    @activity.defn(name="choose")
    async def choose(self, stage: dict) -> dict:
        async with heartbeats():
            if not stage["candidates"]:
                stage["chosen"] = None
                return stage
            fire("choose.during")
            ids = [candidate["record_id"] for candidate in stage["candidates"]]
            if stage["request"].get("source") == "upload":
                request = choose_units_request(
                    stage["llm_text"], await asyncio.to_thread(self.shortlisted_units, stage, ids)
                )
            else:
                request = choose_request(stage["llm_text"], ids)
            try:
                result = await self.runtime.gateway(stage["request"]).call(
                    **request,
                    source=stage["request"]["source"],
                )
            except UnreadableAnswer as exc:
                # The workflow records the failure and scores with rules; this keeps why.
                detail = {"unreadable_reason": exc.reason, "refusal_category": exc.refusal_category}
                await asyncio.to_thread(self.event, stage, "choose_unreadable", detail)
                raise
            choice = result.model_dump(mode="json")["record_id"]
            stage["chosen"] = None if choice == "none" else choice
            await asyncio.to_thread(self.event, stage, "choose", {"record_id": stage["chosen"]})
            return stage

    def shortlisted_units(self, stage: dict, ids: list[str]) -> list[dict]:
        """Only the shortlisted units go to the model, read afresh from the document's own
        revision. One the shortlist names but the units lack fails closed, so the document
        gets no suggestion."""
        units = {record.record_id: record for record in self.units(stage)}
        if any(record_id not in units for record_id in ids):
            raise ApplicationError(UNITS_UNREADABLE, type="UnitsUnreadable", non_retryable=True)
        return [
            {
                "id": record_id,
                "address": units[record_id].address,
                "tenants": list(units[record_id].current_tenants),
            }
            for record_id in ids
        ]

    @activity.defn(name="score")
    async def score(self, stage: dict) -> dict:
        async with heartbeats():
            candidates = tuple(
                Candidate(
                    item["record_id"],
                    {Signal(key): value for key, value in item["signals"].items()},
                    item["former_tenant_score"],
                    item["building_is_explicit"],
                )
                for item in stage["candidates"]
            )
            shortlist = CandidateResult(
                candidates,
                stage["conflict"],
                tuple(stage["explicit_ids"]),
                tuple(stage["conflict_record_ids"]),
                stage.get("over_budget", False),
            )
            config = load_scoring_config()
            scored = [score_choice(shortlist, item.record_id, config) for item in candidates]
            scored.sort(key=lambda item: item.score, reverse=True)
            result = scored[0] if scored else score_choice(shortlist, None, config)
            # The model's pick is kept only as a suggestion for the reviewer. The rules' top
            # score decides the tier and whether the document files.
            stage["suggested_record_id"] = stage["chosen"]
            stage["chosen"] = result.record_id
            candidate_scores = [
                {
                    "record_id": item.record_id,
                    "score": str(item.score),
                    "tier": item.tier.value,
                    "signals": next(c.signals for c in candidates if c.record_id == item.record_id),
                }
                for item in scored
            ]
            stage.update(
                score=str(result.score),
                tier=result.tier.value,
                decision=result.decision,
                reason=result.reason,
            )
            category_failure = {}
            if stage.get("category_failure_reason"):
                # Not a scoring rule: without a usable category the document cannot be filed
                # correctly, so it waits for a person. Score, tier and threshold are unchanged.
                category_failure = {
                    "rules_decision": result.decision,
                    "rules_reason": result.reason,
                    "category_failure_reason": stage["category_failure_reason"],
                    "refusal_category": stage.get("refusal_category"),
                }
                stage.update(decision="review", reason="category_unreadable")
            suggestion_failure = (
                {"suggestion_failure_reason": stage["suggestion_failure_reason"]}
                if "suggestion_failure_reason" in stage
                else {}
            )
            await asyncio.to_thread(
                self.event,
                stage,
                "score",
                {
                    **{key: stage[key] for key in ["score", "tier", "decision", "reason"]},
                    "rules_top_record_id": result.record_id,
                    "suggested_record_id": stage["suggested_record_id"],
                    **suggestion_failure,
                    **category_failure,
                    "candidates": candidate_scores,
                },
            )
            return stage

    @activity.defn(name="file")
    async def file(self, stage: dict) -> dict:
        async with heartbeats():

            def work():
                request = stage["request"]
                if request["mode"] != "act":
                    raise ApplicationError("Observe mode cannot file", non_retryable=True)
                if not stage.get("manual_approval") and (
                    stage.get("tier") != "strong" or stage.get("decision") != "file"
                ):
                    raise ApplicationError(
                        "Automatic filing requires strong evidence", non_retryable=True
                    )
                with Session(self.runtime.engine) as session:
                    document = session.get(Document, uuid.UUID(request["document_id"]))
                    assert document is not None
                    content_hash, sandbox_id = document.content_hash, document.sandbox_id
                    upload, units_revision = document.upload, document.units_revision
                category = Category(stage["category"])
                if upload and sandbox_id is not None:
                    # A visitor's unit is not in the shipped list, and its text is not
                    # needed: the key is built from the sandbox's building code and the id.
                    # The same file read against new units is a new document filed on its
                    # own, so the revision goes in front and the two keys never collide.
                    record_id = stage["chosen"]
                    key = f"units-{units_revision}/" + filing_key(
                        building_code(sandbox_id), record_id, category, content_hash
                    )
                else:
                    record = next(
                        record for record in load_records() if record.record_id == stage["chosen"]
                    )
                    record_id = record.record_id
                    key = build_key(record, category, content_hash)
                if sandbox_id is not None:
                    # A sandbox's file is never copied: only where it would be filed is
                    # recorded, so deleting the sandbox leaves no second copy behind.
                    key = f"sbx/{sandbox_id}/{key}"
                else:
                    try:
                        self.runtime.storage.put_if_absent(
                            key,
                            self.runtime.read(request["raw_key"]),
                            content_hash,
                            original_filename=request["filename"],
                        )
                    except StorageConflict as exc:
                        raise ApplicationError(
                            str(exc), type="StorageConflict", non_retryable=True
                        ) from exc
                fire("file.after_storage")
                with Session(self.runtime.engine) as session, session.begin():
                    document = session.get(
                        Document,
                        uuid.UUID(request["document_id"]),
                        with_for_update=True,
                        populate_existing=True,
                    )
                    assert document is not None
                    session.execute(
                        insert(FiledDocument)
                        .values(
                            document_id=document.id,
                            sandbox_id=sandbox_id,
                            mode=request["mode"],
                            run_id=request["run_id"],
                            content_hash=content_hash,
                            units_revision=units_revision,
                            record_id=record_id,
                            category=stage["category"],
                            storage_key=key,
                        )
                        .on_conflict_do_nothing(
                            index_elements=[
                                FiledDocument.sandbox_id,
                                FiledDocument.mode,
                                FiledDocument.run_id,
                                FiledDocument.content_hash,
                                FiledDocument.units_revision,
                            ]
                        )
                    )
                    document.record_id, document.category = record_id, stage["category"]
                    document.score = Decimal(stage["score"])
                    append_event(session, document.id, "file", {"key": key})
                    transition(
                        session,
                        document.id,
                        "filed",
                        "review_approved" if stage.get("manual_approval") else "threshold_met",
                    )
                stage["storage_key"] = key
                return stage

            return await asyncio.to_thread(work)

    @activity.defn(name="finalize")
    async def finalize(self, stage: dict) -> dict:
        async with heartbeats():

            def work():
                with Session(self.runtime.engine) as session, session.begin():
                    document = session.get(
                        Document,
                        uuid.UUID(stage["request"]["document_id"]),
                        with_for_update=True,
                        populate_existing=True,
                    )
                    assert document is not None
                    if document.status not in TERMINAL_STATUSES:
                        document.record_id, document.category = (
                            stage.get("chosen"),
                            stage.get("category"),
                        )
                        document.score = Decimal(stage["score"]) if "score" in stage else None
                        transition(session, document.id, stage["terminal"], stage["reason"])
                return stage

            return await asyncio.to_thread(work)

    def registered(self) -> list:
        return [
            self.extract,
            self.classify,
            self.shortlist,
            self.choose,
            self.score,
            self.file,
            self.finalize,
        ]
