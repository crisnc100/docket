"""Every route classified, and no sandbox-scoped route shows one visitor another's
documents (plan PR 1, S2 and S4)."""

import hashlib
import os
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy.orm import Session

from docket.api import create_app
from docket.corpus import sample_document
from docket.db import Document, Payable
from docket.ingress import Ingress
from docket.review_access import BETA_ROUTES, Access
from docket.runtime import Runtime
from docket.sandbox import raw_key, spent_cookie
from docket.sweep import DELETED, record_complete
from tests.sandboxes import held_in, make_sandbox, sandbox_cookie
from tests.test_beta_gate import BASE, FakeTemporal, beta_settings, route_table, sample_body
from tests.test_uploads import send_raw

PDF = b"%PDF-1.4\n% sandbox route test\n"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("DOCKET_FAILPOINT", "DOCKET_DAILY_BUDGET_USD")):
            monkeypatch.delenv(name)


@pytest.fixture()
def beta_runtime(postgres_engine):
    runtime = Runtime(beta_settings(s3_bucket="sandbox-routes-" + uuid.uuid4().hex))
    runtime.engine.dispose()
    runtime.engine = postgres_engine
    runtime.ensure_bucket()
    # Samples wait for a recent sweep.
    record_complete(postgres_engine)
    try:
        yield runtime
    finally:
        bucket = runtime.settings.s3_bucket
        for item in runtime.s3.list_objects_v2(Bucket=bucket).get("Contents", []):
            runtime.s3.delete_object(Bucket=bucket, Key=item["Key"])
        runtime.s3.delete_bucket(Bucket=bucket)
        runtime.close()


class RecordingTemporal(FakeTemporal):
    namespace = "default"

    def __init__(self):
        super().__init__()
        self.started = []
        self.deleted = []
        self.workflow_service = self

    async def start_workflow(self, workflow, request, **kwargs):
        self.started.append(request)

    async def delete_workflow_execution(self, request, timeout=None):
        self.deleted.append(request.workflow_execution.workflow_id)


class FakeIngress:
    def __init__(self):
        self.sandboxes = []
        self.payable_sandboxes = []

    async def submit(self, content, filename, **kwargs):
        self.sandboxes.append(kwargs.get("sandbox"))
        return str(uuid.uuid4())

    async def submit_payable(self, case_type, sandbox_id, sender):
        self.payable_sandboxes.append(sandbox_id)
        return str(uuid.uuid4())


@asynccontextmanager
async def beta_app(runtime, temporal):
    app = create_app(runtime, temporal)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as http:
            yield app, http


def visitor(token: str | None) -> dict:
    return ({"Cookie": sandbox_cookie(token)} if token else {}) | {"Origin": BASE}


def store(runtime, sandbox_id, content: bytes) -> str:
    digest = hashlib.sha256(content).hexdigest()
    runtime.s3.put_object(
        Bucket=runtime.settings.s3_bucket, Key=raw_key(sandbox_id, digest), Body=content
    )
    return digest


async def test_every_app_route_is_in_the_table_and_the_table_lists_no_other():
    async with beta_app(Runtime(beta_settings()), FakeTemporal()) as (app, _):
        assert set(route_table(app)) == set(BETA_ROUTES)
    # The docs pages are app routes too; the beta serves none of them.
    assert BETA_ROUTES[("GET", "/docs")] == BETA_ROUTES[("GET", "/openapi.json")] == Access.REFUSED


def held_payable(engine, sandbox_id: uuid.UUID) -> uuid.UUID:
    payable_id = uuid.uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            Document(
                id=payable_id,
                sandbox_id=sandbox_id,
                mode="act",
                run_id="live",
                kind="payable",
                status="held",
                content_hash=payable_id.hex * 2,
            )
        )
        session.flush()
        session.add(Payable(document_id=payable_id, status="held", reason="duplicate"))
    return payable_id


async def test_no_sandbox_scoped_route_answers_for_another_visitors_document(beta_runtime):
    engine = beta_runtime.engine
    owner, owner_token = make_sandbox(engine, minutes_left=40)
    other, other_token = make_sandbox(engine)
    expired, expired_token = make_sandbox(engine, minutes_left=-1)
    document = held_in(engine, owner)
    payable_id = held_payable(engine, owner)
    # Its own document, so only the expiry check stands between the cookie and it.
    expired_document = held_in(engine, expired)
    expired_payable = held_payable(engine, expired)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE documents SET content_hash = %s WHERE id = %s",
            (store(beta_runtime, owner, PDF), document),
        )
    temporal = RecordingTemporal()
    called = set()
    async with beta_app(beta_runtime, temporal) as (app, http):
        app.state.ingress = ingress = FakeIngress()

        async def call(method, template, token, document_id=document):
            # Each call is its own browser: only the cookie a test passes is sent.
            http.cookies.clear()
            called.add((method, template))
            path = template.replace("{document_id}", str(document_id))
            if template == "/review/{document_id}/{action}":
                bodies = [("approve", {"record_id": "UNIT-0001"}), ("dismiss", {"reason": "No."})]
                return [
                    await http.post(
                        path.replace("{action}", action), json=body, headers=visitor(token)
                    )
                    for action, body in bodies
                ]
            body = (
                (sample_body() if template == "/beta/samples" else {"case_type": "clean"})
                if method == "POST"
                else None
            )
            return [await http.request(method, path, json=body, headers=visitor(token))]

        def seen(responses):
            return [(response.status_code, response.content) for response in responses]

        with_id = [key for key in BETA_ROUTES if "{document_id}" in key[1]]
        for method, template in with_id:
            assert BETA_ROUTES[method, template] == Access.SANDBOX
            unknown = seen(await call(method, template, owner_token, uuid.uuid4()))
            assert {status for status, _ in unknown} == {404}
            assert {body for _, body in unknown} == {b'{"detail":"Unknown document"}'}
            payable_route = template.startswith("/payables/")
            target = payable_id if payable_route else document
            for token in (other_token, None, expired_token):
                assert seen(await call(method, template, token, target)) == unknown, (
                    template,
                    token,
                )
            expired_target = expired_payable if payable_route else expired_document
            expired_own = seen(await call(method, template, expired_token, expired_target))
            assert expired_own == unknown, template
            owned = await call(method, template, owner_token, target)
            assert all(response.status_code == 200 for response in owned), template
        # Only the owner's two review actions reached Temporal.
        assert [update[0] for update in temporal.updates] == [f"doc-{document}"] * 2

        queues = {}
        for token in (other_token, None, expired_token, owner_token):
            [response] = await call("GET", "/review", token)
            queues[token] = response.json()["items"]
        assert queues[other_token] == queues[None] == queues[expired_token] == []
        assert [item["document_id"] for item in queues[owner_token]] == [str(document)]

        for token in (other_token, None, owner_token):
            [response] = await call("GET", "/payables", token)
            expected = (
                [{"document_id": str(payable_id), "reason": "duplicate"}]
                if token == owner_token
                else []
            )
            assert response.json() == {"items": expected}
        [expired_queue] = await call("GET", "/payables", expired_token)
        assert expired_queue.json() == {"items": []}

        for route in ("/beta/samples", "/beta/payable-samples"):
            options = {
                token: (await call("GET", route, token))[0].json()
                for token in (other_token, None, expired_token, owner_token)
            }
            assert len({str(value) for value in options.values()}) == 1

        # A preview is the same for every visitor, whatever their cookie: a PDF, with no
        # cookie set or dropped, since a preview touches no sandbox.
        for token in (other_token, None, expired_token, owner_token):
            http.cookies.clear()
            shown = await http.get(
                "/beta/samples/preview", params={"case_type": "clean"}, headers=visitor(token)
            )
            assert shown.status_code == 200 and shown.content.startswith(b"%PDF-"), token
            assert "set-cookie" not in shown.headers, token
        called.add(("GET", "/beta/samples/preview"))

        # Uploads answer every visitor alike: off while the switch has no row, before any
        # sandbox is looked up or any body byte read. No cookie is set or cleared, and
        # nothing reaches ingress.
        visitors = (other_token, None, expired_token, owner_token)
        for method, status in (("GET", 200), ("POST", 503)):
            uploads = {
                token: (await call(method, "/sandbox/documents", token))[0] for token in visitors
            }
            assert {response.status_code for response in uploads.values()} == {status}
            assert len({response.content for response in uploads.values()}) == 1, uploads
            assert all("set-cookie" not in response.headers for response in uploads.values())
        assert uploads[owner_token].status_code == 503
        for token in visitors:
            headers = [
                (key.lower().encode(), value.encode()) for key, value in visitor(token).items()
            ]
            status, reads, _ = await send_raw(app, "/sandbox/documents", headers)
            assert (status, reads) == (503, 0), token
        assert ingress.sandboxes == []

        # Units too: every visitor has saved none, and saving is off with the uploads switch,
        # before any sandbox is looked up or started. No cookie is set or cleared.
        for token in visitors:
            [saved] = await call("GET", "/sandbox/units", token)
            assert (saved.status_code, saved.json()) == (200, {"marker": None}), token
            http.cookies.clear()
            put = await http.put(
                "/sandbox/units",
                json={"units": [{"address": "1 Elm St", "tenants": []}]},
                headers=visitor(token),
            )
            assert put.status_code == 503, token
            assert "set-cookie" not in put.headers
        called.add(("PUT", "/sandbox/units"))

        for route in ("/beta/samples", "/beta/payable-samples"):
            posted = {}
            for token in (other_token, None, expired_token, owner_token):
                [posted[token]] = await call("POST", route, token)
            for token in (other_token, None, owner_token):
                assert posted[token].status_code == 200, posted[token].text
            # An expired cookie starts no sandbox: the browser is told to drop it.
            assert posted[expired_token].status_code == 409
            assert posted[expired_token].json()["code"] == "sandbox_ended"
            assert posted[expired_token].headers["set-cookie"] == spent_cookie()
            # A sample lands in the sender's own sandbox, or a new one for a browser with no
            # cookie, never in another's.
            sent_to = ingress.sandboxes if route == "/beta/samples" else ingress.payable_sandboxes
            assert sent_to[0] == other and sent_to[2] == owner
            assert len(set(sent_to)) == 3 and None not in sent_to and expired not in sent_to

        # The countdown is each visitor's own; the owner's sandbox lives 40 minutes.
        left = {
            token: (await call("GET", "/sandbox", token))[0].json()["expires_in"]
            for token in (other_token, None, expired_token, owner_token)
        }
        assert left[None] is None and left[expired_token] is None
        assert 2990 <= left[other_token] <= 3000 and 2390 <= left[owner_token] <= 2400
        # Delete now deletes only the caller's own sandbox.
        for token in (other_token, None, expired_token):
            [response] = await call("DELETE", "/sandbox", token)
            assert response.json() == {"deleted": True, "detail": DELETED}
        assert sorted(temporal.deleted) == sorted(
            [f"doc-{expired_document}", f"doc-{expired_payable}"]
        )
        [payable] = await call("GET", "/payables/{document_id}", owner_token, payable_id)
        assert payable.status_code == 200
        [response] = await call("GET", "/documents/{document_id}", owner_token)
        assert response.status_code == 200
        assert (await call("GET", "/sandbox", owner_token))[0].json()["expires_in"] > 2300

    scoped = {key for key, access in BETA_ROUTES.items() if access == Access.SANDBOX}
    assert called == scoped


async def test_two_sandboxes_with_the_same_bytes_get_two_documents_files_and_previews(
    beta_runtime,
):
    engine = beta_runtime.engine
    first, first_token = make_sandbox(engine)
    second, second_token = make_sandbox(engine)
    sample = sample_document("clean", 7)
    temporal = RecordingTemporal()
    ingress = Ingress(beta_runtime, temporal)
    ids = [
        await ingress.submit(sample.content, sample.filename, source="sample", sandbox=sandbox)
        for sandbox in (first, second)
    ]
    assert len(set(ids)) == 2
    # The same bytes again, in the first sandbox, are the same document.
    again = await ingress.submit(sample.content, sample.filename, source="sample", sandbox=first)
    assert again == ids[0]
    digest = hashlib.sha256(sample.content).hexdigest()
    listed = beta_runtime.s3.list_objects_v2(Bucket=beta_runtime.settings.s3_bucket)
    assert sorted(item["Key"] for item in listed["Contents"]) == sorted(
        [f"sbx/{first}/raw/{digest}", f"sbx/{second}/raw/{digest}"]
    )
    assert [request.raw_key for request in temporal.started[:2]] == [
        f"sbx/{first}/raw/{digest}",
        f"sbx/{second}/raw/{digest}",
    ]
    async with beta_app(beta_runtime, temporal) as (_, http):
        for document_id, token in zip(ids, (first_token, second_token), strict=True):
            preview = await http.get(f"/documents/{document_id}/file", headers=visitor(token))
            assert preview.status_code == 200 and preview.content == sample.content
        crossed = await http.get(f"/documents/{ids[0]}/file", headers=visitor(second_token))
        assert crossed.status_code == 404


async def test_a_preview_whose_file_went_with_its_sandbox_is_a_404(beta_runtime, monkeypatch):
    engine = beta_runtime.engine
    sandbox, token = make_sandbox(engine)
    # Its file was never stored.
    document = held_in(engine, sandbox)
    async with beta_app(beta_runtime, FakeTemporal()) as (_, http):
        path = f"/documents/{document}/file"
        # The document is still there, so its missing file is a storage fault.
        assert (await http.get(path, headers=visitor(token))).status_code == 500
        read = beta_runtime.read

        def deleted_first(key):
            # Delete now taking the sandbox between the lookup and the read.
            with engine.begin() as connection:
                connection.exec_driver_sql("DELETE FROM sandboxes WHERE id = %s", (sandbox,))
            return read(key)

        monkeypatch.setattr(beta_runtime, "read", deleted_first)
        gone = await http.get(path, headers=visitor(token))
    assert gone.status_code == 404 and gone.json() == {"detail": "Unknown document"}
