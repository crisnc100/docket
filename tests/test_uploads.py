"""The upload route, POST /sandbox/documents (plan PR 2: U6, U7, U11). Every refusal that
needs no body comes before a byte of it is read, and a body refused on the way in gives its
slot back."""

import asyncio
import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import Date, cast, func, insert, select
from sqlalchemy.orm import Session

from docket import api, uploads
from docket.beta import address_hash
from docket.db import Sandbox, UploadCount, UploadSend
from docket.sandbox import SANDBOX_COOKIE, SANDBOX_ENDED
from docket.uploads import (
    ADDRESS_DAY_CAPPED,
    BUSY,
    DAY_CAPPED,
    HOURLY_CAPPED,
    NOT_PDF,
    TOO_LARGE,
    TOO_SLOW,
    UPLOAD_ENDING,
    UPLOADS_OFF,
    set_uploads,
)
from tests.sandboxes import make_sandbox, sandbox_cookie
from tests.test_beta_gate import BASE, beta_client, beta_settings

PDF = b"%PDF-1.7 a visitor's file"
ADDRESS = "198.51.100.7"


class FakeIngress:
    def __init__(self):
        self.submitted = []

    async def submit(self, content, filename, on_stored=None, **kwargs):
        self.submitted.append((content, filename, kwargs))
        if on_stored is not None:
            on_stored()
        return str(uuid.uuid4())


def headers(token: str | None = None, address: str = ADDRESS) -> dict:
    return {"Origin": BASE, "X-Forwarded-For": address} | (
        {"Cookie": sandbox_cookie(token)} if token else {}
    )


def raw(token: str | None = None, address: str = ADDRESS) -> list[tuple[bytes, bytes]]:
    return [
        (key.lower().encode(), value.encode()) for key, value in headers(token, address).items()
    ]


async def send_raw(app, path, header_list, body=b"x" * 1024, more=True, delay=0.0, limit=None):
    """Send a request straight to the app, counting how often it reads the body. With more,
    the body never ends."""
    reads, messages = 0, []

    async def receive():
        nonlocal reads
        reads += 1
        await asyncio.sleep(delay)
        if limit is not None and reads > limit:
            await asyncio.Event().wait()
        return {"type": "http.request", "body": body, "more_body": more}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"docket.example.test"), *header_list],
        "client": ("127.0.0.1", 1),
        "server": ("docket.example.test", 443),
    }
    await asyncio.wait_for(app(scope, receive, send), 10)
    start = next(message for message in messages if message["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], reads, body


def counted(engine, address: str = ADDRESS) -> tuple[int, int]:
    """The address's slots, and today's overall count."""
    hashed = address_hash(beta_settings(), address)
    with Session(engine) as session:
        mine = session.scalar(select(func.count()).where(UploadSend.address_hash == hashed))
        today = session.scalar(
            select(func.coalesce(func.sum(UploadCount.count), 0)).select_from(UploadCount)
        )
    return int(mine or 0), int(today or 0)


@pytest.fixture()
def uploads_on(postgres_engine):
    set_uploads(postgres_engine, True)
    return postgres_engine


# U7


async def test_with_no_row_or_the_switch_off_uploads_are_refused_before_any_body(
    postgres_engine,
):
    _, token = make_sandbox(postgres_engine)
    async with beta_client(engine=postgres_engine) as (http, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        for turned in (None, False):
            if turned is not None:
                set_uploads(postgres_engine, turned)
            assert (await http.get("/sandbox/documents")).json() == {"state": "off"}
            status, reads, body = await send_raw(app, "/sandbox/documents", raw(token))
            assert (status, reads) == (503, 0)
            assert UPLOADS_OFF in body.decode()
        set_uploads(postgres_engine, True)
        assert (await http.get("/sandbox/documents")).json() == {"state": "ready"}
        response = await http.post("/sandbox/documents", content=PDF, headers=headers(token))
        assert response.status_code == 200, response.text
    assert ingress.submitted[0][0] == PDF
    assert counted(postgres_engine) == (1, 1)


# U6


async def test_the_sixth_upload_in_an_hour_is_refused_before_its_body(uploads_on):
    _, token = make_sandbox(uploads_on)
    async with beta_client(engine=uploads_on) as (http, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        for _ in range(5):
            response = await http.post("/sandbox/documents", content=PDF, headers=headers(token))
            assert response.status_code == 200, response.text
        status, reads, body = await send_raw(app, "/sandbox/documents", raw(token))
        assert (status, reads) == (429, 0)
        assert HOURLY_CAPPED in body.decode() and "later" in HOURLY_CAPPED
    assert len(ingress.submitted) == 5
    assert counted(uploads_on) == (5, 5)


async def test_the_sixteenth_in_a_day_and_the_hundred_and_first_overall_say_tomorrow(
    uploads_on,
):
    _, token = make_sandbox(uploads_on)
    hashed = address_hash(beta_settings(), ADDRESS)
    with Session(uploads_on) as session, session.begin():
        for hours in range(15):
            session.execute(
                insert(UploadSend).values(
                    address_hash=hashed, at=func.now() - timedelta(hours=1, minutes=hours * 30)
                )
            )
    async with beta_client(engine=uploads_on) as (_, _, _, app):
        app.state.ingress = FakeIngress()
        status, reads, body = await send_raw(app, "/sandbox/documents", raw(token))
        assert (status, reads) == (429, 0)
        assert ADDRESS_DAY_CAPPED in body.decode() and "tomorrow" in ADDRESS_DAY_CAPPED
        with Session(uploads_on) as session, session.begin():
            session.execute(
                insert(UploadCount).values(
                    day=cast(func.timezone("UTC", func.now()), Date), count=100
                )
            )
        status, reads, body = await send_raw(app, "/sandbox/documents", raw(token, "203.0.113.9"))
        assert (status, reads) == (429, 0)
        assert DAY_CAPPED in body.decode() and "tomorrow" in DAY_CAPPED
    # Rows older than a day no longer count.
    with Session(uploads_on) as session, session.begin():
        session.execute(UploadSend.__table__.update().values(at=func.now() - timedelta(hours=25)))
        session.execute(UploadCount.__table__.delete())
    async with beta_client(engine=uploads_on) as (http, _, _, app):
        app.state.ingress = FakeIngress()
        response = await http.post("/sandbox/documents", content=PDF, headers=headers(token))
        assert response.status_code == 200, response.text
    assert counted(uploads_on) == (1, 1)


async def test_two_addresses_in_one_slash_64_share_a_count(uploads_on):
    _, token = make_sandbox(uploads_on)
    async with beta_client(engine=uploads_on) as (http, _, _, app):
        app.state.ingress = FakeIngress()
        for host in range(5):
            response = await http.post(
                "/sandbox/documents", content=PDF, headers=headers(token, f"2001:db8::{host + 1}")
            )
            assert response.status_code == 200, response.text
        status, reads, _ = await send_raw(app, "/sandbox/documents", raw(token, "2001:db8::ff"))
        assert (status, reads) == (429, 0)
        other = await http.post(
            "/sandbox/documents", content=PDF, headers=headers(token, "2001:db8:1::1")
        )
        assert other.status_code == 200


async def test_a_refused_body_gives_its_slot_back(uploads_on, monkeypatch):
    _, token = make_sandbox(uploads_on)
    monkeypatch.setattr(uploads, "BODY_DEADLINE_SECONDS", 0.3)
    async with beta_client(engine=uploads_on) as (http, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        not_pdf = await http.post(
            "/sandbox/documents", content=b"<html><script>", headers=headers(token)
        )
        assert (not_pdf.status_code, not_pdf.json()["detail"]) == (415, NOT_PDF)
        assert counted(uploads_on) == (0, 0)
        declared = await http.post(
            "/sandbox/documents",
            content=b"%PDF-" + b"x" * (3 * 1024 * 1024),
            headers=headers(token),
        )
        assert (declared.status_code, declared.json()["detail"]) == (413, TOO_LARGE)
        # The same, with no length declared: refused once it passes 3 MiB, no later.
        status, reads, body = await send_raw(
            app,
            "/sandbox/documents",
            raw(token) + [(b"transfer-encoding", b"chunked")],
            body=b"%PDF-" + b"x" * (64 * 1024 - 5),
        )
        assert status == 413 and TOO_LARGE in body.decode()
        assert reads == 3 * 16 + 1
        slow = await send_raw(app, "/sandbox/documents", raw(token), body=b"%PDF-", delay=0.2)
        assert slow[0] == 408 and TOO_SLOW in slow[2].decode()
        assert counted(uploads_on) == (0, 0)
        assert ingress.submitted == []
        # The slots are back: five more go through.
        for _ in range(5):
            response = await http.post("/sandbox/documents", content=PDF, headers=headers(token))
            assert response.status_code == 200, response.text


async def test_a_fourth_body_at_once_is_told_busy_and_refunded(uploads_on):
    _, token = make_sandbox(uploads_on)
    async with beta_client(engine=uploads_on) as (_, _, _, app):
        app.state.ingress = FakeIngress()
        # Three bodies that start like a PDF and then stall, each in its own address.
        stalled = [
            asyncio.create_task(
                send_raw(
                    app,
                    "/sandbox/documents",
                    raw(token, f"192.0.2.{n}"),
                    body=b"%PDF-",
                    limit=1,
                )
            )
            for n in range(1, 4)
        ]
        for _ in range(100):
            if counted(uploads_on, "192.0.2.3")[0] == 1 and app.state.body_slots.free == 0:
                break
            await asyncio.sleep(0.05)
        assert app.state.body_slots.free == 0
        status, _, body = await send_raw(app, "/sandbox/documents", raw(token, "192.0.2.4"))
        assert status == 503 and BUSY in body.decode()
        assert counted(uploads_on, "192.0.2.4")[0] == 0
        for task in stalled:
            task.cancel()
        await asyncio.gather(*stalled, return_exceptions=True)
        await asyncio.sleep(0.2)
        # Cancelled bodies are refunded too.
        assert [counted(uploads_on, f"192.0.2.{n}")[0] for n in range(1, 4)] == [0, 0, 0]
        assert app.state.body_slots.free == 3


async def test_a_new_visitor_gets_a_sandbox_and_an_ending_or_ended_one_is_refused(uploads_on):
    _, ending = make_sandbox(uploads_on, minutes_left=3)
    _, ended = make_sandbox(uploads_on, closed=True)
    async with beta_client(engine=uploads_on) as (http, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        fresh = await http.post("/sandbox/documents", content=PDF, headers=headers())
        assert fresh.status_code == 200
        assert fresh.headers["set-cookie"].startswith(SANDBOX_COOKIE + "=")
        http.cookies.clear()
        late = await http.post("/sandbox/documents", content=PDF, headers=headers(ending))
        assert (late.status_code, late.json()) == (
            409,
            {"detail": UPLOAD_ENDING, "code": "sandbox_ending"},
        )
        gone = await http.post("/sandbox/documents", content=PDF, headers=headers(ended))
        assert (gone.status_code, gone.json()["detail"]) == (409, SANDBOX_ENDED)
        # A new visitor whose body is refused leaves no open sandbox behind.
        http.cookies.clear()
        refused = await http.post("/sandbox/documents", content=b"GIF89a", headers=headers())
        assert refused.status_code == 415 and "set-cookie" not in refused.headers
    assert len(ingress.submitted) == 1
    assert ingress.submitted[0][1] == "upload.pdf"
    assert ingress.submitted[0][2]["source"] == "upload"
    with Session(uploads_on) as session:
        open_ones = session.scalar(
            select(func.count()).where(Sandbox.closed_at.is_(None), Sandbox.expires_at > func.now())
        )
    # The two made by make_sandbox that are still open, plus the fresh one.
    assert open_ones == 2


# U11


@pytest.mark.parametrize(
    "path", ["/SANDBOX/DOCUMENTS", "/sandbox/./documents", "/sandbox//documents"]
)
async def test_other_spellings_of_the_path_never_get_the_upload_allowance(uploads_on, path):
    _, token = make_sandbox(uploads_on)
    async with beta_client(engine=uploads_on) as (_, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        large = raw(token) + [(b"content-length", str(4 * 1000 * 1000).encode())]
        status, reads, _ = await send_raw(app, path, large)
        # No route has that spelling, so the gate refuses it before reading a byte, as it
        # does any body over 16 KB on a route that is not the upload route.
        assert (status, reads) == (404, 0)
        status, reads, _ = await send_raw(app, "/sandbox/documents", large)
        assert (status, reads) == (413, 0)
        status, reads, _ = await send_raw(app, "/beta/samples", large)
        assert (status, reads) == (413, 0)
    assert ingress.submitted == []


# The operator's switch, status line and sweep


def test_the_switch_command_turns_uploads_on_and_off_and_leaves_live_answers_alone(
    postgres_engine, monkeypatch
):
    from typer.testing import CliRunner

    from docket.beta_samples import live_answers_on
    from docket.beta_status import status_lines
    from docket.cli import app as cli
    from docket.uploads import uploads_on as switch_on
    from tests.test_beta_gate import beta_environment
    from tests.test_beta_samples import schema_url

    beta_environment(monkeypatch, DATABASE_URL=schema_url(postgres_engine))
    runner = CliRunner()
    assert not switch_on(postgres_engine)
    assert status_lines(postgres_engine, beta_settings())[-1].startswith("Uploads: off;")
    result = runner.invoke(cli, ["beta-switch", "uploads", "on"])
    assert (result.exit_code, result.output) == (0, "Uploads are on.\n")
    assert switch_on(postgres_engine) and live_answers_on(postgres_engine)
    assert status_lines(postgres_engine, beta_settings())[-1] == (
        "Uploads: on; in the last hour: 0; addresses at the limit of 5: 0; today: 0 of 100"
    )
    assert runner.invoke(cli, ["beta-switch", "uploads", "off"]).exit_code == 0
    assert not switch_on(postgres_engine) and live_answers_on(postgres_engine)
    assert runner.invoke(cli, ["beta-switch", "uploads", "maybe"]).exit_code == 2
    assert runner.invoke(cli, ["beta-switch", "on", "off"]).exit_code == 2
    assert runner.invoke(cli, ["beta-switch", "off"]).output == "Live answers are off.\n"
    assert not live_answers_on(postgres_engine) and not switch_on(postgres_engine)


def test_the_sweep_drops_upload_slots_after_a_day(postgres_engine):
    from docket.sweep import Deadline, postgres_pass

    hashed = address_hash(beta_settings(), ADDRESS)
    with Session(postgres_engine) as session, session.begin():
        for hours in (1, 23, 25):
            session.execute(
                insert(UploadSend).values(
                    address_hash=hashed, at=func.now() - timedelta(hours=hours)
                )
            )
    postgres_pass(postgres_engine, Deadline(50))
    assert counted(postgres_engine) == (2, 0)


async def test_a_request_cancelled_while_its_slot_is_taken_gives_it_back(uploads_on, monkeypatch):
    in_reserve, release = threading.Event(), threading.Event()

    def held_slot(session, hashed):
        taken = uploads.take_upload_slot(session, hashed)
        in_reserve.set()
        release.wait(10)
        return taken

    monkeypatch.setattr(api, "take_upload_slot", held_slot)
    async with beta_client(engine=uploads_on) as (_, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        # No cookie, so the reservation also makes a sandbox.
        sending = asyncio.create_task(send_raw(app, "/sandbox/documents", raw(), body=PDF))
        assert await asyncio.to_thread(in_reserve.wait, 10)
        sending.cancel()
        await asyncio.sleep(0.1)
        # The reservation commits after the cancel, as a thread cannot be stopped.
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await sending
    assert ingress.submitted == []
    assert counted(uploads_on) == (0, 0)
    with Session(uploads_on) as session:
        sandboxes = session.scalars(select(Sandbox)).all()
    assert len(sandboxes) == 1 and sandboxes[0].closed_at is not None
