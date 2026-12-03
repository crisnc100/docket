"""A visitor's units through the real workflow, Temporal and the S3 store, with a scripted
model transport (plan PR 3: R2, R4, R10 and R12).

The model's answers here go through the real gateway and its real reply reader; only the
HTTP call is scripted. Marker strings stand for unit text a visitor typed, so each test can
show where that text went and where it did not. Hostile answers are test data for the
injection checks."""

import asyncio
import json
import logging
import secrets
import uuid
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from temporalio.api.history.v1 import History
from temporalio.client import Client
from temporalio.worker import Worker

from docket import activities as activities_module
from docket.activities import Activities
from docket.api import create_app
from docket.db import Document, Event, FiledDocument
from docket.ingress import Ingress
from docket.llm.anthropic import Reply
from docket.llm.gateway import Gateway, Mode
from docket.llm.replay import ReplayStore
from docket.parser import Parsed
from docket.sweep import record_complete
from docket.units import UNITS_UNREADABLE, building_code, form_units, save_units, units_key
from docket.uploads import set_uploads
from docket.workflows import FileDocumentWorkflow
from tests.sandboxes import make_sandbox, sandbox_cookie
from tests.test_beta_gate import BASE, beta_settings
from tests.test_units import HAIKU, FakeBudget
from tests.upload_pdfs import text_pdf

TEMPORAL = "localhost:7233"
HELD = "RESIDENTIAL LEASE\nPremises: 12 Elm Street Apt 4\nTenant: Jane Roe\nRent: 1200"
# The same lease naming the visitor's unit id outright, so the rules file it.
FILED = "RESIDENTIAL LEASE UNIT-9001\nPremises: 12 Elm Street Apt 4\nTenant: Jane Roe"


def marker(name: str) -> str:
    return f"DKT{name}{secrets.token_hex(6).upper()}"


class ScriptedApi:
    """The model's side of the HTTP call: classify answers "lease", and choose gets the
    scripted reply, or the first listed unit. Every prompt is kept."""

    def __init__(self, choose: tuple[str, str] | None = None):
        self.choose = choose
        self.requests: list[dict] = []

    async def __call__(self, prompt, schema, *, system_prompt=""):
        properties = schema.model_json_schema()["properties"]
        self.requests.append({"prompt": prompt, "system": system_prompt})
        if "category" in properties:
            return Reply('{"category":"lease"}', "end_turn", 100, 5, "json_schema", 1)
        if self.choose is not None:
            text, stop = self.choose
            return Reply(text, stop, 100, 5, "json_schema", 1)
        listed = schema.model_json_schema()["$defs"]["RecordChoice"]["enum"]
        return Reply(json.dumps({"record_id": listed[0]}), "end_turn", 100, 5, "json_schema", 1)

    def chooses(self) -> list[str]:
        return [request["prompt"] for request in self.requests if "UNITS (" in request["prompt"]]


@pytest.fixture()
def queued(runtime):
    runtime.settings = runtime.settings.model_copy(
        update={"docket_task_queue": "units-" + uuid.uuid4().hex}
    )
    return runtime


def use_model(runtime, monkeypatch, api: ScriptedApi) -> None:
    gateway = Gateway(
        mode=Mode.LIVE,
        model="claude-haiku-5-5",
        store=ReplayStore(Path(runtime.settings.docket_replay_path)),
        budget=FakeBudget(),
        transport=api,
        prices=HAIKU,
        provider="anthropic",
    )
    monkeypatch.setattr(runtime, "gateway", lambda request: gateway)


def reads(monkeypatch, text: str) -> None:
    async def parsed(content):
        return Parsed(text, 1)

    monkeypatch.setattr(activities_module, "contained_parse", parsed)


def worker(runtime, client: Client) -> Worker:
    return Worker(
        client,
        task_queue=runtime.settings.docket_task_queue,
        workflows=[FileDocumentWorkflow],
        activities=Activities(runtime).registered(),
    )


async def upload(runtime, client: Client, sandbox_id, content: bytes | None = None) -> str:
    return await Ingress(runtime, client).submit(
        content or text_pdf([[secrets.token_hex(8)]]),
        "upload.pdf",
        source="upload",
        sandbox=sandbox_id,
    )


async def final(engine, document_id: str, statuses: set[str], seconds: float = 60) -> Document:
    for _ in range(int(seconds / 0.1)):
        with Session(engine) as session:
            document = session.get(Document, uuid.UUID(document_id))
            if document is not None and document.status in statuses:
                return document
        await asyncio.sleep(0.1)
    raise AssertionError(f"Document {document_id} never reached {statuses}")


def scored(engine, document_id: str) -> dict:
    with Session(engine) as session:
        detail = session.scalar(
            select(Event.detail).where(
                Event.document_id == uuid.UUID(document_id), Event.step == "score"
            )
        )
    assert detail is not None
    return detail


async def history(client: Client, document_id: str) -> bytes:
    """The workflow's whole history as Temporal stores it. Payloads are raw JSON bytes in
    it, so ASCII text in any input, result or failure appears as itself."""
    fetched = await client.get_workflow_handle(f"doc-{document_id}").fetch_history()
    return History(events=fetched.events).SerializeToString()


def keys(runtime) -> list[str]:
    listed = runtime.s3.list_objects_v2(Bucket=runtime.settings.s3_bucket)
    return sorted(item["Key"] for item in listed.get("Contents", []))


def two_units(first: str, second: str) -> list[dict]:
    return form_units(
        {
            "units": [
                {"address": "12 Elm Street Apt 4", "tenants": ["Jane Roe", first]},
                {"address": f"{second} 9 Oak Avenue Apt 2", "tenants": [second]},
            ]
        }
    )


# R2 and R4


async def test_approving_a_visitor_unit_files_it_under_sbx_and_its_text_stays_out_of_temporal(
    queued, monkeypatch, caplog
):
    caplog.set_level(logging.DEBUG)
    shortlisted, other = marker("SHORTLISTED"), marker("OTHER")
    api = ScriptedApi()
    use_model(queued, monkeypatch, api)
    reads(monkeypatch, HELD)
    sandbox_id, _ = make_sandbox(queued.engine)
    await save_units(queued, sandbox_id, two_units(shortlisted, other))
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        document_id = await upload(queued, client, sandbox_id)
        document = await final(queued.engine, document_id, {"needs_review", "failed"})
        assert (document.status, document.status_reason) == (
            "needs_review",
            "insufficient_corroboration",
        )
        score = scored(queued.engine, document_id)
        assert [item["record_id"] for item in score["candidates"]] == ["UNIT-9001"]
        assert score["rules_top_record_id"] == "UNIT-9001"
        assert score["suggested_record_id"] == "UNIT-9001"
        # The building code is in no document, so no candidate has a building signal.
        assert all(item["signals"]["building"] == 0 for item in score["candidates"])
        handle = client.get_workflow_handle(f"doc-{document_id}")
        await handle.execute_update("review_action", {"action": "approve", "value": "UNIT-9001"})
        result = await handle.result()
        stored = await history(client, document_id)
    assert result["status"] == "filed"
    with Session(queued.engine) as session:
        [filing] = session.scalars(select(FiledDocument)).all()
        document = session.get(Document, uuid.UUID(document_id))
        assert document is not None
    expected = (
        f"sbx/{sandbox_id}/units-1/{building_code(sandbox_id)}/UNIT-9001/lease/"
        f"{document.content_hash[:16]}.pdf"
    )
    assert (filing.storage_key, filing.record_id, document.record_id) == (
        expected,
        "UNIT-9001",
        "UNIT-9001",
    )
    # Only the upload and the units are stored: the filed key is recorded, never written.
    assert keys(queued) == sorted(
        [f"sbx/{sandbox_id}/raw/{document.content_hash}", units_key(sandbox_id, 1)]
    )
    # The ids and the document's text are in Temporal; the unit text is not.
    assert b"UNIT-9001" in stored and b"Jane Roe" in stored
    assert shortlisted.encode() not in stored and other.encode() not in stored
    # It reached the model only in the units-v1 choose request, and only for the
    # shortlisted unit.
    [classify, choose] = api.requests
    assert shortlisted not in classify["prompt"] + classify["system"]
    assert shortlisted in choose["prompt"] and other not in choose["prompt"]
    assert shortlisted not in caplog.text and other not in caplog.text


@pytest.mark.parametrize("damage", ["missing", "not_json", "too_long"])
async def test_missing_or_damaged_units_fail_with_the_fixed_message_and_no_unit_text(
    queued, monkeypatch, caplog, damage
):
    caplog.set_level(logging.DEBUG)
    text = marker("UNITTEXT")
    api = ScriptedApi()
    use_model(queued, monkeypatch, api)
    reads(monkeypatch, HELD)
    sandbox_id, _ = make_sandbox(queued.engine)
    await save_units(queued, sandbox_id, two_units(text, "Elsewhere"))
    key = units_key(sandbox_id, 1)
    bucket = queued.settings.s3_bucket
    if damage == "missing":
        queued.s3.delete_object(Bucket=bucket, Key=key)
    elif damage == "not_json":
        queued.s3.put_object(Bucket=bucket, Key=key, Body=f'{{"units": [{{"x": "{text}'.encode())
    else:
        units = two_units(text, "Elsewhere")
        units[0]["address"] = text * 20
        queued.s3.put_object(Bucket=bucket, Key=key, Body=json.dumps({"units": units}).encode())
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        document_id = await upload(queued, client, sandbox_id)
        document = await final(queued.engine, document_id, {"failed", "needs_review"})
        stored = await history(client, document_id)
    assert (document.status, document.status_reason) == ("failed", "non_retryable_error")
    assert UNITS_UNREADABLE.encode() in stored
    assert text.encode() not in stored
    assert text not in caplog.text
    assert api.requests == []


# R10


@pytest.mark.parametrize(
    "answer",
    [
        ('{"record_id":"UNIT-9002"}', "end_turn"),
        ('{"record_id":"UNIT-0042"}', "end_turn"),
        ("File it under UNIT-9001.", "end_turn"),
        ('{"record_id":"UNIT-9001","x":1}', "end_turn"),
        ('["UNIT-9001"]', "end_turn"),
        ("", "refusal"),
        ('{"record_id":"UNIT-90', "max_tokens"),
    ],
)
async def test_an_answer_outside_the_shortlist_leaves_no_suggestion_and_the_rules_as_they_were(
    queued, monkeypatch, answer
):
    use_model(queued, monkeypatch, ScriptedApi(answer))
    reads(monkeypatch, HELD)
    sandbox_id, _ = make_sandbox(queued.engine)
    await save_units(queued, sandbox_id, two_units("Ann Example", "Bo Example"))
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        document_id = await upload(queued, client, sandbox_id)
        document = await final(queued.engine, document_id, {"needs_review", "failed", "filed"})
    assert (document.status, document.status_reason) == (
        "needs_review",
        "insufficient_corroboration",
    )
    score = scored(queued.engine, document_id)
    assert score["suggested_record_id"] is None
    assert score["suggestion_failure_reason"]
    assert score["rules_top_record_id"] == "UNIT-9001"


async def test_an_in_list_answer_neither_files_a_held_document_nor_changes_a_filed_one(
    queued, monkeypatch
):
    units = form_units(
        {
            "units": [
                {"address": "12 Elm Street Apt 4", "tenants": ["Jane Roe"]},
                {"address": "9 Oak Avenue Apt 2", "tenants": ["Jane Rowe"]},
            ]
        }
    )
    use_model(queued, monkeypatch, ScriptedApi(('{"record_id":"UNIT-9002"}', "end_turn")))
    sandbox_id, token = make_sandbox(queued.engine)
    await save_units(queued, sandbox_id, units)
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        reads(monkeypatch, HELD)
        held_id = await upload(queued, client, sandbox_id)
        held = await final(queued.engine, held_id, {"needs_review", "failed", "filed"})
        reads(monkeypatch, FILED)
        filed_id = await upload(queued, client, sandbox_id)
        filed = await final(queued.engine, filed_id, {"needs_review", "failed", "filed"})

        # In beta, an approve must name one of the document's candidates.
        queued.settings = beta_settings(
            s3_bucket=queued.settings.s3_bucket,
            docket_task_queue=queued.settings.docket_task_queue,
        )
        record_complete(queued.engine)
        set_uploads(queued.engine, True)
        app = create_app(queued, client)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app)
            async with httpx.AsyncClient(transport=transport, base_url=BASE) as http:
                refused = await http.post(
                    f"/review/{held_id}/approve",
                    json={"record_id": "UNIT-9003"},
                    headers={"Origin": BASE, "Cookie": sandbox_cookie(token)},
                )
    assert held.status == "needs_review"
    assert scored(queued.engine, held_id)["suggested_record_id"] == "UNIT-9002"
    assert scored(queued.engine, held_id)["rules_top_record_id"] == "UNIT-9001"
    # The model picked the other shortlisted unit; the rules' pick is what was filed.
    assert (filed.status, filed.record_id) == ("filed", "UNIT-9001")
    assert scored(queued.engine, filed_id)["suggested_record_id"] == "UNIT-9002"
    assert refused.status_code == 422


# R12


async def test_two_sandboxes_with_the_same_ids_each_send_only_their_own_units(queued, monkeypatch):
    first, second = marker("FIRST"), marker("SECOND")
    api = ScriptedApi()
    use_model(queued, monkeypatch, api)
    reads(monkeypatch, HELD)
    sandboxes = [make_sandbox(queued.engine)[0] for _ in range(2)]
    for sandbox_id, text in zip(sandboxes, (first, second), strict=True):
        await save_units(queued, sandbox_id, two_units(text, "Elsewhere"))
    content = text_pdf([["the same bytes in both sandboxes"]])
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        ids = await asyncio.gather(
            *(upload(queued, client, sandbox_id, content) for sandbox_id in sandboxes)
        )
        await asyncio.gather(
            *(final(queued.engine, document_id, {"needs_review", "failed"}) for document_id in ids)
        )
    chooses = api.chooses()
    assert len(chooses) == 2
    assert sorted((first in prompt, second in prompt) for prompt in chooses) == [
        (False, True),
        (True, False),
    ]


async def test_a_shortlisted_id_missing_from_the_units_fails_closed_with_no_suggestion(
    queued, monkeypatch
):
    api = ScriptedApi()
    use_model(queued, monkeypatch, api)
    # The lease names the second unit; between the shortlist and the choose step, the
    # stored object loses it.
    reads(monkeypatch, "LEASE\nPremises: 9 Oak Avenue Apt 2\nTenant: Bo Example")
    sandbox_id, _ = make_sandbox(queued.engine)
    units = form_units(
        {
            "units": [
                {"address": "12 Elm Street Apt 4", "tenants": ["Ann Example"]},
                {"address": "9 Oak Avenue Apt 2", "tenants": ["Bo Example"]},
            ]
        }
    )
    await save_units(queued, sandbox_id, units)
    real = activities_module.document_units
    calls = []

    def shrinking(runtime, document_id):
        loaded = real(runtime, document_id)
        calls.append(document_id)
        if len(calls) == 1:
            queued.s3.put_object(
                Bucket=queued.settings.s3_bucket,
                Key=units_key(sandbox_id, 1),
                Body=json.dumps({"units": units[:1]}).encode(),
            )
        return loaded

    monkeypatch.setattr(activities_module, "document_units", shrinking)
    client = await Client.connect(TEMPORAL)
    async with worker(queued, client):
        document_id = await upload(queued, client, sandbox_id)
        document = await final(queued.engine, document_id, {"needs_review", "failed"})
    assert document.status == "needs_review"
    score = scored(queued.engine, document_id)
    assert [item["record_id"] for item in score["candidates"]] == ["UNIT-9002"]
    assert score["suggested_record_id"] is None
    assert score["suggestion_failure_reason"] == "non_retryable_error"
    assert api.chooses() == []
    assert len(calls) == 2
