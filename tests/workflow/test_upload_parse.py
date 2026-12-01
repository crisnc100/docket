"""An upload through the real workflow and the contained parser (plan PR 2: U4, U5, U8, and
one attempt per parse)."""

import asyncio
import os
import subprocess
import sys
import threading
import uuid
from collections import Counter

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from temporalio.client import Client
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment
from temporalio.worker import Worker

from docket import activities as activities_module
from docket.activities import Activities
from docket.config import load_records
from docket.db import Document, Event
from docket.ingress import Ingress
from docket.parser import Parsed, ParseQueue
from docket.workflows import FileDocumentWorkflow
from tests.sandboxes import make_sandbox
from tests.upload_pdfs import text_pdf

TEMPORAL = "localhost:7233"


class CountingModel:
    def __init__(self):
        self.calls = []

    async def call(self, *, activity, schema, **kwargs):
        self.calls.append(activity)
        raise AssertionError("An upload must never reach the model in PR 2")


@pytest.fixture()
def queued(runtime):
    runtime.settings = runtime.settings.model_copy(
        update={"docket_task_queue": "upload-" + uuid.uuid4().hex}
    )
    return runtime


async def final(engine, document_id: str, statuses: set[str], seconds: float = 60) -> Document:
    for _ in range(int(seconds / 0.1)):
        with Session(engine) as session:
            document = session.get(Document, uuid.UUID(document_id))
            if document is not None and document.status in statuses:
                return document
        await asyncio.sleep(0.1)
    raise AssertionError(f"Document {document_id} never reached {statuses}")


def steps(engine, document_id: str) -> dict[str, dict]:
    with Session(engine) as session:
        return {
            event.step: event.detail
            for event in session.scalars(
                select(Event).where(Event.document_id == uuid.UUID(document_id))
            )
        }


def worker(runtime, client: Client, activities: Activities | None = None) -> Worker:
    return Worker(
        client,
        task_queue=runtime.settings.docket_task_queue,
        workflows=[FileDocumentWorkflow],
        activities=(activities or Activities(runtime)).registered(),
    )


# U4


async def test_the_longest_text_the_parser_can_return_is_held_input_too_large(queued, monkeypatch):
    model = CountingModel()
    monkeypatch.setattr(queued, "gateway", lambda request: model)
    longest = "\U0010ffff" * 64_001

    async def maximal(content):
        return Parsed(longest, 1)

    monkeypatch.setattr(activities_module, "contained_parse", maximal)
    sandbox_id, _ = make_sandbox(queued.engine)
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        document_id = await Ingress(queued, client).submit(
            text_pdf([["any"]]), "upload.pdf", source="upload", sandbox=sandbox_id
        )
        document = await final(queued.engine, document_id, {"needs_review", "failed"})
    # It went through every step's payload, Temporal's 2 MB limit included, and matching
    # refused it whole rather than reading a cut text.
    assert (document.status, document.status_reason) == ("needs_review", "input_too_large")
    assert steps(queued.engine, document_id)["extract"]["characters"] == 64_001
    assert model.calls == []


# U8


async def test_an_upload_naming_a_sample_unit_gets_no_candidates_and_no_model_call(
    queued, monkeypatch
):
    model = CountingModel()
    monkeypatch.setattr(queued, "gateway", lambda request: model)
    records = load_records()
    surnames = Counter(name.split()[-1] for record in records for name in record.current_tenants)
    surname = surnames.most_common(1)[0][0]
    unit = next(record for record in records if record.record_id == "UNIT-0042")
    lines = [f"Lease for {unit.record_id}", unit.address, f"Tenant: Pat {surname}"]
    # The same text on the samples' path finds the unit, so the empty list is the upload's
    # doing.
    control = Activities(queued)
    monkeypatch.setattr(control, "event", lambda *args: None)
    stage = {"text": "\n".join(lines), "request": {"filename": "x.pdf", "source": "sample"}}
    stage = await ActivityEnvironment().run(control.shortlist, stage)
    assert unit.record_id in [item["record_id"] for item in stage["candidates"]]
    sandbox_id, _ = make_sandbox(queued.engine)
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        document_id = await Ingress(queued, client).submit(
            text_pdf([lines]), "upload.pdf", source="upload", sandbox=sandbox_id
        )
        document = await final(queued.engine, document_id, {"needs_review", "failed", "filed"})
    events = steps(queued.engine, document_id)
    assert events["extract"]["characters"] > 0
    assert events["shortlist"]["candidates"] == []
    assert document.status == "needs_review"
    assert model.calls == []


class UnstartedTemporal:
    async def start_workflow(self, *args, **kwargs):
        pass


async def test_an_upload_of_a_samples_exact_bytes_gets_its_own_document_and_the_upload_path(
    queued, monkeypatch
):
    model = CountingModel()
    monkeypatch.setattr(queued, "gateway", lambda request: model)
    parsed = []

    async def counted(content):
        parsed.append(content)
        return await real_parse(content)

    real_parse = activities_module.contained_parse
    monkeypatch.setattr(activities_module, "contained_parse", counted)
    unit = next(record for record in load_records() if record.record_id == "UNIT-0042")
    content = text_pdf([[f"Lease for {unit.record_id}", unit.address]])
    sandbox_id, _ = make_sandbox(queued.engine)
    # The sample is stored and its workflow not yet run, as when it is still in progress.
    sample_id = await Ingress(queued, UnstartedTemporal()).submit(
        content, "lease.pdf", source="sample", sandbox=sandbox_id
    )
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        document_id = await Ingress(queued, client).submit(
            content, "upload.pdf", source="upload", sandbox=sandbox_id
        )
        document = await final(queued.engine, document_id, {"needs_review", "failed", "filed"})
    assert document_id != sample_id
    with Session(queued.engine) as session:
        received = session.scalar(
            select(Event.detail).where(Event.idem_key == f"{document_id}:received")
        )
    assert received["workflow_input"]["source"] == "upload"
    assert parsed == [content]
    events = steps(queued.engine, document_id)
    assert "parse_started" in events
    assert events["shortlist"]["candidates"] == []
    assert document.status == "needs_review"
    assert model.calls == []


# One attempt per parse


def received(engine, source: str = "upload") -> dict:
    """A document row and the stage its extract step gets, without a workflow."""
    sandbox_id, _ = make_sandbox(engine)
    with Session(engine) as session, session.begin():
        document_id = session.execute(
            insert(Document)
            .values(
                id=uuid.uuid4(),
                sandbox_id=sandbox_id,
                mode="act",
                run_id="live",
                content_hash=uuid.uuid4().hex,
                status="received",
            )
            .returning(Document.id)
        ).scalar_one()
    return {
        "request": {
            "document_id": str(document_id),
            "raw_key": "unused",
            "filename": "upload.pdf",
            "source": source,
        }
    }


async def test_a_full_queue_raises_a_retryable_busy_error_before_any_parse(queued, monkeypatch):
    activities = Activities(queued)
    activities.parse_queue = ParseQueue(0)
    monkeypatch.setattr(activities_module, "PARSE_QUEUE_WAIT", 0.2)

    async def never(content):
        raise AssertionError("A queued upload must not parse")

    monkeypatch.setattr(activities_module, "contained_parse", never)
    stage = received(queued.engine)
    with pytest.raises(ApplicationError) as busy:
        await ActivityEnvironment().run(activities.extract, stage)
    assert busy.value.type == "ParserBusy"
    assert not busy.value.non_retryable
    assert busy.value.__cause__ is None
    assert "parse_started" not in steps(queued.engine, stage["request"]["document_id"])


async def test_a_samples_pypdf_error_is_not_chained_into_the_failure(queued, monkeypatch):
    monkeypatch.setattr(queued, "read", lambda key: b"%PDF-1.7 SECRET-BYTES-FROM-THE-FILE")
    stage = received(queued.engine, source="sample")
    with pytest.raises(ApplicationError) as rejected:
        await ActivityEnvironment().run(Activities(queued).extract, stage)
    assert rejected.value.type == "DocumentRejected"
    assert rejected.value.details == ("corrupt",)
    assert rejected.value.__cause__ is None


# U5


async def test_a_worker_killed_mid_parse_leaves_parse_limit_and_never_parses_again(
    queued, monkeypatch
):
    with queued.engine.connect() as connection:
        schema = connection.exec_driver_sql("select current_schema()").scalar_one()
    url = make_url(queued.settings.database_url)
    environment = os.environ | {
        "DATABASE_URL": url.update_query_dict(
            {"options": "-csearch_path=" + schema}
        ).render_as_string(hide_password=False),
        "DOCKET_TASK_QUEUE": queued.settings.docket_task_queue,
        "S3_BUCKET": queued.settings.s3_bucket,
        "DOCKET_FAILPOINT": "parse.child_started",
    }
    sandbox_id, _ = make_sandbox(queued.engine)
    client = await Client.connect(TEMPORAL)
    # A plain one-page file, which the parser reads in well under a second when it runs.
    document_id = await Ingress(queued, client).submit(
        text_pdf([["A readable lease"]]), "upload.pdf", source="upload", sandbox=sandbox_id
    )
    crashed = subprocess.run(
        [sys.executable, "-m", "docket.worker"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert crashed.returncode == 137, crashed.stdout + crashed.stderr
    assert "DOCKET_FAILPOINT fired parse.child_started" in crashed.stdout
    with Session(queued.engine) as session:
        started = session.scalar(
            select(func.count()).where(
                Event.document_id == uuid.UUID(document_id), Event.step == "parse_started"
            )
        )
    assert started == 1

    parses = []

    async def counted(content):
        parses.append(content)
        raise AssertionError("The retry must not start a second child")

    monkeypatch.setattr(activities_module, "contained_parse", counted)
    async with worker(queued, client):
        # The dead attempt's heartbeat times out after 10 seconds before the retry runs.
        document = await final(queued.engine, document_id, {"rejected", "failed"}, 90)
    assert (document.status, document.status_reason) == ("rejected", "parse_limit")
    assert parses == []
    assert steps(queued.engine, document_id)["extract"]["rejected"] == "parse_limit"


async def test_two_overlapping_attempts_parse_an_upload_once(queued, monkeypatch):
    stage = received(queued.engine)
    both_read = threading.Barrier(2, timeout=10)

    # The file is read after begin() and before the parse is claimed, so holding both reads
    # here puts both attempts past begin() before either claims.
    def read(key):
        both_read.wait()
        return b"%PDF-"

    calls = []

    async def counted(content):
        calls.append(content)
        return Parsed(pages=1, text="text")

    monkeypatch.setattr(queued, "read", read)
    monkeypatch.setattr(activities_module, "contained_parse", counted)
    activities = Activities(queued)
    results = await asyncio.gather(
        *(
            ActivityEnvironment().run(activities.extract, {"request": dict(stage["request"])})
            for _ in range(2)
        )
    )
    assert len(calls) == 1
    assert sorted(result.get("rejected") or "parsed" for result in results) == [
        "parse_limit",
        "parsed",
    ]
