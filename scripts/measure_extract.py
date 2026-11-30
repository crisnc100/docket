"""Measures today's extract_document on PDFs, one container per file, under the worker's limits.

    uv run python scripts/measure_extract.py run <image> <pdf-dir> [--task extract|pages]

Each file gets its own `docker run --memory 768m --cpus 1 --network none`, so a file that
exhausts memory cannot spoil the next measurement. Inside, a small parent runs the parse in
a child process: when the kernel's OOM killer picks the child, the parent survives to read
the cgroup's peak and report "killed". The PDFs are mounted read-only.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

LIMITS = ["--memory", "768m", "--cpus", "1"]

CHILD = r"""
import atexit, json, sys
task, path = sys.argv[1], sys.argv[2]
# Address space is what RLIMIT_AS caps, and it runs well above resident memory.
def vm_peak():
    for line in open("/proc/self/status"):
        if line.startswith("VmPeak:"):
            print(json.dumps({"vm_peak_mib": round(int(line.split()[1]) / 1024)}))
atexit.register(vm_peak)
data = open(path, "rb").read()
try:
    if task == "pages":
        import io
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        print(json.dumps({"outcome": "finished", "pages": len(reader.pages)}))
    else:
        from docket.core.extraction import Extracted, extract_document
        result = extract_document(data)
        if isinstance(result, Extracted):
            print(json.dumps({"outcome": "finished", "pages": result.page_count,
                              "characters": len(result.text)}))
        else:
            print(json.dumps({"outcome": "rejected", "reason": result.reason.value}))
except BaseException as exc:
    cause = exc.__cause__
    print(json.dumps({
        "outcome": "error",
        "error": type(exc).__name__,
        "cause": type(cause).__name__ if cause else None,
        "detail": str(cause or exc)[:160],
    }))
"""


def read_cgroup(name: str) -> str:
    try:
        return Path("/sys/fs/cgroup", name).read_text().strip()
    except OSError:
        return ""


def inside(task: str, path: str, wall: float) -> None:
    import resource

    start = time.monotonic()
    child = subprocess.Popen(
        [sys.executable, "-c", CHILD, task, path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    timed_out = False
    try:
        out, err = child.communicate(timeout=wall)
    except subprocess.TimeoutExpired:
        child.kill()
        out, err = child.communicate()
        timed_out = True
    elapsed = time.monotonic() - start
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    events = dict(line.split() for line in read_cgroup("memory.events").splitlines())
    record: dict[str, object] = {
        "wall_s": round(elapsed, 2),
        "cpu_s": round(usage.ru_utime + usage.ru_stime, 2),
        # Linux reports ru_maxrss in KiB.
        "child_rss_mib": round(usage.ru_maxrss / 1024),
        "cgroup_peak_mib": round(int(read_cgroup("memory.peak") or 0) / 2**20),
        "swap_peak_mib": round(int(read_cgroup("memory.swap.peak") or 0) / 2**20),
        "oom_kills": int(events.get("oom_kill", 0)),
        "returncode": child.returncode,
    }
    if timed_out:
        record["outcome"] = "timeout"
    elif child.returncode < 0:
        record["outcome"] = "killed"
        record["signal"] = -child.returncode
    else:
        try:
            for line in out.decode().strip().splitlines():
                record.update(json.loads(line))
        except ValueError:
            record["outcome"] = "no result"
            record["stderr"] = err.decode(errors="replace")[-300:]
        if "outcome" not in record:
            record["outcome"] = "no result"
    print(json.dumps(record))


def run(image: str, directory: Path, task: str, wall: float) -> None:
    script = Path(__file__).resolve()
    for pdf in sorted(directory.glob("*.pdf")):
        name = f"docket-measure-{int(time.time() * 1000)}"
        command = [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            *LIMITS,
            "--network",
            "none",
            "-v",
            f"{script}:/measure/measure_extract.py:ro",
            "-v",
            f"{directory.resolve()}:/in:ro",
            image,
            "python",
            "/measure/measure_extract.py",
            "inside",
            task,
            f"/in/{pdf.name}",
            "--wall",
            str(wall),
        ]
        start = time.monotonic()
        try:
            done = subprocess.run(command, capture_output=True, timeout=wall + 60)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
            record: dict[str, object] = {"outcome": "container timeout"}
        else:
            lines = done.stdout.decode().strip().splitlines()
            try:
                record = json.loads(lines[-1])
            except (ValueError, IndexError):
                record = {
                    "outcome": "container died",
                    "exit": done.returncode,
                    "stderr": done.stderr.decode(errors="replace")[-300:],
                }
        record["file"] = pdf.name
        record["bytes"] = pdf.stat().st_size
        record["container_s"] = round(time.monotonic() - start, 2)
        print(json.dumps(record), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    host = sub.add_parser("run")
    host.add_argument("image")
    host.add_argument("directory", type=Path)
    host.add_argument("--task", choices=["extract", "pages"], default="extract")
    host.add_argument("--wall", type=float, default=120)
    box = sub.add_parser("inside")
    box.add_argument("task", choices=["extract", "pages"])
    box.add_argument("path")
    box.add_argument("--wall", type=float, default=120)
    args = parser.parse_args()
    if args.mode == "run":
        run(args.image, args.directory, args.task, args.wall)
    else:
        inside(args.task, args.path, args.wall)


if __name__ == "__main__":
    main()
