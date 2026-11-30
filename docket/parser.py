"""The contained parser: a visitor's uploaded PDF is read in a child process with hard limits,
so a crafted file can cost one parse slot for a few seconds and nothing more.

The limits come from measuring pypdf 7.0.0 in the app image (builds/sandbox/measure.md):
real files of 20 pages or fewer peak at 73 MiB of address space and 0.45 s of CPU, while
a 10 KB crafted page costs 15 s of CPU. CPU, not memory, is what an attacker controls
cheaply, and the page cap limits text size, not cost. Samples never come here.
"""

import asyncio
import contextlib
import json
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from docket.failpoints import fire
from docket.parse_child import ENCRYPTED, PARSE_LIMIT, TOO_MANY_PAGES

CHILD = Path(__file__).with_name("parse_child.py")
REASONS = frozenset({PARSE_LIMIT, TOO_MANY_PAGES, ENCRYPTED})
# 64,001 characters at 4 UTF-8 bytes, plus escapes, stays far under this.
MAX_OUTPUT_BYTES = 1024 * 1024
# Two children at 256 MiB beside the worker's own 200 MiB or more fit its 768 MiB.
PARSES_AT_ONCE = 2


@dataclass(frozen=True)
class Limits:
    memory_bytes: int = 256 * 1024 * 1024
    cpu_seconds: int = 10
    # The worker has one CPU, so two busy children each get half of it; the wall clock
    # then stops a hostile one first, at about 6 s of CPU.
    wall_seconds: float = 12
    max_pages: int = 20
    # Matching refuses a body over 64,000 characters (docket/core/candidates.py), so one
    # more holds the document input_too_large instead of matching a cut text.
    max_chars: int = 64_001


LIMITS = Limits()


@dataclass(frozen=True)
class Parsed:
    text: str
    pages: int


@dataclass(frozen=True)
class Refused:
    reason: str


class ParserBusy(Exception):
    """Every parse slot stayed taken for as long as the activity could wait."""


async def _exchange(process: asyncio.subprocess.Process, content: bytes) -> bytes | None:
    """Send the PDF and read the answer, or None once the answer passes the output cap."""
    assert process.stdin is not None and process.stdout is not None
    stdin, stdout = process.stdin, process.stdout

    async def feed() -> None:
        try:
            stdin.write(content)
            await stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            stdin.close()

    feeding = asyncio.create_task(feed())
    try:
        answer = bytearray()
        while chunk := await stdout.read(64 * 1024):
            answer += chunk
            if len(answer) > MAX_OUTPUT_BYTES:
                return None
        await feeding
        return bytes(answer)
    finally:
        feeding.cancel()


def _read_answer(answer: bytes, limits: Limits) -> Parsed | Refused:
    """Only an answer of exactly the expected shape counts; anything else is parse_limit."""
    try:
        value = json.loads(answer)
    except ValueError:
        return Refused(PARSE_LIMIT)
    if isinstance(value, dict) and set(value) == {"reason"} and value["reason"] in REASONS:
        return Refused(value["reason"])
    if (
        isinstance(value, dict)
        and set(value) == {"pages", "text"}
        and type(value["pages"]) is int
        and 0 <= value["pages"] <= limits.max_pages
        and isinstance(value["text"], str)
        and len(value["text"]) <= limits.max_chars
    ):
        return Parsed(value["text"], value["pages"])
    return Refused(PARSE_LIMIT)


async def contained_parse(
    content: bytes, limits: Limits = LIMITS, child: Path = CHILD
) -> Parsed | Refused:
    """Read a PDF in a fresh child with an empty environment. Its error output is thrown
    away, and no error from it leaves this function: only a reason code."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        str(child),
        str(limits.memory_bytes),
        str(limits.cpu_seconds),
        str(limits.max_pages),
        str(limits.max_chars),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={},
        cwd="/",
        start_new_session=True,
    )
    fire("parse.child_started")
    try:
        async with asyncio.timeout(limits.wall_seconds):
            answer = await _exchange(process, content)
            code = await process.wait()
    except TimeoutError:
        return Refused(PARSE_LIMIT)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if answer is None or code != 0:
        return Refused(PARSE_LIMIT)
    return _read_answer(answer, limits)


class ParseQueue:
    """At most PARSES_AT_ONCE parses in this worker. The wait is an await in the activity's
    coroutine, so a waiting upload holds no thread."""

    def __init__(self, at_once: int = PARSES_AT_ONCE):
        self.slots = asyncio.Semaphore(at_once)

    @contextlib.asynccontextmanager
    async def slot(self, wait_seconds: float) -> AsyncIterator[None]:
        try:
            async with asyncio.timeout(wait_seconds):
                await self.slots.acquire()
        except TimeoutError as exc:
            raise ParserBusy from exc
        try:
            yield
        finally:
            self.slots.release()
