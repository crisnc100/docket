"""The units form's route, PUT /sandbox/units, against Postgres and the S3 store (plan PR 3:
R3, R5, R11's pause, and the revision that makes a re-upload read again).

Hostile strings here are test data for the refusals: control characters, bad UTF-8 and a
lone surrogate, each of which must get the same fixed 422."""

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from docket.beta_samples import PAUSED, document_ceiling, units_ceiling
from docket.config import load_records
from docket.db import BetaFlag, BudgetLedger, Document, Sandbox
from docket.ingress import Ingress
from docket.llm.budget import load_prices
from docket.sandbox import SANDBOX_COOKIE, SandboxClosed, spent_cookie
from docket.sweep import CATCHING_UP, DELETED, SWEPT
from docket.units import (
    BAD_UNITS,
    UNITS_ENDING,
    form_units,
    save_units,
    stored_units,
    units_key,
    units_marker,
)
from docket.uploads import UPLOADS_OFF, set_uploads
from tests.sandboxes import make_sandbox
from tests.test_sandbox_routes import RecordingTemporal, beta_app, visitor
from tests.test_sandbox_routes import beta_runtime as beta_runtime
from tests.test_sandbox_routes import clean_environment as clean_environment

HAIKU = load_prices().ceiling("claude-haiku-5-5")
FOUR_BYTES = "\U0010ffff"
PDF = b"%PDF-1.4\n% units test\n"


def body(units: list[dict]) -> bytes:
    # Sent as the page sends it: JSON.stringify leaves non-ASCII text unescaped.
    return json.dumps({"units": units}, ensure_ascii=False).encode()


def unit(address: str, *tenants: str) -> dict:
    return {"address": address, "tenants": list(tenants)}


def sandboxes(engine) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Sandbox)) or 0


def objects(runtime, prefix: str = "sbx/") -> list[str]:
    listed = runtime.s3.list_objects_v2(Bucket=runtime.settings.s3_bucket, Prefix=prefix)
    return sorted(item["Key"] for item in listed.get("Contents", []))


def put(http, content: bytes, token: str | None = None):
    http.cookies.clear()
    return http.put("/sandbox/units", content=content, headers=visitor(token))


# R3


async def test_a_bad_form_gets_one_fixed_422_and_writes_nothing(beta_runtime):
    set_uploads(beta_runtime.engine, True)
    bad = [
        body([unit("1 Elm St")] * 11),
        body([unit("x" * 101)]),
        body([unit("1 Elm St", "y" * 61)]),
        body([unit("1 Elm\x00 St")]),
        body([unit("1 Elm St", "Jane\x07Roe")]),
        b'{"units": [{"address": "1 Elm \xff St", "tenants": []}]}',
        b'{"units": [{"address": "1 Elm \\ud800 St", "tenants": []}]}',
        b"not json",
        b"",
    ]
    async with beta_app(beta_runtime, RecordingTemporal()) as (_, http):
        for content in bad:
            response = await put(http, content)
            assert response.status_code == 422, content
            assert response.json() == {"detail": BAD_UNITS}
            assert "set-cookie" not in response.headers
    assert sandboxes(beta_runtime.engine) == 0
    assert objects(beta_runtime) == []


async def test_the_largest_form_in_four_byte_characters_is_saved(beta_runtime):
    set_uploads(beta_runtime.engine, True)
    largest = [unit(FOUR_BYTES * 100, *[FOUR_BYTES * 60] * 3) for _ in range(10)]
    async with beta_app(beta_runtime, RecordingTemporal()) as (_, http):
        response = await put(http, body(largest))
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["revision"] == 1
    assert [item["id"] for item in saved["units"]] == [f"UNIT-{n}" for n in range(9001, 9011)]
    # A visitor with no cookie gets a new sandbox, as any first write does.
    assert response.headers["set-cookie"].startswith(SANDBOX_COOKIE + "=")
    with Session(beta_runtime.engine) as session:
        sandbox_id, revision = session.execute(select(Sandbox.id, Sandbox.units_revision)).one()
    assert revision == 1
    assert objects(beta_runtime) == [units_key(sandbox_id, 1)]
    stored = stored_units(beta_runtime.read(units_key(sandbox_id, 1)))
    assert stored == form_units({"units": largest}) == saved["units"]


async def test_units_wait_on_the_uploads_switch_and_a_recent_sweep_before_any_write(
    beta_runtime,
):
    engine = beta_runtime.engine
    async with beta_app(beta_runtime, RecordingTemporal()) as (_, http):
        response = await put(http, body([unit("1 Elm St")]))
        assert (response.status_code, response.json()) == (503, {"detail": UPLOADS_OFF})
        set_uploads(engine, True)
        with Session(engine) as session, session.begin():
            session.execute(delete(BetaFlag).where(BetaFlag.name == SWEPT))
        response = await put(http, body([unit("1 Elm St")]))
        assert (response.status_code, response.json()) == (503, {"detail": CATCHING_UP})
    assert sandboxes(engine) == 0 and objects(beta_runtime) == []


async def test_an_ending_or_ended_sandbox_takes_no_units(beta_runtime):
    engine = beta_runtime.engine
    set_uploads(engine, True)
    _, ending = make_sandbox(engine, minutes_left=3)
    _, closed = make_sandbox(engine, closed=True)
    async with beta_app(beta_runtime, RecordingTemporal()) as (_, http):
        response = await put(http, body([unit("1 Elm St")]), ending)
        assert response.status_code == 409
        assert response.json() == {"detail": UNITS_ENDING, "code": "sandbox_ending"}
        response = await put(http, body([unit("1 Elm St")]), closed)
        assert response.status_code == 409 and response.json()["code"] == "sandbox_ended"
        assert response.headers["set-cookie"] == spent_cookie()
    assert objects(beta_runtime) == []


async def test_less_headroom_than_the_upload_ceiling_pauses_uploads_but_not_units(beta_runtime):
    engine = beta_runtime.engine
    set_uploads(engine, True)
    samples = document_ceiling(HAIKU, [record.record_id for record in load_records()])
    # Enough for a sample, not for an upload, whose choose call carries the units.
    with Session(engine) as session, session.begin():
        session.execute(
            insert(BudgetLedger).values(
                day=datetime.now(UTC).date(), spent_usd=Decimal("1.00") - samples
            )
        )
    assert units_ceiling(HAIKU) > samples
    _, token = make_sandbox(engine)
    async with beta_app(beta_runtime, RecordingTemporal()) as (_, http):
        state = await http.get("/sandbox/documents", headers=visitor(token))
        assert state.json() == {"state": "paused"}
        sent = await http.post("/sandbox/documents", content=PDF, headers=visitor(token))
        assert (sent.status_code, sent.json()) == (503, {"detail": PAUSED})
        assert (await http.get("/beta/samples", headers=visitor(token))).json()["state"] == (
            "ready"
        )
        assert (await put(http, body([unit("1 Elm St")]), token)).status_code == 200


# R5


async def test_each_visitor_sees_only_their_own_units_and_delete_now_takes_them(beta_runtime):
    engine = beta_runtime.engine
    set_uploads(engine, True)
    first, first_token = make_sandbox(engine)
    second, second_token = make_sandbox(engine)
    async with beta_app(beta_runtime, RecordingTemporal()) as (_, http):
        for _ in range(2):
            saved = await put(http, body([unit("A MARKER 1 Elm St")]), first_token)
            assert saved.status_code == 200, saved.text
        saved = await put(http, body([unit("B MARKER 2 Oak Ave")]), second_token)
        assert saved.json()["revision"] == 1

        async def revision(token):
            http.cookies.clear()
            return (await http.get("/sandbox/units", headers=visitor(token))).json()

        assert await revision(first_token) == {"marker": units_marker(first, 2)}
        assert await revision(second_token) == {"marker": units_marker(second, 1)}
        assert await revision(None) == {"marker": None}
        # The route never hands units back, to their owner or anyone else.
        for token in (first_token, second_token, None):
            http.cookies.clear()
            for path in ("/sandbox/units", "/sandbox", "/review", "/sandbox/documents"):
                answer = await http.get(path, headers=visitor(token))
                assert b"MARKER" not in answer.content, path
        assert objects(beta_runtime, f"sbx/{first}/") == [
            units_key(first, 1),
            units_key(first, 2),
        ]
        http.cookies.clear()
        deleted = await http.delete("/sandbox", headers=visitor(first_token))
        assert deleted.json() == {"deleted": True, "detail": DELETED}
    assert objects(beta_runtime) == [units_key(second, 1)]


async def test_a_save_after_delete_now_writes_nothing(beta_runtime):
    sandbox_id, _ = make_sandbox(beta_runtime.engine, closed=True)
    try:
        await save_units(beta_runtime, sandbox_id, form_units({"units": [unit("1 Elm St")]}))
    except SandboxClosed:
        pass
    else:
        raise AssertionError("A closed sandbox took units")
    assert objects(beta_runtime) == []


async def test_two_saves_at_once_take_turns_and_each_keeps_its_own_units(beta_runtime):
    sandbox_id, _ = make_sandbox(beta_runtime.engine)
    forms = [form_units({"units": [unit(f"{n} Elm St")]}) for n in (1, 2)]
    revisions = await asyncio.gather(*(save_units(beta_runtime, sandbox_id, f) for f in forms))
    assert sorted(revisions) == [1, 2]
    for revision, units in zip(revisions, forms, strict=True):
        assert stored_units(beta_runtime.read(units_key(sandbox_id, revision))) == units


# Re-reading after a change: the revision is part of an upload's identity.


async def test_the_same_upload_after_a_change_of_units_is_a_new_document(beta_runtime):
    sandbox_id, _ = make_sandbox(beta_runtime.engine)
    temporal = RecordingTemporal()
    ingress = Ingress(beta_runtime, temporal)

    async def upload() -> str:
        return await ingress.submit(PDF, "upload.pdf", source="upload", sandbox=sandbox_id)

    before = await upload()
    assert await upload() == before
    await save_units(beta_runtime, sandbox_id, form_units({"units": [unit("1 Elm St")]}))
    after = await upload()
    assert after != before and await upload() == after
    # A sample of the same bytes is matched against no units and keeps its own document.
    sample = await ingress.submit(PDF, "sample.pdf", source="sample", sandbox=sandbox_id)
    assert sample not in {before, after}
    with Session(beta_runtime.engine) as session:
        revisions = {
            str(document.id): document.units_revision
            for document in session.scalars(select(Document))
        }
    assert revisions == {before: 0, after: 1, sample: None}
    assert {request.document_id for request in temporal.started} == {before, after, sample}
