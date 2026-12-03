"""An upload read again against new units files on its own, and filing one document twice
records it once (sandbox PR 3 fix round)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session
from temporalio.client import Client
from temporalio.testing import ActivityEnvironment

from docket.activities import Activities
from docket.db import Document, FiledDocument
from docket.units import building_code, save_units
from tests.sandboxes import make_sandbox
from tests.upload_pdfs import text_pdf
from tests.workflow.test_units_workflow import (
    HELD,
    TEMPORAL,
    ScriptedApi,
    final,
    reads,
    two_units,
    upload,
    use_model,
    worker,
)
from tests.workflow.test_units_workflow import queued as queued


async def test_the_same_upload_against_new_units_is_filed_again_under_its_own_key(
    queued, monkeypatch
):
    use_model(queued, monkeypatch, ScriptedApi())
    reads(monkeypatch, HELD)
    sandbox_id, _ = make_sandbox(queued.engine)
    content = text_pdf([["one lease, read twice"]])
    client = await Client.connect(TEMPORAL)
    ids = []
    async with worker(queued, client):
        for marker in ("First Example", "Second Example"):
            await save_units(queued, sandbox_id, two_units(marker, "Elsewhere"))
            document_id = await upload(queued, client, sandbox_id, content)
            await final(queued.engine, document_id, {"needs_review"})
            handle = client.get_workflow_handle(f"doc-{document_id}")
            await handle.execute_update(
                "review_action", {"action": "approve", "value": "UNIT-9001"}
            )
            assert (await handle.result())["status"] == "filed"
            ids.append(document_id)
        # Filing the first document again, as a retried step would, records nothing new.
        stage = {
            "request": {
                "document_id": ids[0],
                "mode": "act",
                "run_id": "live",
                "raw_key": "",
                "filename": "upload.pdf",
            },
            "manual_approval": True,
            "chosen": "UNIT-9001",
            "category": "lease",
            "score": "0.55",
        }
        await ActivityEnvironment().run(Activities(queued).file, stage)
    assert len(set(ids)) == 2
    with Session(queued.engine) as session:
        filings = session.scalars(select(FiledDocument).order_by(FiledDocument.id)).all()
        hashes = {session.get(Document, uuid.UUID(i)).content_hash for i in ids}
    assert len(hashes) == 1
    [content_hash] = hashes
    tail = f"{building_code(sandbox_id)}/UNIT-9001/lease/{content_hash[:16]}.pdf"
    assert [(f.units_revision, f.storage_key) for f in filings] == [
        (1, f"sbx/{sandbox_id}/units-1/{tail}"),
        (2, f"sbx/{sandbox_id}/units-2/{tail}"),
    ]
    assert [str(f.document_id) for f in filings] == ids
