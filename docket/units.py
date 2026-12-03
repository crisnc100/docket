"""A visitor's own units in the hosted beta: what the form may send, where Docket keeps them,
and the one loader that the shortlist and choose steps read them through.

Unit text lives only in the S3 store, under the sandbox, so it is wiped with everything
else. The loader runs inside an activity, so the text never enters Temporal; only the
server-assigned ids do. Every message here is fixed and never quotes the input.
"""

import hashlib
import json
import unicodedata
import uuid
from typing import TYPE_CHECKING, Any

from botocore.exceptions import ClientError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from docket.config import Record
from docket.db import Document, Sandbox
from docket.sandbox import writing_to
from docket.threads import run_to_end

if TYPE_CHECKING:
    from docket.runtime import Runtime

MAX_UNITS = 10
# Saves per sandbox. Each keeps its own object until the sandbox goes, so this bounds what one
# sandbox can make the sweep's storage pass delete.
MAX_SAVES = 30
MAX_ADDRESS = 100
MAX_TENANTS = 3
MAX_NAME = 60
UNIT_IDS = tuple(f"UNIT-{9001 + index}" for index in range(MAX_UNITS))
BAD_UNITS = (
    "Send 1 to 10 units, each with an address of up to 100 characters and up to 3 tenant "
    "names of up to 60 characters, as plain text."
)
UNITS_UNREADABLE = "Your units could not be read for this document."
UNITS_CAPPED = (
    "This sandbox has taken all the changes to units it can. Start fresh to use your units "
    "in a new one."
)
UNITS_ENDING = (
    "This sandbox ends in less than five minutes, so it takes no new units. Start fresh to "
    "delete it and use your units in a new one."
)


class UnitsCapped(Exception):
    """The sandbox has saved units as many times as it may."""


class UnitsUnreadable(Exception):
    """The units a document was matched against are missing, damaged, or lack an id the
    document's shortlist names."""


def building_code(sandbox_id: uuid.UUID) -> str:
    """A building code no real document carries, so a visitor's unit never gets a building
    signal."""
    return "YOURS-" + sandbox_id.hex[:8]


def units_key(sandbox_id: uuid.UUID, revision: int) -> str:
    return f"sbx/{sandbox_id}/units-{revision}.json"


def units_marker(sandbox_id: uuid.UUID, revision: int) -> str | None:
    """Names one save in one sandbox, so a tab can tell whether the units saved there are the
    ones it saved: the revision alone repeats in every new sandbox. Made from the sandbox id,
    never the cookie, and opaque to the page."""
    if revision == 0:
        return None
    return hashlib.sha256(f"units:{sandbox_id}:{revision}".encode()).hexdigest()[:16]


def _field(value: Any, limit: int) -> str:
    """One field, NFC first and counted after: NFC can turn one character into three, and
    the model budget is priced on at most 4 bytes a character."""
    if not isinstance(value, str):
        raise ValueError
    value = unicodedata.normalize("NFC", value)
    if not value.strip() or len(value) > limit:
        raise ValueError
    for char in value:
        # Cc is every control character, NUL included; Cs is a lone surrogate, which JSON
        # can carry as "\ud800" but UTF-8 cannot.
        if unicodedata.category(char) in {"Cc", "Cs"}:
            raise ValueError
    return value


def _unit(value: Any) -> tuple[str, list[str]]:
    if not isinstance(value, dict) or set(value) - {"address", "tenants"}:
        raise ValueError
    tenants = value.get("tenants", [])
    if not isinstance(tenants, list) or len(tenants) > MAX_TENANTS:
        raise ValueError
    return _field(value.get("address"), MAX_ADDRESS), [_field(name, MAX_NAME) for name in tenants]


def form_units(payload: Any) -> list[dict[str, Any]]:
    """The form's body, {"units": [{"address": ..., "tenants": [...]}]}, with the server's
    ids in order. Raises ValueError, quoting nothing, for anything else."""
    if not isinstance(payload, dict) or set(payload) != {"units"}:
        raise ValueError
    units = payload["units"]
    if not isinstance(units, list) or not 1 <= len(units) <= MAX_UNITS:
        raise ValueError
    return [
        {"id": unit_id, "address": address, "tenants": tenants}
        for unit_id, (address, tenants) in zip(UNIT_IDS, map(_unit, units), strict=False)
    ]


def stored_units(content: bytes) -> list[dict[str, Any]]:
    """The units object as saved. Anything that is not exactly what form_units makes, ids
    included, raises ValueError."""
    payload = json.loads(content)
    if not isinstance(payload, dict) or set(payload) != {"units"}:
        raise ValueError
    units = payload["units"]
    if not isinstance(units, list):
        raise ValueError
    for index, unit in enumerate(units):
        if not isinstance(unit, dict) or set(unit) != {"id", "address", "tenants"}:
            raise ValueError
        if index >= MAX_UNITS or unit["id"] != UNIT_IDS[index]:
            raise ValueError
    form = form_units({"units": [{k: u[k] for k in ("address", "tenants")} for u in units]})
    if form != units:
        raise ValueError
    return units


def unit_record(sandbox_id: uuid.UUID, unit: dict[str, Any]) -> Record:
    # Built without validation: a Record validation error would print the unit's text, and
    # stored_units has already checked every field.
    return Record.model_construct(
        record_id=unit["id"],
        address=unit["address"],
        building=building_code(sandbox_id),
        current_tenants=list(unit["tenants"]),
        former_tenants=[],
        aliases=[],
    )


async def save_units(runtime: "Runtime", sandbox_id: uuid.UUID, units: list[dict[str, Any]]) -> int:
    """Store the units under the next revision and return it. The sandbox's lock is held
    shared throughout, as for any write, so Delete now waits for it or refuses it; raises
    SandboxClosed when the sandbox closed first, and UnitsCapped, storing nothing, after
    MAX_SAVES saves.

    The revision goes up before the object is written and is committed after, so an upload
    never sees a revision whose object is not there yet, and two saves take turns on the
    sandbox's row."""
    body = json.dumps({"units": units}, ensure_ascii=False).encode()
    async with writing_to(runtime.engine, sandbox_id) as connection:

        def work() -> int:
            with Session(connection) as session, session.begin():
                revision = session.execute(
                    update(Sandbox)
                    .where(Sandbox.id == sandbox_id, Sandbox.units_revision < MAX_SAVES)
                    .values(units_revision=Sandbox.units_revision + 1)
                    .returning(Sandbox.units_revision)
                ).scalar_one_or_none()
                if revision is None:
                    raise UnitsCapped
                runtime.s3.put_object(
                    Bucket=runtime.settings.s3_bucket,
                    Key=units_key(sandbox_id, revision),
                    Body=body,
                    ContentType="application/json",
                )
                return revision

        return await run_to_end(work)


def saved_marker(runtime: "Runtime", sandbox_id: uuid.UUID | None) -> str | None:
    if sandbox_id is None:
        return None
    with Session(runtime.engine) as session:
        revision = session.scalar(select(Sandbox.units_revision).where(Sandbox.id == sandbox_id))
    return units_marker(sandbox_id, revision or 0)


def document_units(runtime: "Runtime", document_id: uuid.UUID) -> list[Record]:
    """The units an upload was matched against: the object for the sandbox and revision on
    the document's own row, read afresh every time. Revision 0 means none were saved.
    Raises UnitsUnreadable, with no cause, when the row or the object is gone or the object
    is not what save_units wrote."""
    with Session(runtime.engine) as session:
        row = session.execute(
            select(Document.sandbox_id, Document.units_revision).where(Document.id == document_id)
        ).first()
    if row is None or row.sandbox_id is None or row.units_revision is None:
        raise UnitsUnreadable
    if row.units_revision == 0:
        return []
    try:
        content = runtime.read(units_key(row.sandbox_id, row.units_revision))
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in {"NoSuchKey", "404"}:
            raise
        raise UnitsUnreadable from None
    try:
        units = stored_units(content)
    except (ValueError, TypeError, RecursionError):
        raise UnitsUnreadable from None
    return [unit_record(row.sandbox_id, unit) for unit in units]
