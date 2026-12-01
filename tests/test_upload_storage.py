"""U9: no route hands an uploaded file back, and the server never learns its name. Runs the
real ingress against the S3 store, with Temporal recorded."""

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from docket.db import DocumentSource, Event
from docket.review_access import BETA_ROUTES, Access
from docket.sandbox import UNKNOWN_DOCUMENT, raw_key
from docket.uploads import set_uploads
from tests.sandboxes import make_sandbox, sandbox_cookie
from tests.test_beta_gate import BASE, concrete
from tests.test_sandbox_gate import pg_dump
from tests.test_sandbox_routes import RecordingTemporal, beta_app
from tests.test_sandbox_routes import beta_runtime as beta_runtime
from tests.test_sandbox_routes import clean_environment as clean_environment
from tests.test_uploads import ADDRESS, counted


async def test_no_route_returns_an_uploads_bytes_and_its_name_is_never_sent(beta_runtime):
    engine = beta_runtime.engine
    set_uploads(engine, True)
    sandbox_id, token = make_sandbox(engine)
    marker = "DKTUPLOAD" + secrets.token_hex(12)
    content = f"%PDF-1.4\n% {marker}\n".encode()
    name = "jane-doe-lease-" + secrets.token_hex(4)
    visitor = {"Origin": BASE, "Cookie": sandbox_cookie(token), "X-Forwarded-For": "192.0.2.1"}
    temporal = RecordingTemporal()
    async with beta_app(beta_runtime, temporal) as (app, http):
        # Whatever a client adds, the route reads only the body.
        sent = await http.post(
            "/sandbox/documents",
            content=content,
            headers=visitor | {"Content-Disposition": f'attachment; filename="{name}.pdf"'},
        )
        assert sent.status_code == 200, sent.text
        document_id = sent.json()["document_id"]
        assert temporal.started[0].raw_key.startswith(raw_key(sandbox_id, ""))
        stored = beta_runtime.s3.head_object(
            Bucket=beta_runtime.settings.s3_bucket, Key=temporal.started[0].raw_key
        )
        assert stored["Metadata"]["original-filename"] == "upload.pdf"
        # The positive control: the bytes are there for a route to leak, had one served them.
        assert marker.encode() in beta_runtime.read(temporal.started[0].raw_key)
        assert temporal.started[0].filename == "upload.pdf"
        assert temporal.started[0].source == "upload"

        answers = []
        for (method, template), access in BETA_ROUTES.items():
            if access not in {Access.SANDBOX, Access.PUBLIC} or method in {"POST", "DELETE"}:
                continue
            path = concrete(template.replace("{document_id}", document_id))
            response = await http.request(method, path, headers=visitor)
            answers.append((template, response))
        for template, response in answers:
            assert marker.encode() not in response.content, template
        preview = dict(answers)["/documents/{document_id}/file"]
        assert (preview.status_code, preview.json()) == (404, {"detail": UNKNOWN_DOCUMENT})
        status = dict(answers)["/documents/{document_id}"]
        assert status.status_code == 200 and status.json()["filename"] == "upload.pdf"
    with Session(engine) as session:
        assert session.scalar(select(DocumentSource.source)) == "upload"
        received = session.scalar(select(Event.detail).where(Event.step == "received"))
    assert received["workflow_input"]["filename"] == "upload.pdf"
    assert name not in pg_dump(engine)


class FailingTemporal(RecordingTemporal):
    async def start_workflow(self, workflow, request, **kwargs):
        raise RuntimeError("Temporal is down")


async def test_a_stored_upload_keeps_its_slot_when_the_workflow_fails_to_start(beta_runtime):
    engine = beta_runtime.engine
    set_uploads(engine, True)
    sandbox_id, token = make_sandbox(engine)
    visitor = {"Origin": BASE, "Cookie": sandbox_cookie(token), "X-Forwarded-For": ADDRESS}
    async with beta_app(beta_runtime, FailingTemporal()) as (_, http):
        sent = await http.post("/sandbox/documents", content=b"%PDF-1.4\n", headers=visitor)
        assert sent.status_code == 500
    with Session(engine) as session:
        key = session.scalar(select(Event.detail).where(Event.step == "received"))[
            "workflow_input"
        ]["raw_key"]
    # Stored, so reconcile can still parse it, and the slot stays spent.
    assert key.startswith(raw_key(sandbox_id, ""))
    assert beta_runtime.read(key) == b"%PDF-1.4\n"
    assert counted(engine, ADDRESS) == (1, 1)


async def test_an_upload_whose_storage_write_fails_gives_its_slot_back(beta_runtime, monkeypatch):
    engine = beta_runtime.engine
    set_uploads(engine, True)
    sandbox_id, token = make_sandbox(engine)
    visitor = {"Origin": BASE, "Cookie": sandbox_cookie(token), "X-Forwarded-For": ADDRESS}

    def unreachable(*args, **kwargs):
        raise ConnectionError("The object store is unreachable")

    monkeypatch.setattr(beta_runtime.storage, "put_if_absent", unreachable)
    temporal = RecordingTemporal()
    async with beta_app(beta_runtime, temporal) as (_, http):
        sent = await http.post("/sandbox/documents", content=b"%PDF-1.4\n", headers=visitor)
        assert sent.status_code == 500
    assert temporal.started == []
    with Session(engine) as session:
        assert session.scalar(select(Event.id)) is None
    assert counted(engine, ADDRESS) == (0, 0)
