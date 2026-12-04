import asyncio
import base64
import hashlib
import hmac
import json
import uuid

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from docket.corpus import NOT_SAMPLES, SAMPLE_CASE_TYPES, sample_document
from docket.db import Document, SampleCount, SampleSend, Sandbox
from docket.sample_preview import (
    BAD_TOKEN,
    EXPIRED_TOKEN,
    KEY_LABEL,
    PREVIEW_HEADER,
    PREVIEW_LIMIT,
    TOKEN_SECONDS,
    TOO_MANY_PREVIEWS,
    TokenRefused,
    sign,
    verify,
)
from tests.test_beta_gate import KEY, beta_client, beta_settings, cookie, open_sandbox
from tests.test_beta_samples import FakeIngress, local_client, visitor


def forged(settings, body: dict) -> str:
    """A token for any payload, signed with the server's real key."""
    address_key = settings.docket_address_key.get_secret_value().encode()
    key = hmac.new(address_key, KEY_LABEL, hashlib.sha256).digest()
    payload = json.dumps(body).encode()
    mac = hmac.new(key, payload, hashlib.sha256).digest()

    def encode(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{encode(payload)}.{encode(mac)}"


def payload(**overrides) -> dict:
    return {"kind": "sample", "case_type": "clean", "seed": 7, "expires": 2**40} | overrides


# The token names only what the server chose.


def test_a_signed_token_gives_back_its_case_type_and_seed():
    settings = beta_settings()
    assert verify(settings, sign(settings, "tenant_only", 12345)) == ("tenant_only", 12345)


def test_a_token_expires_after_its_window():
    settings = beta_settings()
    token = sign(settings, "clean", 1, now=1_000_000)
    assert verify(settings, token, now=1_000_000 + TOKEN_SECONDS - 1) == ("clean", 1)
    with pytest.raises(TokenRefused, match=EXPIRED_TOKEN):
        verify(settings, token, now=1_000_000 + TOKEN_SECONDS)


def test_a_token_signed_under_another_address_key_is_refused():
    token = sign(beta_settings(docket_address_key=SecretStr("o" * 32)), "clean", 1)
    with pytest.raises(TokenRefused, match=BAD_TOKEN):
        verify(beta_settings(), token)


def test_an_edited_payload_breaks_the_signature():
    settings = beta_settings()
    token = sign(settings, "clean", 1)
    encoded, mac = token.split(".")
    body = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    body["seed"] = 2
    edited = base64.urlsafe_b64encode(json.dumps(body).encode()).rstrip(b"=").decode()
    with pytest.raises(TokenRefused, match=BAD_TOKEN):
        verify(settings, f"{edited}.{mac}")


@pytest.mark.parametrize(
    "body",
    [
        *(payload(case_type=item) for item in sorted(NOT_SAMPLES)),
        payload(case_type="not-a-case"),
        payload(kind="payable"),
        payload(seed=-1),
        payload(seed=2**63),
        payload(seed=1.0),
        payload(seed=True),
        payload(seed="7"),
        payload(expires="never"),
        payload(file="JVBERi0="),
        {"kind": "sample", "case_type": "clean", "seed": 7},
        ["clean", 7],
    ],
)
def test_a_correctly_signed_token_outside_the_rules_is_refused(body):
    settings = beta_settings()
    with pytest.raises(TokenRefused, match=BAD_TOKEN):
        verify(settings, forged(settings, body))


@pytest.mark.parametrize("token", ["", ".", "a.b.c", "not-base64!.x", "e30.", "\ud800.x"])
def test_a_malformed_token_is_refused(token):
    with pytest.raises(TokenRefused, match=BAD_TOKEN):
        verify(beta_settings(), token)


def test_the_token_key_is_not_the_address_key():
    settings = beta_settings()
    token = sign(settings, "clean", 1)
    encoded, mac = token.split(".")
    raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    plain = hmac.new(KEY.encode(), raw, hashlib.sha256).digest()
    assert base64.urlsafe_b64encode(plain).rstrip(b"=").decode() != mac


# Previewing makes a file and nothing else.


async def test_a_preview_is_the_pdf_its_token_names():
    async with beta_client() as (http, _, _, _):
        response = await http.get(
            "/beta/samples/preview", params={"case_type": "address_only"}, headers=visitor()
        )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "no-store"
    case_type, seed = verify(beta_settings(), response.headers[PREVIEW_HEADER])
    assert case_type == "address_only"
    assert response.content == sample_document("address_only", seed).content


async def test_each_preview_is_a_fresh_server_chosen_file():
    async with beta_client() as (http, _, _, _):
        shown = [
            await http.get("/beta/samples/preview", params={"case_type": "clean"}) for _ in range(3)
        ]
    seeds = {verify(beta_settings(), item.headers[PREVIEW_HEADER])[1] for item in shown}
    assert len(seeds) == 3
    assert len({item.content for item in shown}) == 3


async def test_a_preview_writes_nothing_and_calls_nothing(monkeypatch):
    import docket.api

    def no_write(*args, **kwargs):
        raise AssertionError("A preview must not reserve a sandbox or a slot")

    monkeypatch.setattr(docket.api, "write_target", no_write)
    monkeypatch.setattr(docket.api, "take_slot", no_write)
    async with beta_client() as (http, _, temporal, app):
        app.state.ingress = ingress = FakeIngress()
        response = await http.get(
            "/beta/samples/preview", params={"case_type": "clean"}, headers=cookie()
        )
        assert response.status_code == 200, response.text
        assert "set-cookie" not in response.headers
    assert ingress.submitted == [] and ingress.payable_cases == []
    assert temporal.updates == []


async def test_a_preview_leaves_the_database_as_it_was(postgres_engine):
    async with beta_client(engine=postgres_engine) as (http, _, _, app):
        app.state.ingress = FakeIngress()
        for case_type in SAMPLE_CASE_TYPES:
            response = await http.get("/beta/samples/preview", params={"case_type": case_type})
            assert response.status_code == 200, response.text
            assert "set-cookie" not in response.headers
    with Session(postgres_engine) as session:
        for table in (Sandbox, Document, SampleSend, SampleCount):
            assert session.scalar(select(func.count()).select_from(table)) == 0, table


@pytest.mark.parametrize("case_type", [*sorted(NOT_SAMPLES), "not-a-case", ""])
async def test_a_preview_of_anything_but_a_listed_case_type_is_a_422(case_type):
    async with beta_client() as (http, _, _, _):
        response = await http.get("/beta/samples/preview", params={"case_type": case_type})
    assert response.status_code == 422
    assert response.json() == {"detail": "Send one case type from the list."}
    assert PREVIEW_HEADER.lower() not in response.headers


async def test_previews_are_limited_per_address_and_the_limit_is_silent_until_hit():
    async with beta_client() as (http, _, _, _):
        for index in range(PREVIEW_LIMIT):
            response = await http.get(
                "/beta/samples/preview",
                params={"case_type": "clean"},
                headers=visitor("198.51.100.30"),
            )
            assert response.status_code == 200, index
            assert not any("limit" in name.lower() for name in response.headers)
        refused = await http.get(
            "/beta/samples/preview",
            params={"case_type": "clean"},
            headers=visitor("198.51.100.30"),
        )
        assert refused.status_code == 429
        assert refused.json() == {"detail": TOO_MANY_PREVIEWS}
        assert PREVIEW_HEADER.lower() not in refused.headers
        other = await http.get(
            "/beta/samples/preview",
            params={"case_type": "clean"},
            headers=visitor("198.51.100.31"),
        )
        assert other.status_code == 200


def test_the_preview_route_answers_404_locally():
    from docket.api import create_app
    from tests.test_beta_gate import FakeTemporal, StartedRuntime

    async def run():
        runtime = StartedRuntime(
            beta_settings(docket_env="local", docket_review_token=SecretStr("t" * 32))
        )
        app = create_app(runtime, FakeTemporal())
        async with app.router.lifespan_context(app):
            async with local_client(app) as http:
                auth = {"Authorization": "Bearer " + "t" * 32}
                response = await http.get(
                    "/beta/samples/preview", params={"case_type": "clean"}, headers=auth
                )
                assert response.status_code == 404

    asyncio.run(run())


# Sending files the previewed file.


async def test_sending_a_preview_files_exactly_the_bytes_shown(postgres_engine):
    sandbox = open_sandbox(postgres_engine)
    async with beta_client(engine=postgres_engine) as (http, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        shown = await http.get(
            "/beta/samples/preview", params={"case_type": "very_long"}, headers=visitor()
        )
        response = await http.post(
            "/beta/samples",
            json={"token": shown.headers[PREVIEW_HEADER]},
            headers=visitor(),
        )
        assert response.status_code == 200, response.text
        assert uuid.UUID(response.json()["document_id"])
    [(content, filename, kwargs)] = ingress.submitted
    assert content == shown.content
    assert filename == "sample-very_long.pdf"
    assert kwargs["sandbox"] == sandbox


@pytest.mark.parametrize(
    "body",
    [
        {"case_type": "clean"},
        {"token": "not-a-token"},
        {"token": sign(beta_settings(docket_address_key=SecretStr("o" * 32)), "clean", 1)},
        {"token": forged(beta_settings(), payload(case_type="corrupt"))},
        {"token": forged(beta_settings(), payload(kind="payable"))},
        {"token": sign(beta_settings(), "clean", 1), "seed": 7},
        {"token": sign(beta_settings(), "clean", 1), "case_type": "clean"},
        {"token": 1},
        {"token": "x" * 1001},
        {},
        ["clean"],
    ],
)
async def test_a_send_without_a_valid_preview_token_is_a_422_that_counts_nothing(
    postgres_engine, body
):
    async with beta_client(engine=postgres_engine) as (http, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        response = await http.post("/beta/samples", json=body, headers=visitor())
        assert response.status_code == 422, response.text
        assert response.json() == {"detail": BAD_TOKEN}
    assert ingress.submitted == []
    with Session(postgres_engine) as session:
        assert session.scalar(select(func.count()).select_from(SampleSend)) == 0
        assert session.scalar(select(func.count()).select_from(Sandbox)) == 0


async def test_an_expired_preview_is_refused_with_its_own_message(postgres_engine):
    token = sign(beta_settings(), "clean", 1, now=0)
    async with beta_client(engine=postgres_engine) as (http, _, _, app):
        app.state.ingress = ingress = FakeIngress()
        response = await http.post("/beta/samples", json={"token": token}, headers=visitor())
        assert response.status_code == 422
        assert response.json() == {"detail": EXPIRED_TOKEN}
    assert ingress.submitted == []
