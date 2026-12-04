import asyncio
import base64
import binascii
import json
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from botocore.exceptions import ClientError
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, RootModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from temporalio.client import Client, WorkflowUpdateFailedError
from temporalio.service import RPCError

from docket.beta import address_hash, client_address, refuse_unsafe_start
from docket.beta_samples import (
    PAUSED,
    SAMPLE_LABELS,
    SAMPLE_SENDER,
    TURNED_OFF,
    SampleGate,
    take_slot,
)
from docket.core.ledger import TERMINAL_STATUSES
from docket.corpus import SAMPLE_CASE_TYPES, sample_document
from docket.db import Document, DocumentSource, Event, Payable
from docket.ingress import Ingress
from docket.invoices.activities import payload_key
from docket.invoices.samples import LABELS as PAYABLE_LABELS
from docket.review_access import ReviewerAccess, reviewer_page
from docket.runtime import Runtime
from docket.sample_preview import (
    BAD_TOKEN,
    PREVIEW_HEADER,
    PREVIEW_LIMIT,
    PREVIEW_WINDOW_SECONDS,
    SEED_BITS,
    TOO_MANY_PREVIEWS,
    TokenRefused,
    sign,
    verify,
)
from docket.sandbox import (
    SANDBOX_ENDED,
    SANDBOX_ENDING,
    TOO_MANY_SANDBOXES,
    UNKNOWN_DOCUMENT,
    Owner,
    SandboxClosed,
    SandboxEnding,
    TooManySandboxes,
    WriteTarget,
    close_sandbox,
    cookie_token,
    owned_document,
    raw_key,
    request_owner,
    sandbox_cookie,
    seconds_left,
    spent_cookie,
    write_target,
)
from docket.sweep import (
    CATCHING_UP,
    DELETED,
    DELETING,
    ERASE_DELAYED,
    delete_now,
    sweep_stale,
)
from docket.threads import run_to_end
from docket.units import (
    BAD_UNITS,
    UNITS_CAPPED,
    UNITS_ENDING,
    UnitsCapped,
    form_units,
    save_units,
    saved_marker,
    units_marker,
)
from docket.uploads import (
    UPLOAD_ENDING,
    UPLOAD_FILENAME,
    UPLOAD_SENDER,
    UPLOADS_OFF,
    BodyRefused,
    BodySlots,
    read_upload,
    refund,
    take_upload_slot,
    upload_state,
)
from docket.webhook import BodyLimit, RateLimit, valid_signature


def no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("NUL is not allowed in document metadata")
    return value


type MetadataText = Annotated[str, AfterValidator(no_nul)]


class Attachment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: MetadataText = Field(min_length=1, max_length=255)
    content: str


class Inbound(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    message_id: MetadataText = Field(min_length=1, max_length=1000)
    sender: MetadataText = Field(alias="from", max_length=1000)
    attachments: list[Attachment] = Field(min_length=1, max_length=100)


def encodes_as_utf8(value: str) -> bool:
    # JSON can carry a lone surrogate such as "\ud800", which Postgres and hashing refuse.
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


class ReviewBody(RootModel[dict[str, str]]):
    pass


class SampleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_type: str


class PreviewedSample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(max_length=1000)


BETA_MAX_REASON = 300
REFUSALS = {"off": TURNED_OFF, "paused": PAUSED, "catching_up": CATCHING_UP}
UPLOAD_REFUSALS = {
    "off": UPLOADS_OFF,
    "answers_off": TURNED_OFF,
    "paused": PAUSED,
    "catching_up": CATCHING_UP,
}


async def read_json[T: BaseModel](request: Request, model: type[T], message: str) -> T:
    """Parse the raw body here, with one fixed message for every bad body. FastAPI's own 422
    echoes the input, and an input holding a lone surrogate such as "\\ud800" cannot be
    written into that JSON reply."""
    try:
        return model.model_validate(json.loads(await request.body()))
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, message) from exc


def document_candidates(session: Session, document_id: uuid.UUID) -> set[str]:
    """The record ids the review page offers for this document, from its latest score."""
    detail = session.scalar(
        select(Event.detail)
        .where(Event.document_id == document_id, Event.step == "score")
        .order_by(Event.id.desc())
    )
    return {item["record_id"] for item in (detail or {}).get("candidates", [])}


def create_app(runtime: Runtime | None = None, temporal: Client | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.runtime = runtime or Runtime()
        refuse_unsafe_start(app.state.runtime.settings)
        app.state.runtime.ensure_bucket()
        app.state.temporal = temporal or await Client.connect(
            app.state.runtime.settings.temporal_address
        )
        app.state.rate_limit = RateLimit(app.state.runtime.settings.docket_webhook_rate_limit)
        app.state.ingress = Ingress(app.state.runtime, app.state.temporal)
        settings = app.state.runtime.settings
        beta = settings.docket_env == "beta"
        app.state.sample_gate = SampleGate(app.state.runtime.engine, settings) if beta else None
        app.state.body_slots = BodySlots()
        app.state.preview_limit = RateLimit(PREVIEW_LIMIT, PREVIEW_WINDOW_SECONDS)
        yield
        if runtime is None:
            app.state.runtime.close()

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(BodyLimit)
    app.add_middleware(
        ReviewerAccess, settings=lambda: app.state.runtime.settings, routes=lambda: app.routes
    )

    def owner(request: Request) -> Owner:
        beta = app.state.runtime.settings.docket_env == "beta"
        return request_owner(app.state.runtime.engine, beta, request.scope["headers"])

    @app.get("/healthz")
    async def health():
        """Public, so it says only whether the sweep is keeping up; `docket beta-status`
        shows the rest to the operator."""
        if app.state.runtime.settings.docket_env != "beta":
            return {"status": "ok"}
        stale = await asyncio.to_thread(sweep_stale, app.state.runtime.engine)
        return {"status": "stale" if stale else "ok"}

    @app.post("/inbound")
    async def inbound(request: Request):
        ip = request.client.host if request.client else "unknown"
        if not app.state.rate_limit.allow(ip):
            raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": "60"})
        body = await request.body()
        if not valid_signature(
            app.state.runtime.settings.docket_webhook_secret.get_secret_value(),
            request.headers.get("x-docket-timestamp", ""),
            request.headers.get("x-docket-signature", ""),
            body,
        ):
            raise HTTPException(401, "Invalid or stale webhook signature")
        try:
            payload = Inbound.model_validate_json(body)
            attachments = [
                base64.b64decode(item.content, validate=True) for item in payload.attachments
            ]
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(422, "Invalid webhook payload or base64 attachment") from exc
        ids = []
        for attachment, content in zip(payload.attachments, attachments, strict=True):
            ids.append(
                await app.state.ingress.submit(
                    content,
                    attachment.filename,
                    message_id=payload.message_id,
                    sender=payload.sender,
                    source="webhook",
                )
            )
        return {"document_ids": ids}

    @app.post("/documents")
    async def documents(
        file: Annotated[UploadFile, File()],
        message_id: str = Form(""),
        sender: str = Form(""),
        mode: str = Form("act"),
        run_id: str | None = Form(None),
    ):
        content = await file.read(10 * 1024 * 1024 + 1)
        if len(content) > 10 * 1024 * 1024:
            raise HTTPException(413, "Attachment exceeds 10 MB")
        try:
            for value in (message_id, sender, file.filename or ""):
                no_nul(value)
            document_id = await app.state.ingress.submit(
                content,
                file.filename or "attachment.pdf",
                message_id=message_id,
                sender=sender,
                mode=mode,
                run_id=run_id,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"document_id": document_id}

    @app.get("/documents/{document_id}")
    def document_status(document_id: uuid.UUID, request: Request):
        visitor = owner(request)
        with Session(app.state.runtime.engine) as session:
            document = owned_document(session, visitor, document_id)
            events = session.scalars(
                select(Event).where(Event.document_id == document_id).order_by(Event.id)
            ).all()
            received = next((event.detail for event in events if event.step == "received"), {})
            source = session.scalar(
                select(DocumentSource)
                .where(DocumentSource.document_id == document_id)
                .order_by(DocumentSource.id)
            )
            return {
                "document_id": str(document.id),
                "filename": received.get("workflow_input", {}).get("filename", ""),
                "sender": source.sender if source else "",
                "status": document.status,
                "reason": document.status_reason,
                "record_id": document.record_id,
                "category": document.category,
                "score": str(document.score) if document.score is not None else None,
                "events": [{"step": event.step, "detail": event.detail} for event in events],
            }

    @app.get("/documents/{document_id}/file")
    def document_file(document_id: uuid.UUID, request: Request):
        visitor = owner(request)
        with Session(app.state.runtime.engine) as session:
            document = owned_document(session, visitor, document_id)
            # A visitor's upload is never served back: the page previews its own copy, so
            # Docket cannot be used to host files. It answers as an unknown id does.
            uploaded = session.scalar(
                select(DocumentSource.id).where(
                    DocumentSource.document_id == document_id, DocumentSource.source == "upload"
                )
            )
            if uploaded is not None:
                raise HTTPException(404, UNKNOWN_DOCUMENT)
            if document.kind == "payable" and document.status in {"received", "failed"}:
                raise HTTPException(409, "The sample PDF is not ready.")
            if document.status == "rejected":
                raise HTTPException(415, "Rejected documents cannot be previewed")
            key = raw_key(document.sandbox_id, document.content_hash)
        try:
            content = app.state.runtime.read(key)
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in {"NoSuchKey", "404"}:
                raise
            # Delete now or the sweep took the file after the lookup: the document is gone
            # too, so it gets the same 404. A file missing from a document still there is a
            # storage fault and stays an error.
            with Session(app.state.runtime.engine) as session:
                owned_document(session, owner(request), document_id)
            raise
        if not content.startswith(b"%PDF-"):
            raise HTTPException(415, "Document is not a PDF")
        return Response(
            content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": "inline",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'",
            },
        )

    @app.get("/review")
    def review_queue(request: Request):
        visitor = owner(request)
        if visitor.beta and visitor.sandbox_id is None:
            return {"items": []}
        with Session(app.state.runtime.engine) as session:
            documents = session.scalars(
                select(Document)
                .where(
                    Document.status == "needs_review",
                    Document.mode == "act",
                    Document.sandbox_id.is_not_distinct_from(visitor.sandbox_id),
                )
                .order_by(Document.created_at, Document.id)
            ).all()
            items = []
            for document in documents:
                events = {
                    event.step: event.detail
                    for event in session.scalars(
                        select(Event).where(Event.document_id == document.id).order_by(Event.id)
                    )
                }
                source = session.scalar(
                    select(DocumentSource)
                    .where(DocumentSource.document_id == document.id)
                    .order_by(DocumentSource.id)
                )
                scored = events.get("score", {})
                items.append(
                    {
                        "document_id": str(document.id),
                        "filename": events.get("received", {})
                        .get("workflow_input", {})
                        .get("filename", ""),
                        "sender": source.sender if source else "",
                        "created_at": document.created_at.isoformat(),
                        "reason": document.status_reason,
                        "score": str(document.score) if document.score is not None else None,
                        "tier": scored.get("tier"),
                        "candidates": scored.get("candidates", []),
                        "rules_top_record_id": scored.get("rules_top_record_id"),
                        "suggested_record_id": scored.get(
                            "suggested_record_id", events.get("choose", {}).get("record_id")
                        ),
                    }
                )
            return {"items": items}

    @app.post("/review/{document_id}/{action}")
    async def review(document_id: uuid.UUID, action: str, request: Request):
        visitor = await asyncio.to_thread(owner, request)

        def check_owner():
            with Session(app.state.runtime.engine) as session:
                document = owned_document(session, visitor, document_id)
                if document.kind != "property":
                    raise HTTPException(404, UNKNOWN_DOCUMENT)

        await asyncio.to_thread(check_owner)
        beta = app.state.runtime.settings.docket_env == "beta"
        # A dismiss reason is new text in the sandbox, so it waits for a recent sweep, as a
        # sample does.
        if beta and await asyncio.to_thread(sweep_stale, app.state.runtime.engine):
            raise HTTPException(503, CATCHING_UP)
        body = (await read_json(request, ReviewBody, "Send the review decision as JSON text.")).root
        with Session(app.state.runtime.engine) as session:
            document = owned_document(session, visitor, document_id)
            if document.status in TERMINAL_STATUSES:
                raise HTTPException(409, "Document is terminal")
            # Temporal keeps every update it receives, even one the workflow then rejects, so
            # requests that cannot succeed stop here.
            if action not in {"approve", "dismiss"}:
                raise HTTPException(409, "Unknown review action")
            reason = body.get("reason", "")
            if action == "dismiss" and "\x00" in reason:
                raise HTTPException(422, "NUL is not allowed in a dismiss reason")
            if action == "dismiss" and not encodes_as_utf8(reason):
                raise HTTPException(422, "A dismiss reason must be valid UTF-8 text")
            if beta and action == "dismiss" and not reason.strip():
                raise HTTPException(422, "A dismiss reason is required")
            if beta and action == "dismiss" and len(reason) > BETA_MAX_REASON:
                raise HTTPException(
                    422, f"A dismiss reason is at most {BETA_MAX_REASON} characters"
                )
            if beta and action == "approve":
                if body.get("record_id", "") not in document_candidates(session, document_id):
                    raise HTTPException(422, "The record is not one of this document's candidates")
        try:
            await app.state.temporal.get_workflow_handle(f"doc-{document_id}").execute_update(
                "review_action",
                {
                    "action": action,
                    "value": body.get("record_id" if action == "approve" else "reason", ""),
                },
            )
        except (WorkflowUpdateFailedError, RPCError) as exc:
            raise HTTPException(409, "Duplicate, late or invalid review action") from exc
        return {"accepted": True}

    def sample_gate() -> SampleGate:
        if app.state.sample_gate is None:
            raise HTTPException(404, "Not found")
        return app.state.sample_gate

    @app.get("/beta/samples", include_in_schema=False)
    async def sample_options():
        gate = sample_gate()
        return {
            "state": await asyncio.to_thread(gate.state),
            "case_types": [
                {"value": value, "label": SAMPLE_LABELS[value]} for value in SAMPLE_CASE_TYPES
            ],
        }

    @app.get("/beta/payable-samples", include_in_schema=False)
    async def payable_sample_options():
        gate = sample_gate()
        return {
            "state": await asyncio.to_thread(gate.state),
            "case_types": [
                {"value": value, "label": label} for value, label in PAYABLE_LABELS.items()
            ],
        }

    @app.get("/beta/samples/preview", include_in_schema=False)
    async def preview_sample(request: Request, case_type: str = ""):
        """A sample PDF, and in a header the token that sends exactly that file. It writes
        nothing and calls no model, so it is open whatever the send state; its own limit,
        kept in memory, keeps it cheap."""
        gate = sample_gate()
        hashed = address_hash(gate.settings, client_address(request.scope, gate.settings))
        if not app.state.preview_limit.allow(hashed):
            raise HTTPException(429, TOO_MANY_PREVIEWS)
        if case_type not in SAMPLE_CASE_TYPES:
            raise HTTPException(422, "Send one case type from the list.")
        seed = secrets.randbits(SEED_BITS)
        sample = await asyncio.to_thread(sample_document, case_type, seed)
        return Response(
            sample.content,
            media_type="application/pdf",
            headers={PREVIEW_HEADER: sign(gate.settings, case_type, seed)},
        )

    @app.post("/beta/samples", include_in_schema=False)
    async def send_sample(request: Request):
        return await send_beta_sample(request, payable=False)

    @app.post("/beta/payable-samples", include_in_schema=False)
    async def send_payable_sample(request: Request):
        return await send_beta_sample(request, payable=True)

    async def send_beta_sample(request: Request, *, payable: bool):
        gate = sample_gate()
        previewed: tuple[str, int] | None = None
        case_type = ""
        if payable:
            body = await read_json(request, SampleRequest, "Send one case type from the list.")
            if body.case_type not in PAYABLE_LABELS:
                raise HTTPException(422, "Send one case type from the list.")
            case_type = body.case_type
        else:
            token = (await read_json(request, PreviewedSample, BAD_TOKEN)).token
            try:
                previewed = verify(gate.settings, token)
            except TokenRefused as exc:
                raise HTTPException(422, str(exc)) from exc
        state = await asyncio.to_thread(gate.state)
        if state != "ready":
            raise HTTPException(503, REFUSALS[state])
        hashed = address_hash(gate.settings, client_address(request.scope, gate.settings))
        token = cookie_token(request.scope["headers"])

        def reserve():
            """The sandbox and the sample slot, together or not at all."""
            with Session(gate.engine) as session:
                target = write_target(session, token, hashed)
                refused = take_slot(session, hashed)
                if refused is None:
                    session.commit()
                else:
                    session.rollback()
                return target, refused

        def ended():
            """The cookie names a sandbox that ended, so the browser drops it and its next
            send starts a new one."""
            return JSONResponse(
                {"detail": SANDBOX_ENDED, "code": "sandbox_ended"},
                409,
                headers={"Set-Cookie": spent_cookie()},
            )

        try:
            target, refused = await asyncio.to_thread(reserve)
        except TooManySandboxes as exc:
            raise HTTPException(429, TOO_MANY_SANDBOXES) from exc
        except SandboxClosed:
            return ended()
        except SandboxEnding:
            return JSONResponse({"detail": SANDBOX_ENDING, "code": "sandbox_ending"}, 409)
        if refused is not None:
            text, wait = refused
            raise HTTPException(429, text, headers={"Retry-After": str(wait)})
        sample = None
        if previewed is not None:
            sample = await asyncio.to_thread(sample_document, *previewed)
        try:
            if payable:
                document_id = await app.state.ingress.submit_payable(
                    case_type, target.sandbox_id, SAMPLE_SENDER
                )
            else:
                assert sample is not None
                document_id = await app.state.ingress.submit(
                    sample.content,
                    sample.filename,
                    source="sample",
                    sender=SAMPLE_SENDER,
                    sandbox=target.sandbox_id,
                )
        except SandboxClosed:
            return ended()
        except BaseException:
            # The browser never gets the cookie of a sandbox this request made, so whatever
            # the failed write left in it goes to the sweep. Its slots stay taken.
            if target.token is not None:
                await asyncio.to_thread(close_sandbox, gate.engine, target.sandbox_id)
            raise
        headers = {}
        if target.token is not None:
            left = await asyncio.to_thread(seconds_left, gate.engine, target.token)
            headers["Set-Cookie"] = sandbox_cookie(target.token, left or 0)
        return JSONResponse({"document_id": document_id}, headers=headers)

    @app.get("/sandbox/documents", include_in_schema=False)
    async def upload_options():
        """Whether the page may offer the upload button right now."""
        return {"state": await asyncio.to_thread(upload_state, sample_gate())}

    @app.post("/sandbox/documents", include_in_schema=False)
    async def upload(request: Request):
        """A visitor's own PDF, sent as the raw body. The server never sees its file name.
        Every refusal that needs no body comes before any of it is read. The slot is given
        back unless the bytes reached storage; once stored, it is spent even if the workflow
        then fails to start, since reconcile can still parse it. A sandbox this request made
        is closed on any failure."""
        gate = sample_gate()
        state = await asyncio.to_thread(upload_state, gate)
        if state != "ready":
            raise HTTPException(503, UPLOAD_REFUSALS[state])
        hashed = address_hash(gate.settings, client_address(request.scope, gate.settings))
        token = cookie_token(request.scope["headers"])

        committed: list[tuple[WriteTarget, int]] = []

        def reserve():
            with Session(gate.engine) as session:
                target = write_target(session, token, hashed)
                slot, refused = take_upload_slot(session, hashed)
                if refused is None:
                    session.commit()
                    assert slot is not None
                    committed.append((target, slot))
                else:
                    session.rollback()
                return target, slot, refused

        try:
            target, slot, refused = await run_to_end(reserve)
        except asyncio.CancelledError:
            for made, taken in committed:
                await asyncio.to_thread(refund, gate.engine, taken)
                if made.token is not None:
                    await asyncio.to_thread(close_sandbox, gate.engine, made.sandbox_id)
            raise
        except TooManySandboxes as exc:
            raise HTTPException(429, TOO_MANY_SANDBOXES) from exc
        except SandboxClosed:
            return JSONResponse(
                {"detail": SANDBOX_ENDED, "code": "sandbox_ended"},
                409,
                headers={"Set-Cookie": spent_cookie()},
            )
        except SandboxEnding:
            return JSONResponse({"detail": UPLOAD_ENDING, "code": "sandbox_ending"}, 409)
        if refused is not None:
            raise HTTPException(429, refused)
        assert slot is not None
        kept = stored = False

        def mark_stored():
            nonlocal stored
            stored = True

        try:
            with app.state.body_slots.take():
                content = await read_upload(request)
            document_id = await app.state.ingress.submit(
                content,
                UPLOAD_FILENAME,
                source="upload",
                sender=UPLOAD_SENDER,
                sandbox=target.sandbox_id,
                on_stored=mark_stored,
            )
            kept = True
        except BodyRefused as exc:
            return JSONResponse({"detail": exc.message}, exc.status)
        except SandboxClosed:
            return JSONResponse(
                {"detail": SANDBOX_ENDED, "code": "sandbox_ended"},
                409,
                headers={"Set-Cookie": spent_cookie()},
            )
        finally:
            if not stored:
                await asyncio.to_thread(refund, gate.engine, slot)
            if not kept and target.token is not None:
                await asyncio.to_thread(close_sandbox, gate.engine, target.sandbox_id)
        headers = {}
        if target.token is not None:
            left = await asyncio.to_thread(seconds_left, gate.engine, target.token)
            headers["Set-Cookie"] = sandbox_cookie(target.token, left or 0)
        return JSONResponse({"document_id": document_id}, headers=headers)

    @app.get("/sandbox/units", include_in_schema=False)
    async def units_saved(request: Request):
        """A marker for the save the visitor's sandbox holds, null for none. A tab compares it
        with the marker of its own last save, to know whether to send its units again. The
        units themselves are never sent back."""
        sample_gate()
        visitor = await asyncio.to_thread(owner, request)
        return {
            "marker": await asyncio.to_thread(saved_marker, app.state.runtime, visitor.sandbox_id)
        }

    @app.put("/sandbox/units", include_in_schema=False)
    async def put_units(request: Request):
        """Replace the visitor's units with 1 to 10 new ones; the server assigns their ids.
        Units are only for uploads, so they wait on the uploads switch and on a recent sweep,
        though not on the day's budget, since saving them costs nothing. A bad body gets one
        fixed 422 that never quotes it. A sandbox this request made is closed on any
        failure."""
        gate = sample_gate()
        state = await asyncio.to_thread(upload_state, gate)
        if state in {"off", "catching_up"}:
            raise HTTPException(503, UPLOAD_REFUSALS[state])
        try:
            units = form_units(json.loads(await request.body()))
        except (ValueError, RecursionError):
            raise HTTPException(422, BAD_UNITS) from None
        hashed = address_hash(gate.settings, client_address(request.scope, gate.settings))
        token = cookie_token(request.scope["headers"])

        def reserve() -> WriteTarget:
            with Session(gate.engine) as session:
                target = write_target(session, token, hashed)
                session.commit()
                return target

        ended = JSONResponse(
            {"detail": SANDBOX_ENDED, "code": "sandbox_ended"},
            409,
            headers={"Set-Cookie": spent_cookie()},
        )
        try:
            target = await asyncio.to_thread(reserve)
        except TooManySandboxes as exc:
            raise HTTPException(429, TOO_MANY_SANDBOXES) from exc
        except SandboxClosed:
            return ended
        except SandboxEnding:
            return JSONResponse({"detail": UNITS_ENDING, "code": "sandbox_ending"}, 409)
        try:
            revision = await save_units(app.state.runtime, target.sandbox_id, units)
        except SandboxClosed:
            return ended
        except UnitsCapped:
            return JSONResponse({"detail": UNITS_CAPPED, "code": "units_capped"}, 429)
        except BaseException:
            if target.token is not None:
                await asyncio.to_thread(close_sandbox, gate.engine, target.sandbox_id)
            raise
        headers = {}
        if target.token is not None:
            left = await asyncio.to_thread(seconds_left, gate.engine, target.token)
            headers["Set-Cookie"] = sandbox_cookie(target.token, left or 0)
        return JSONResponse(
            {
                "revision": revision,
                "marker": units_marker(target.sandbox_id, revision),
                "units": units,
            },
            headers=headers,
        )

    def require_beta() -> None:
        if app.state.runtime.settings.docket_env != "beta":
            raise HTTPException(404, "Not found")

    def owned_payable(session: Session, visitor: Owner, document_id: uuid.UUID) -> Payable:
        document = owned_document(session, visitor, document_id)
        payable = session.get(Payable, document.id) if document.kind == "payable" else None
        if payable is None:
            raise HTTPException(404, UNKNOWN_DOCUMENT)
        return payable

    @app.get("/payables", include_in_schema=False)
    def payable_exceptions(request: Request):
        require_beta()
        visitor = owner(request)
        if visitor.sandbox_id is None:
            return {"items": []}
        with Session(app.state.runtime.engine) as session:
            rows = session.scalars(
                select(Payable)
                .join(Document)
                .where(Document.sandbox_id == visitor.sandbox_id, Payable.status == "held")
                .order_by(Document.created_at, Document.id)
            )
            return {
                "items": [
                    {"document_id": str(row.document_id), "reason": row.reason} for row in rows
                ]
            }

    @app.get("/payables/{document_id}", include_in_schema=False)
    def payable_detail(document_id: uuid.UUID, request: Request):
        require_beta()
        runtime = app.state.runtime
        visitor = owner(request)
        with Session(runtime.engine) as session:
            payable = owned_payable(session, visitor, document_id)
            assert visitor.sandbox_id is not None
            reading_key = payable.reading_key
            issued_key = payload_key(visitor.sandbox_id, payable) if payable.event_id else None
            detail = {
                "document_id": str(document_id),
                "status": payable.status,
                "reason": payable.reason,
                "event_id": str(payable.event_id) if payable.event_id else None,
                "payload_hash": payable.payload_hash,
            }
        try:
            return detail | {
                "checks": json.loads(runtime.read(reading_key)) if reading_key else None,
                "payload": json.loads(runtime.read(issued_key)) if issued_key else None,
            }
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"NoSuchKey", "404"}:
                with Session(runtime.engine) as session:
                    owned_payable(session, owner(request), document_id)
            raise

    @app.get("/sandbox", include_in_schema=False)
    def sandbox_status(request: Request):
        """The seconds the visitor's sandbox has left, for the page's countdown."""
        require_beta()
        token = cookie_token(request.scope["headers"])
        return {"expires_in": seconds_left(app.state.runtime.engine, token)}

    @app.delete("/sandbox", include_in_schema=False)
    async def delete_sandbox(request: Request):
        """Delete now. It answers the same with no cookie or an unknown one, so it reveals
        nothing. It deletes even while the sweep is behind, but then answers 202 with no
        time promised."""
        require_beta()
        token = cookie_token(request.scope["headers"])
        complete = await delete_now(app.state.runtime, app.state.temporal, token)
        headers = {"Set-Cookie": spent_cookie()}
        if await asyncio.to_thread(sweep_stale, app.state.runtime.engine):
            return JSONResponse({"deleted": False, "detail": ERASE_DELAYED}, 202, headers=headers)
        if complete:
            return JSONResponse({"deleted": True, "detail": DELETED}, headers=headers)
        return JSONResponse({"deleted": False, "detail": DELETING}, 202, headers=headers)

    static = Path(__file__).resolve().parent.parent / "web" / "dist"
    app.mount("/assets", StaticFiles(directory=static / "assets", check_dir=False), name="assets")
    serve_home(app, static / "home")

    @app.get("/reviewer", include_in_schema=False)
    def review_page():
        beta = app.state.runtime.settings.docket_env == "beta"
        return reviewer_page(access="sandbox" if beta else "token")

    return app


HOME_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    ),
}


def serve_home(app: FastAPI, home: Path) -> None:
    """The public front page at "/" and its files under /home/. ReviewerAccess lets exactly
    these GETs through without a token or session; nothing here reads the database or the
    review queue."""
    root = home.resolve()

    @app.get("/", include_in_schema=False)
    def front_page():
        page = root / "index.html"
        if not page.is_file():
            return PlainTextResponse(
                "Build the front page with npm --prefix web run build", 503, headers=HOME_HEADERS
            )
        return FileResponse(page, headers=HOME_HEADERS)

    @app.get("/home/{path:path}", include_in_schema=False)
    def home_file(path: str):
        if path in {"", "index.html"}:
            return RedirectResponse("/", 308)
        # Path.resolve raises on a NUL byte; treat it like any other path that is not a file.
        if "\x00" in path:
            raise HTTPException(404, "Not found")
        target = (root / path).resolve()
        if root not in target.parents or not target.is_file():
            raise HTTPException(404, "Not found")
        return FileResponse(target, headers=HOME_HEADERS)


app = create_app()
