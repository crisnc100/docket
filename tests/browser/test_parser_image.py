"""The contained parser in the app image, under the worker's limits (plan PR 2: U2, U3).

The limits are Linux behaviour, so these run in the image compose builds for the worker,
in `docker run --memory 768m --cpus 1`. They sit with the browser tests because their CI job
is the one that builds the images."""

import json
import subprocess
import textwrap
from pathlib import Path

import pytest

PUBLIC = Path(__file__).resolve().parent.parent / "public_pdfs"
IMAGE = "docket-v01-worker"
DENSE = "irs-p17-dense-text.pdf"


def in_image(script: str, *mounts: str, args: tuple[str, ...] = ()) -> list[dict]:
    """Run a Python script in the worker image and return the JSON lines it prints."""
    volumes = [arg for mount in mounts for arg in ("-v", mount)]
    result = subprocess.run(
        ["docker", "run", "--rm", "--memory", "768m", "--cpus", "1", "--network", "none"]
        + volumes
        + [IMAGE, "python", "-c", textwrap.dedent(script), *args],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]


# U2

PUBLIC_RUN = (
    f"DENSE = {DENSE!r}\n"
    + """
import asyncio, json, resource, time
from pathlib import Path
from docket.parser import LIMITS, Limits, Parsed, contained_parse

HALF = Limits(
    memory_bytes=LIMITS.memory_bytes // 2,
    cpu_seconds=LIMITS.cpu_seconds // 2,
    wall_seconds=LIMITS.wall_seconds / 2,
)

def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime

async def main():
    for path in sorted(Path("/pdfs").glob("*.pdf")):
        # The 142-page file runs with the real limits: the cap must refuse it fast.
        limits = LIMITS if path.name == DENSE else HALF
        before, started = cpu(), time.monotonic()
        result = await contained_parse(path.read_bytes(), limits)
        print(json.dumps({
            "file": path.name,
            "wall": time.monotonic() - started,
            "cpu": cpu() - before,
            "pages": result.pages if isinstance(result, Parsed) else None,
            "characters": len(result.text) if isinstance(result, Parsed) else None,
            "reason": None if isinstance(result, Parsed) else result.reason,
        }))

asyncio.run(main())
"""
)


def test_every_public_pdf_of_twenty_pages_or_fewer_is_read_within_half_of_each_limit():
    results = {row["file"]: row for row in in_image(PUBLIC_RUN, f"{PUBLIC}:/pdfs:ro")}
    assert set(results) == {path.name for path in PUBLIC.glob("*.pdf")}
    for name, row in results.items():
        if name == DENSE:
            continue
        # Each ran with half the memory, CPU and wall clock, so a pass here is a pass at
        # half of each real limit.
        assert row["reason"] is None, row
        assert 1 <= row["pages"] <= 20, row
    assert results["nara-jfk-104-10003-10041-scan.pdf"]["characters"] == 0
    # 18 dense pages hold about 129,000 characters, so the cap cuts them.
    assert results["irs-p4681-dense-18-pages.pdf"]["characters"] == 64_001
    dense = results[DENSE]
    # Refused by the page count before any text is extracted. Extracting all 142 pages takes
    # about 5 s of CPU on the M5, so 2.5 s fails an extraction on any host near its speed
    # and still passes a slower one that only counts pages.
    assert dense["reason"] == "too_many_pages", dense
    assert dense["pages"] is None, dense
    assert dense["wall"] < 2.5, dense
    assert dense["cpu"] < 2.5, dense


# U3

PROBE = """
import json, os, resource, signal, sys
sys.stdin.buffer.read()
from docket.parse_child import apply_limits
apply_limits(int(sys.argv[1]), int(sys.argv[2]))
try:
    open(f"/proc/{os.getppid()}/environ", "rb").read()
    environ = "readable"
except PermissionError:
    environ = "denied"
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
try:
    with open("/tmp/probe-write", "w") as handle:
        handle.write("x")
        handle.flush()
    writes = "allowed"
except OSError:
    writes = "refused"
try:
    hog = bytearray(300 * 1024 * 1024)
    memory = "allocated"
except MemoryError:
    memory = "refused"
limits = {
    name: resource.getrlimit(getattr(resource, "RLIMIT_" + name))
    for name in ("AS", "CPU", "FSIZE", "CORE", "NOFILE")
}
report = {
    "environment": dict(os.environ),
    "isolated": sys.flags.isolated,
    "environ": environ,
    "writes": writes,
    "memory": memory,
    "limits": limits,
    "nice": os.nice(0),
    "oom": open("/proc/self/oom_score_adj").read().strip(),
}
print(json.dumps({"pages": 0, "text": json.dumps(report)}))
"""


def probe_run(undumpable: bool) -> str:
    return (
        f"PROBE = {PROBE!r}\nUNDUMPABLE = {undumpable!r}\n"
        + """
import asyncio, os
from pathlib import Path
from docket.parser import contained_parse
from docket.worker import undumpable

Path("/tmp/probe.py").write_text(PROBE)
os.environ["DOCKET_PROBE_VALUE"] = "worker-only"
if UNDUMPABLE:
    undumpable()

async def main():
    result = await contained_parse(b"%PDF-", child=Path("/tmp/probe.py"))
    print(result.text)

asyncio.run(main())
"""
    )


def test_the_child_has_an_empty_environment_its_limits_and_no_way_into_the_worker():
    (report,) = in_image(probe_run(undumpable=True))
    # Python sets LC_CTYPE itself when it starts in the C locale (PEP 538); nothing comes
    # from the worker.
    assert report["environment"] in ({}, {"LC_CTYPE": "C.UTF-8"})
    assert report["isolated"] == 1
    assert report["environ"] == "denied"
    assert report["writes"] == "refused"
    assert report["memory"] == "refused"
    assert report["limits"] == {
        "AS": [256 * 1024 * 1024] * 2,
        "CPU": [10, 11],
        "FSIZE": [0, 0],
        "CORE": [0, 0],
        "NOFILE": [16, 16],
    }
    assert report["nice"] >= 10
    assert report["oom"] == "1000"


def test_without_undumpable_the_child_could_read_the_workers_variables():
    """The positive control: the same probe, with the worker left dumpable, reads them, so
    the "denied" above is the worker's doing and not an accident of the container."""
    (report,) = in_image(probe_run(undumpable=False))
    assert report["environ"] == "readable"


CPU_RUN = """
import asyncio, json, resource
from docket.parser import Limits, contained_parse
from tests.hostile_pdfs import text_operators

async def main():
    result = await contained_parse(text_operators(990_000), Limits(cpu_seconds=2, wall_seconds=30))
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    print(json.dumps({"reason": getattr(result, "reason", None),
                      "cpu": usage.ru_utime + usage.ru_stime}))

asyncio.run(main())
"""


def test_the_cpu_limit_stops_a_crafted_page_before_the_wall_clock():
    (row,) = in_image(CPU_RUN)
    # Unlimited, this page takes about 15 s of CPU.
    assert row["reason"] == "parse_limit"
    assert 1.5 < row["cpu"] < 4, row


UNSETTABLE_RUN = """
import asyncio, json, resource, sys
from pathlib import Path
from docket.parser import contained_parse

name, hard = sys.argv[1], int(sys.argv[2])
which = getattr(resource, "RLIMIT_" + name)
resource.setrlimit(which, (hard, hard))

async def main():
    result = await contained_parse(Path("/pdfs/irs-fw9-fillable-form.pdf").read_bytes())
    print(json.dumps({"reason": getattr(result, "reason", None)}))

asyncio.run(main())
"""


def unsettable_run(name: str, hard: int) -> dict:
    (row,) = in_image(UNSETTABLE_RUN, f"{PUBLIC}:/pdfs:ro", args=(name, str(hard)))
    return row


# The child inherits the hard limit and cannot raise it, so it asks for one more byte of
# memory or one more second of CPU than it is allowed. At exactly what it asks for, the
# same file is read, so the refusal comes from the limit and nothing else.
@pytest.mark.parametrize(
    ("name", "asked"),
    [("AS", 256 * 1024 * 1024), ("CPU", 11)],
)
def test_on_linux_a_limit_the_child_cannot_set_refuses_the_parse(name, asked):
    assert unsettable_run(name, asked - 1) == {"reason": "parse_limit"}
    assert unsettable_run(name, asked) == {"reason": None}
