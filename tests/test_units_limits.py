"""The units route's limits and markers, and uploads while live answers are off (sandbox PR 3
fix round), against Postgres and the S3 store."""

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from docket.beta_samples import TURNED_OFF, set_live_answers
from docket.db import UploadSend
from docket.units import MAX_SAVES, UNITS_CAPPED, form_units, save_units, units_key, units_marker
from docket.uploads import set_uploads
from tests.sandboxes import make_sandbox
from tests.test_sandbox_routes import RecordingTemporal, beta_app, visitor
from tests.test_sandbox_routes import beta_runtime as beta_runtime
from tests.test_sandbox_routes import clean_environment as clean_environment
from tests.test_uploads import send_raw

UNITS = json.dumps({"units": [{"address": "1 Elm St", "tenants": ["Jane Roe"]}]}).encode()


def objects(runtime) -> list[str]:
    listed = runtime.s3.list_objects_v2(Bucket=runtime.settings.s3_bucket, Prefix="sbx/")
    return sorted(item["Key"] for item in listed.get("Contents", []))


async def test_the_thirty_first_save_is_refused_and_stores_nothing(beta_runtime):
    set_uploads(beta_runtime.engine, True)
    sandbox_id, token = make_sandbox(beta_runtime.engine)
    units = form_units(json.loads(UNITS))
    for _ in range(MAX_SAVES - 1):
        await save_units(beta_runtime, sandbox_id, units)
    async with beta_app(beta_runtime, RecordingTemporal()) as (_, http):
        last = await http.put("/sandbox/units", content=UNITS, headers=visitor(token))
        assert last.status_code == 200 and last.json()["revision"] == MAX_SAVES
        http.cookies.clear()
        refused = await http.put("/sandbox/units", content=UNITS, headers=visitor(token))
    assert refused.status_code == 429
    assert refused.json() == {"detail": UNITS_CAPPED, "code": "units_capped"}
    assert not any(char.isdigit() for char in UNITS_CAPPED)
    assert len(objects(beta_runtime)) == MAX_SAVES
    assert units_key(sandbox_id, MAX_SAVES + 1) not in objects(beta_runtime)


async def test_the_marker_names_the_sandbox_and_the_save(beta_runtime):
    set_uploads(beta_runtime.engine, True)
    first, first_token = make_sandbox(beta_runtime.engine)
    second, second_token = make_sandbox(beta_runtime.engine)
    async with beta_app(beta_runtime, RecordingTemporal()) as (_, http):

        async def marker(token):
            http.cookies.clear()
            return (await http.get("/sandbox/units", headers=visitor(token))).json()

        assert await marker(first_token) == {"marker": None}
        assert await marker(None) == {"marker": None}
        saves = []
        for token in (first_token, second_token):
            http.cookies.clear()
            saves.append(
                (await http.put("/sandbox/units", content=UNITS, headers=visitor(token))).json()
            )
        # Both sandboxes are at revision 1, and their markers still differ.
        assert [save["revision"] for save in saves] == [1, 1]
        assert saves[0]["marker"] == units_marker(first, 1) != units_marker(second, 1)
        assert await marker(first_token) == {"marker": saves[0]["marker"]}
        assert await marker(second_token) == {"marker": saves[1]["marker"]}
        # Never the cookie.
        assert first_token not in json.dumps(saves) and second_token not in json.dumps(saves)


async def test_with_live_answers_off_uploads_are_refused_before_a_slot_or_body(beta_runtime):
    engine = beta_runtime.engine
    set_uploads(engine, True)
    set_live_answers(engine, False)
    _, token = make_sandbox(engine)
    async with beta_app(beta_runtime, RecordingTemporal()) as (app, http):
        state = await http.get("/sandbox/documents", headers=visitor(token))
        assert state.json() == {"state": "answers_off"}
        refused = await http.post(
            "/sandbox/documents", content=b"%PDF-1.4\n", headers=visitor(token)
        )
        assert (refused.status_code, refused.json()) == (503, {"detail": TURNED_OFF})
        headers = [(key.lower().encode(), value.encode()) for key, value in visitor(token).items()]
        status, reads, _ = await send_raw(app, "/sandbox/documents", headers)
        assert (status, reads) == (503, 0)
        # Saving units costs nothing, so it still works.
        http.cookies.clear()
        saved = await http.put("/sandbox/units", content=UNITS, headers=visitor(token))
        assert saved.status_code == 200
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(UploadSend)) == 0
