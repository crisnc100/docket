"""A preview token binds the sample a visitor was shown to the one they send. The server picks
the seed and signs it with the case type, so a visitor can only send a file the server chose
and showed them, never a seed or a file of their own."""

import base64
import binascii
import hashlib
import hmac
import json
import time

from docket.corpus import SAMPLE_CASE_TYPES
from docket.settings import Settings

PREVIEW_HEADER = "X-Sample-Token"
TOKEN_SECONDS = 15 * 60
SEED_BITS = 63
PREVIEW_LIMIT = 60
PREVIEW_WINDOW_SECONDS = 10 * 60
TOO_MANY_PREVIEWS = "Too many previews from your network. Try again in a few minutes."
BAD_TOKEN = "Send a sample you were shown."
EXPIRED_TOKEN = "That preview expired. Show another."
# A label no address can spell, so this key is never an address's counter hash.
KEY_LABEL = b"docket sample preview token"


class TokenRefused(ValueError):
    pass


def _key(settings: Settings) -> bytes:
    address_key = settings.docket_address_key.get_secret_value().encode()
    return hmac.new(address_key, KEY_LABEL, hashlib.sha256).digest()


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(settings: Settings, case_type: str, seed: int, now: float | None = None) -> str:
    expires = int((time.time() if now is None else now) + TOKEN_SECONDS)
    payload = json.dumps(
        {"kind": "sample", "case_type": case_type, "seed": seed, "expires": expires},
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    mac = hmac.new(_key(settings), payload, hashlib.sha256).digest()
    return f"{_encode(payload)}.{_encode(mac)}"


def verify(settings: Settings, token: str, now: float | None = None) -> tuple[str, int]:
    """The case type and seed a valid token names. The signature is checked before anything
    in the payload is trusted, and the payload is checked again after, so a token signed for
    another kind or a case type later left out is still refused."""
    try:
        encoded, mac = token.split(".")
        payload = _decode(encoded)
        signature = _decode(mac)
    except (ValueError, binascii.Error) as exc:
        raise TokenRefused(BAD_TOKEN) from exc
    expected = hmac.new(_key(settings), payload, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise TokenRefused(BAD_TOKEN)
    try:
        body = json.loads(payload)
    except ValueError as exc:
        raise TokenRefused(BAD_TOKEN) from exc
    if not isinstance(body, dict) or set(body) != {"kind", "case_type", "seed", "expires"}:
        raise TokenRefused(BAD_TOKEN)
    case_type, seed, expires = body["case_type"], body["seed"], body["expires"]
    if (
        body["kind"] != "sample"
        or case_type not in SAMPLE_CASE_TYPES
        or type(seed) is not int
        or not 0 <= seed < 2**SEED_BITS
        or type(expires) is not int
    ):
        raise TokenRefused(BAD_TOKEN)
    if expires <= (time.time() if now is None else now):
        raise TokenRefused(EXPIRED_TOKEN)
    return case_type, seed
