import asyncio
import hashlib
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from docket.db import Document, Event, Payable
from docket.invoices.activities import InvoiceActivities
from docket.invoices.workflow import InvoiceWorkflow
from tests.sandboxes import make_sandbox
from tests.test_beta_gate import beta_settings
from tests.test_sandbox_routes import beta_app, visitor
from tests.workflow.test_beta_samples_workflow import beta_runtime as beta_runtime


class InvoiceMemoryStorage:
    def __init__(self, objects):
        self.objects = objects

    def put_if_absent(self, key, content, digest, **kwargs):
        assert hashlib.sha256(content).hexdigest() == digest
        if key in self.objects:
            assert self.objects[key] == content
            return False
        self.objects[key] = content
        return True


@pytest.mark.parametrize(
    ("case", "reason", "sends"),
    [
        ("clean", None, 20),
        ("vendor_name_variant", None, 20),
        ("multi_page", None, 20),
        ("euro", None, 20),
        ("duplicate", "duplicate", 1),
    ],
)
async def test_invoice_samples_run_under_their_own_cookie(
    beta_runtime, monkeypatch, case, reason, sends
):
    storage = InvoiceMemoryStorage(beta_runtime.storage.objects)
    monkeypatch.setattr(beta_runtime, "storage", storage)
    queue = "payables-" + uuid.uuid4().hex
    beta_runtime.settings = beta_settings(docket_task_queue=queue)
    _, token = make_sandbox(beta_runtime.engine)
    _, other = make_sandbox(beta_runtime.engine)
    async with (
        await WorkflowEnvironment.start_time_skipping() as env,
        Worker(
            env.client,
            task_queue=queue,
            workflows=[InvoiceWorkflow],
            activities=InvoiceActivities(beta_runtime).registered(),
        ),
    ):
        async with beta_app(beta_runtime, env.client) as (_, http):
            for _ in range(sends):
                sent = await http.post(
                    "/beta/payable-samples", headers=visitor(token), json={"case_type": case}
                )
                assert sent.status_code == 200, sent.text
                document_id = sent.json()["document_id"]
                handle = env.client.get_workflow_handle(f"doc-{document_id}")
                status = "held" if reason else "approved"
                assert await asyncio.wait_for(handle.result(), 30) == status

                path = f"/payables/{document_id}"
                detail = await http.get(path, headers=visitor(token))
                assert detail.status_code == 200, detail.text
                body = detail.json()
                assert (body["status"], body["reason"]) == (status, reason)
                assert (body["payload"] is None) is bool(reason)
                assert (await http.get(path, headers=visitor(other))).status_code == 404
                preview = await http.get(f"/documents/{document_id}/file", headers=visitor(token))
                assert preview.status_code == 200 and preview.content.startswith(b"%PDF-")
                with Session(beta_runtime.engine) as session:
                    document = session.get_one(Document, uuid.UUID(document_id))
                    payable = session.get_one(Payable, document.id)
                    assert document.kind == "payable" and document.status == payable.status
                    events = session.scalars(
                        select(Event).where(Event.document_id == document.id).order_by(Event.id)
                    ).all()
                    assert [
                        event.detail["control"] for event in events if "control" in event.detail
                    ] == list(range(1, 15))
                    assert events[-1].step == f"invoice_{status}"
                    if body["payload"]:
                        [stored] = [
                            value
                            for key, value in storage.objects.items()
                            if key.endswith(f"/payload/{payable.payload_hash}.json")
                        ]
                        assert hashlib.sha256(stored).hexdigest() == payable.payload_hash
                        assert body["payload"]["event_id"] == str(payable.event_id)

            if sends == 20:
                extra = await http.post(
                    "/beta/payable-samples", headers=visitor(token), json={"case_type": case}
                )
                assert extra.status_code == 429
