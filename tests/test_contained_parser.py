"""The contained parser on this machine: what the child reads, how it normalizes, and that
only a reason code ever leaves it (plan PR 2: U4b, U13, and the parent's guards). The
limits themselves are Linux behaviour, proved in the app image (tests/browser/
test_parser_image.py)."""

import io
import json
import os
import time
import unicodedata
from pathlib import Path

import pytest
from pypdf import PageObject, PdfReader
from pypdf.errors import DependencyError

from docket.parse_child import cut, normalize, parse
from docket.parser import (
    LIMITS,
    MAX_OUTPUT_BYTES,
    Limits,
    Parsed,
    ParseQueue,
    ParserBusy,
    Refused,
    contained_parse,
)
from tests import hostile_pdfs
from tests.upload_pdfs import (
    aes_128_empty_password,
    aes_256,
    rc4_owner_only,
    text_pdf,
    unnormalized_text_pdf,
)

LONE_SURROGATES = chr(0xD800) + chr(0xDFFF)


def clean(text: str) -> bool:
    """No control character but \\n and \\t, no lone surrogate, and NFC already."""
    return (
        all(
            char in "\n\t"
            or (unicodedata.category(char) != "Cc" and not 0xD800 <= ord(char) <= 0xDFFF)
            for char in text
        )
        and unicodedata.normalize("NFC", text) == text
    )


# U4b


def test_normalize_keeps_line_breaks_and_tabs_and_drops_every_other_control_character():
    raw = "a\x01b\r\nc\rd\te\x7ff\x85g" + LONE_SURROGATES + "h"
    assert normalize(raw) == "ab\nc\nd\tefgh"


def test_normalize_composes_and_recomposes_to_nfc():
    # U+1D160 is excluded from composition, so NFC turns one character into three.
    assert normalize("\U0001d160") == "\U0001d158\U0001d165\U0001d16e"
    assert normalize("é") == "é"
    for raw in ["\U0001d160" * 3, "é\x01\r\n" + LONE_SURROGATES, "가"]:
        assert clean(normalize(raw))
        assert normalize(normalize(raw)) == normalize(raw)


def test_a_cut_never_leaves_a_prefix_that_composes_differently():
    text = normalize("a" * 9 + "\U0001d160")
    assert len(text) == 12
    for limit in range(1, 14):
        piece = cut(text, limit)
        assert len(piece) <= limit
        assert unicodedata.is_normalized("NFC", piece)
        assert text.startswith(piece)


async def test_the_child_normalizes_what_pypdf_extracts():
    result = await contained_parse(unnormalized_text_pdf())
    assert isinstance(result, Parsed), result
    assert clean(result.text)
    # The control character and the lone surrogate are gone, CR LF became one line break,
    # and the musical symbol came back as its three-character NFC form.
    assert result.text == "AA\nA\U0001d158\U0001d165\U0001d16eAA"


async def test_the_child_stops_at_the_character_cap_after_normalizing():
    long_lines = [["x" * 90 for _ in range(48)] for _ in range(20)]
    result = await contained_parse(text_pdf(long_lines), Limits(max_chars=5_000))
    assert isinstance(result, Parsed), result
    assert len(result.text) == 5_000
    full = await contained_parse(text_pdf(long_lines))
    assert isinstance(full, Parsed)
    assert len(full.text) == LIMITS.max_chars
    assert full.text.startswith(result.text)


# U13


def test_the_encrypted_fixtures_are_what_they_claim():
    rc4 = PdfReader(io.BytesIO(rc4_owner_only(["x"])))
    assert rc4.is_encrypted
    aes = PdfReader(io.BytesIO(aes_128_empty_password()))
    # The empty password checks out, and only reading needs AES.
    assert aes.is_encrypted and aes.decrypt("")
    with pytest.raises(DependencyError):
        aes.pages[0].extract_text()
    with pytest.raises(DependencyError):
        PdfReader(io.BytesIO(aes_256()))


async def test_an_owner_password_only_rc4_pdf_is_read_and_aes_is_refused_encrypted():
    rc4 = await contained_parse(rc4_owner_only(["Lease for unit 4B", "Tenant: Ada"]))
    assert rc4 == Parsed("Lease for unit 4B\nTenant: Ada\n", 1)
    assert await contained_parse(aes_128_empty_password()) == Refused("encrypted")
    assert await contained_parse(aes_256()) == Refused("encrypted")


# Pages and failures


async def test_twenty_pages_are_read_and_twenty_one_are_refused_unread():
    twenty = await contained_parse(text_pdf([[f"page {n}"] for n in range(20)]))
    assert isinstance(twenty, Parsed) and twenty.pages == 20
    assert await contained_parse(text_pdf([["p"]] * 21)) == Refused("too_many_pages")
    assert await contained_parse(hostile_pdfs.many_pages(5000)) == Refused("too_many_pages")


@pytest.mark.parametrize(
    "content",
    [
        b"%PDF-1.7 not a real file",
        hostile_pdfs.looping_page_tree(),
        hostile_pdfs.looping_page_tree_pair(),
        hostile_pdfs.flate_bomb_chained(),
        hostile_pdfs.text_operators(1_000_000),
    ],
    ids=["damaged", "self-loop", "pair-loop", "chained-bomb", "over-token-budget"],
)
async def test_every_parse_failure_leaves_only_parse_limit(content):
    assert await contained_parse(content) == Refused("parse_limit")


def write_child(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "child.py"
    path.write_text("import sys, time\n" + body)
    return path


@pytest.mark.parametrize(
    "body",
    [
        'print("not json")',
        'print(\'{"reason": "corrupt"}\')',
        'print(\'{"reason": "parse_limit", "detail": "%PDF bytes"}\')',
        'print(\'{"pages": 21, "text": ""}\')',
        'print(\'{"pages": true, "text": ""}\')',
        'print(\'{"pages": 1, "text": "' + "x" * (LIMITS.max_chars + 1) + "\"}')",
        'print(\'{"pages": 1, "text": "ok"}\'); sys.exit(3)',
        "import os; os.kill(os.getpid(), 9)",
    ],
    ids=[
        "not json",
        "unknown reason",
        "extra field",
        "too many pages",
        "pages not an int",
        "text over the cap",
        "nonzero exit",
        "killed",
    ],
)
async def test_an_answer_of_any_other_shape_is_parse_limit(tmp_path, body):
    child = write_child(tmp_path, "sys.stdin.buffer.read()\n" + body)
    assert await contained_parse(b"%PDF-", child=child) == Refused("parse_limit")


def padded_answer(tmp_path, total: int) -> Path:
    """A valid answer, then spaces up to total bytes: JSON allows trailing whitespace, so
    only the byte cap can refuse it."""
    answer = '{"pages": 1, "text": "ok"}'
    tmp_path.mkdir()
    return write_child(
        tmp_path,
        f"sys.stdin.buffer.read(); sys.stdout.write({answer!r} + ' ' * {total - len(answer)})",
    )


async def test_an_answer_past_the_output_cap_is_cut_off_and_refused(tmp_path):
    at_cap = padded_answer(tmp_path / "at", MAX_OUTPUT_BYTES)
    assert await contained_parse(b"%PDF-", child=at_cap) == Parsed("ok", 1)
    past_cap = padded_answer(tmp_path / "past", MAX_OUTPUT_BYTES + 1)
    assert await contained_parse(b"%PDF-", child=past_cap) == Refused("parse_limit")


async def test_a_child_past_the_wall_clock_is_killed_and_reaped(tmp_path):
    pid_file = tmp_path / "pid"
    child = write_child(
        tmp_path,
        f"import os; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(30)",
    )
    started = time.monotonic()
    assert await contained_parse(b"%PDF-", Limits(wall_seconds=1), child) == Refused("parse_limit")
    assert time.monotonic() - started < 5
    # A child still running, or killed but not yet waited for, still has its pid.
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


async def test_the_child_gets_an_empty_environment_and_isolated_python(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKET_TEST_SECRET", "must-not-reach-the-child")
    child = write_child(
        tmp_path,
        "import json, os\nsys.stdin.buffer.read()\n"
        "print(json.dumps({'pages': 0, 'text': json.dumps([dict(os.environ), "
        "sys.flags.isolated, os.getcwd()])}))",
    )
    result = await contained_parse(b"%PDF-", child=child)
    assert isinstance(result, Parsed), result
    environment, isolated, cwd = json.loads(result.text)
    # macOS adds __CF_USER_TEXT_ENCODING to every process; nothing of the parent's arrives.
    assert set(environment) <= {"__CF_USER_TEXT_ENCODING", "LC_CTYPE"}, environment
    assert isolated == 1
    assert cwd == "/"


# The queue


async def test_the_queue_holds_two_at_once_and_refuses_after_the_wait():
    queue = ParseQueue(2)
    async with queue.slot(1), queue.slot(1):
        started = time.monotonic()
        with pytest.raises(ParserBusy):
            async with queue.slot(0.2):
                pass
        assert 0.15 < time.monotonic() - started < 2
    async with queue.slot(0.1):
        pass


def test_a_pdf_over_the_page_cap_is_refused_before_any_page_is_extracted(monkeypatch):
    """Timing cannot prove the order: a refusal after an extraction cut short by the
    character cap is fast too. This counts the extractions themselves."""
    extracted = []

    def counting(page, *args, **kwargs):
        extracted.append(page)
        return "text"

    monkeypatch.setattr(PageObject, "extract_text", counting)
    lines = [["Lease page"]]
    assert parse(text_pdf(lines * 21), 20, LIMITS.max_chars) == {"reason": "too_many_pages"}
    assert extracted == []
    # The positive control: at the cap, every page is extracted through the patched method.
    assert parse(text_pdf(lines * 20), 20, LIMITS.max_chars)["pages"] == 20
    assert len(extracted) == 20
