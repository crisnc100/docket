import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Connection, select
from sqlalchemy.orm import Session
from temporalio import activity

from docket.core.ledger import append_event
from docket.db import Document, Payable, Sandbox
from docket.failpoints import fire
from docket.invoices.controls import Decision, check_invoice
from docket.invoices.erp_data import Bill, BillLine, ErpData, load_erp
from docket.invoices.lookup import ShippedErp
from docket.invoices.reader import Reading
from docket.invoices.samples import sample_pdf
from docket.invoices.workflow import InvoiceInput
from docket.runtime import Runtime
from docket.sandbox import SandboxClosed, raw_key, writing_to
from docket.threads import run_to_end


def payable_prefix(sandbox: UUID, document: UUID) -> str:
    return f"sbx/{sandbox}/payables/{document}"


def payload_key(sandbox: UUID, payable: Payable) -> str:
    return f"{payable_prefix(sandbox, payable.document_id)}/payload/{payable.payload_hash}.json"


def issued_bills(runtime: Runtime, session: Session, sandbox_id: UUID, erp: ErpData) -> ShippedErp:
    # Until delivery exists, an issued bill is what spends the sample's open quantity.
    approved = session.scalars(
        select(Payable)
        .join(Document)
        .where(Document.sandbox_id == sandbox_id, Payable.status == "approved")
    )
    bills = []
    for payable in approved:
        body = json.loads(runtime.read(payload_key(sandbox_id, payable)))
        bills.append(
            Bill(
                vendor_id=body["vendor"]["id"],
                invoice_number=body["invoice_number"],
                invoice_date=body["invoice_date"],
                po=body["po"]["number"],
                currency=body["currency"],
                subtotal=body["subtotal"],
                tax=body["tax"],
                shipping=body["shipping"],
                total=body["total"],
                lines=[
                    BillLine.model_validate({key: line[key] for key in BillLine.model_fields})
                    for line in body["lines"]
                ],
            )
        )
    return ShippedErp(erp, bills)


def sample_document(session: Session, request: InvoiceInput) -> Document | None:
    return session.scalar(
        select(Document)
        .where(
            Document.id == UUID(request.document_id),
            Document.sandbox_id == UUID(request.sandbox_id),
            Document.kind == "payable",
            Document.upload.is_(False),
        )
        .with_for_update()
    )


class InvoiceActivities:
    def __init__(self, runtime: Runtime):
        self.runtime = runtime

    def registered(self):
        return [self.check, self.fail]

    @activity.defn(name="invoice_check")
    async def check(self, request: InvoiceInput) -> str:
        try:
            async with writing_to(self.runtime.engine, UUID(request.sandbox_id)) as connection:
                return await run_to_end(self._check, connection, request)
        except SandboxClosed:
            return "sandbox_ended"

    def _check(self, connection: Connection, request: InvoiceInput) -> str:
        sandbox_id, document_id = UUID(request.sandbox_id), UUID(request.document_id)
        with Session(connection) as session, session.begin():
            # Two samples in the same sandbox must not spend the same open quantity.
            session.get(Sandbox, sandbox_id, with_for_update=True)
            document = sample_document(session, request)
            if document is None:
                return "unknown_sample"
            payable = session.get_one(Payable, document_id, with_for_update=True)
            if payable.status != "received":
                return payable.status
            erp = load_erp()
            as_of = document.created_at.date()
            lookup = issued_bills(self.runtime, session, sandbox_id, erp)
            content = sample_pdf(request.case_type, document_id, as_of, lookup)
            reading, decision = check_invoice(content, erp, as_of, lookup)
            digest = hashlib.sha256(content).hexdigest()
            self.runtime.storage.put_if_absent(
                raw_key(sandbox_id, digest), content, digest, original_filename=request.filename
            )
            # An attempt that dies after writing objects can retry with the original row.
            # Content-addressed keys keep an uncommitted attempt from poisoning later writes.
            prefix = payable_prefix(sandbox_id, document_id)
            payable.reading_key, _ = self._put_json(
                f"{prefix}/reading",
                {
                    "document_id": str(document_id),
                    "reading": reading.to_json(),
                    **decision.to_json(),
                },
            )
            document.content_hash = digest
            self._record(session, document_id, decision)
            if decision.bill is not None:
                self._issue(payable, prefix, reading, decision.bill, datetime.now(UTC))
            return self._decide(
                session, document, payable, "approved" if decision.post else "held", decision.reason
            )

    def _put_json(self, prefix: str, value: dict) -> tuple[str, str]:
        content = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
        digest = hashlib.sha256(content).hexdigest()
        key = f"{prefix}/{digest}.json"
        self.runtime.storage.put_if_absent(key, content, digest, media_type="application/json")
        return key, digest

    def _issue(
        self, payable: Payable, prefix: str, reading: Reading, bill: dict, at: datetime
    ) -> None:
        payable.event_id = payable.document_id
        data = reading.to_json()

        def boxes(fields: dict) -> dict:
            return {
                field: {"page": found["page"], "box": found["box"]}
                for field, found in fields.items()
                if found["box"] is not None
            }

        body = {
            "schema": "docket.bill.v1",
            "type": "bill.posted",
            "event_id": str(payable.event_id),
            "occurred_at": at.isoformat(),
            "document_id": str(payable.document_id),
            "vendor": {"id": bill["vendor_id"], "name": bill["vendor_name"]},
            "po": {"id": bill["po"], "number": bill["po"]},
            "approvals": [{"by": "rules"}],
            "evidence": {
                "fields": boxes(data["fields"]),
                "lines": [boxes(line) for line in data["lines"]],
            },
            **{
                field: bill[field]
                for field in (
                    "invoice_number",
                    "invoice_date",
                    "due_date",
                    "currency",
                    "lines",
                    "subtotal",
                    "tax",
                    "shipping",
                    "total",
                )
            },
        }
        _, payable.payload_hash = self._put_json(f"{prefix}/payload", body)

    def _record(self, session: Session, document_id: UUID, decision: Decision) -> None:
        for result in decision.results:
            append_event(
                session,
                document_id,
                f"invoice_control_{result.control}",
                {
                    "control": result.control,
                    "name": result.name,
                    "status": result.status,
                    "code": result.code,
                },
            )
            if result.control == 7:
                fire("invoice.mid_checks")

    def _decide(
        self,
        session: Session,
        document: Document,
        payable: Payable,
        status: str,
        reason: str | None,
    ) -> str:
        payable.status = document.status = status
        payable.reason = document.status_reason = reason
        document.updated_at = datetime.now(UTC)
        append_event(
            session,
            document.id,
            f"invoice_{status}",
            {
                "status": status,
                "reason": reason,
                "event_id": str(payable.event_id) if payable.event_id else None,
            },
        )
        return status

    @activity.defn(name="invoice_fail")
    async def fail(self, request: InvoiceInput) -> str:
        try:
            async with writing_to(self.runtime.engine, UUID(request.sandbox_id)) as connection:
                return await run_to_end(self._fail, connection, request)
        except SandboxClosed:
            return "sandbox_ended"

    def _fail(self, connection: Connection, request: InvoiceInput) -> str:
        with Session(connection) as session, session.begin():
            document = sample_document(session, request)
            if document is None:
                return "unknown_sample"
            payable = session.get_one(Payable, document.id, with_for_update=True)
            if payable.status != "received":
                return payable.status
            return self._decide(session, document, payable, "failed", "retries_exhausted")
