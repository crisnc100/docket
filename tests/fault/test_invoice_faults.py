import asyncio
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session
from temporalio.client import Client

from docket.db import Event, Payable
from docket.ingress import Ingress
from tests.fault.test_faults import processes as processes
from tests.sandboxes import make_sandbox


async def test_worker_resumes_mid_checks_and_commits_one_invoice_decision(runtime, processes):
    worker = await processes.ready_worker(failpoint="invoice.mid_checks")
    client = await Client.connect(runtime.settings.temporal_address)
    sandbox, _ = make_sandbox(runtime.engine)
    document = await Ingress(runtime, client).submit_payable("clean", sandbox, "Sample generator")
    document_id = uuid.UUID(document)
    await processes.fired(worker, "invoice.mid_checks")
    with Session(runtime.engine) as session:
        assert session.get_one(Payable, document_id).status == "received"
        assert session.scalars(
            select(Event.step).where(Event.document_id == document_id)
        ).all() == ["received"]

    await processes.ready_worker()
    handle = client.get_workflow_handle(f"doc-{document}")
    assert await asyncio.wait_for(handle.result(), 90) == "approved"
    with Session(runtime.engine) as session:
        payable = session.get_one(Payable, document_id)
        assert payable.event_id == document_id and payable.payload_hash
        assert session.scalars(
            select(Event.step).where(Event.document_id == document_id).order_by(Event.id)
        ).all() == [
            "received",
            *(f"invoice_control_{index}" for index in range(1, 15)),
            "invoice_approved",
        ]
    keys = [
        item["Key"]
        for item in runtime.s3.list_objects_v2(Bucket=runtime.settings.s3_bucket)["Contents"]
    ]
    assert len(keys) == 3
    assert sum("/payload/" in key for key in keys) == 1
