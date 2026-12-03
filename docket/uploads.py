"""The hosted beta's uploads: the switch, the per-address and daily caps, and reading a body.

Every check that can refuse an upload runs before its body is read, and a body refused
before it is stored gives its slot back, so only stored bodies count. Messages never name
the per-address or daily limits' numbers.
"""

import asyncio
import contextlib
import hashlib
from datetime import timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import Date, Engine, cast, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from starlette.requests import Request

from docket.beta_samples import SampleGate, flag, headroom, live_answers_on, set_flag
from docket.db import UploadCount, UploadSend
from docket.review_access import MAX_UPLOAD_BYTES, BodyTooLarge
from docket.sweep import UPLOAD_WINDOW, sweep_stale

UPLOADS = "uploads"
BODY_DEADLINE_SECONDS = 30
BODIES_AT_ONCE = 3
HOURLY_LIMIT = 5
DAILY_ADDRESS_LIMIT = 15
DAILY_LIMIT = 100
HOUR = timedelta(hours=1)
DAY = UPLOAD_WINDOW
UPLOAD_FILENAME = "upload.pdf"
UPLOAD_SENDER = "Your upload"

UPLOADS_OFF = "Uploads are turned off right now."
HOURLY_CAPPED = "You have sent as many uploads as Docket takes for now. Try again later."
ADDRESS_DAY_CAPPED = "You have sent as many uploads as Docket takes in a day. Try again tomorrow."
DAY_CAPPED = "Docket has taken all the uploads it can for today. Try again tomorrow."
BUSY = "Docket is busy reading other uploads. Try again in a moment."
TOO_LARGE = "That file is over 3 MB, the most Docket reads."
NOT_PDF = "That file is not a PDF."
TOO_SLOW = "The upload took too long to arrive. Try again."
UPLOAD_ENDING = (
    "This sandbox ends in less than five minutes, so it takes no new documents. Start fresh "
    "to delete it and upload to a new one."
)

type UploadState = Literal["ready", "off", "answers_off", "paused", "catching_up"]


class BodyRefused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def uploads_on(engine: Engine) -> bool:
    """Off until the operator turns it on: no row means off."""
    return flag(engine, UPLOADS) is True


def set_uploads(engine: Engine, on: bool) -> None:
    set_flag(engine, UPLOADS, on)


def upload_state(gate: SampleGate) -> UploadState:
    """Live answers off refuses uploads too: an upload with candidates calls the model, and
    accepted then it would fail, spending its slot, and its bytes would name that failed
    document until the units change."""
    if sweep_stale(gate.engine):
        return "catching_up"
    if not uploads_on(gate.engine):
        return "off"
    if not live_answers_on(gate.engine):
        return "answers_off"
    limit = Decimal(str(gate.settings.docket_daily_budget_usd))
    if headroom(gate.engine, limit) < gate.upload_ceiling:
        return "paused"
    return "ready"


def _address_lock(address_hash: str) -> int:
    return int.from_bytes(
        hashlib.sha256(b"upload:" + address_hash.encode()).digest()[:8], signed=True
    )


def take_upload_slot(session: Session, address_hash: str) -> tuple[int | None, str | None]:
    """One upload against the address's last hour and last 24 hours and against the UTC day,
    inside the caller's transaction. Returns the slot's id, or the refusal message; on a
    refusal the caller rolls back, so nothing counts it. The count is taken under a lock for
    the address, so parallel requests never pass it."""
    session.execute(select(func.pg_advisory_xact_lock(_address_lock(address_hash))))
    session.execute(
        delete(UploadSend).where(
            UploadSend.address_hash == address_hash, UploadSend.at <= func.now() - DAY
        )
    )
    mine = UploadSend.address_hash == address_hash
    last_day = session.scalar(select(func.count()).where(mine)) or 0
    last_hour = session.scalar(select(func.count()).where(mine, UploadSend.at > func.now() - HOUR))
    if (last_hour or 0) >= HOURLY_LIMIT:
        return None, HOURLY_CAPPED
    if last_day >= DAILY_ADDRESS_LIMIT:
        return None, ADDRESS_DAY_CAPPED
    day = cast(func.timezone("UTC", func.now()), Date)
    counted = session.execute(
        insert(UploadCount)
        .values(day=day, count=1)
        .on_conflict_do_update(
            index_elements=[UploadCount.day],
            set_={"count": UploadCount.count + 1},
            where=UploadCount.count < DAILY_LIMIT,
        )
        .returning(UploadCount.count)
    ).scalar_one_or_none()
    if counted is None:
        return None, DAY_CAPPED
    slot = session.execute(
        insert(UploadSend).values(address_hash=address_hash).returning(UploadSend.id)
    ).scalar_one()
    return slot, None


def refund(engine: Engine, slot: int) -> None:
    """Give back a slot whose body never reached storage, on the day it was counted."""
    with Session(engine) as session, session.begin():
        at = session.scalar(
            delete(UploadSend).where(UploadSend.id == slot).returning(UploadSend.at)
        )
        if at is None:
            return
        session.execute(
            update(UploadCount)
            .where(
                UploadCount.day == cast(func.timezone("UTC", at), Date),
                UploadCount.count > 0,
            )
            .values(count=UploadCount.count - 1)
        )


class BodySlots:
    """At most BODIES_AT_ONCE bodies read at once in this API process; the rest are told to
    try again instead of waiting, so slow senders cannot queue up memory."""

    def __init__(self, at_once: int = BODIES_AT_ONCE):
        self.free = at_once

    @contextlib.contextmanager
    def take(self):
        if self.free <= 0:
            raise BodyRefused(503, BUSY)
        self.free -= 1
        try:
            yield
        finally:
            self.free += 1


async def read_upload(request: Request) -> bytes:
    """The body, refused once it passes MAX_UPLOAD_BYTES, takes longer than the deadline, or
    does not start like a PDF."""
    try:
        declared = int(request.headers.get("content-length", "0"))
    except ValueError:
        declared = MAX_UPLOAD_BYTES + 1
    if declared > MAX_UPLOAD_BYTES:
        raise BodyRefused(413, TOO_LARGE)
    body = bytearray()
    try:
        async with asyncio.timeout(BODY_DEADLINE_SECONDS):
            async for chunk in request.stream():
                body += chunk
                if len(body) > MAX_UPLOAD_BYTES:
                    raise BodyRefused(413, TOO_LARGE)
                if len(body) >= 5 and not body.startswith(b"%PDF-"):
                    raise BodyRefused(415, NOT_PDF)
    except TimeoutError as exc:
        raise BodyRefused(408, TOO_SLOW) from exc
    except BodyTooLarge as exc:
        raise BodyRefused(413, TOO_LARGE) from exc
    if not body.startswith(b"%PDF-"):
        raise BodyRefused(415, NOT_PDF)
    return bytes(body)
