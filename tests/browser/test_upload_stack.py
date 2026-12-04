"""Uploads on the compose stack, with the beta API and worker in their own containers (plan PR
2: U1 and U12).

U1 runs the worker as compose.prod.yaml does: 768 MiB, one CPU, restart unless stopped,
and the hardening flags. Five crafted uploads at once, with a sample beside them, must each
end parse_limit or too_many_pages (or failed, if they stayed busy); the sample finishes; the
worker never restarts; and a normal upload afterwards is read.

U12 is S7's marker test through the upload route: a marker in an uploaded PDF and its
dismiss reason is in every store, then in none once Delete now has answered and one sweep
interval has passed, and in no container's logs. A kept sandbox's marker stays throughout.

They sit with the browser tests because their CI job is the one that builds the images."""

import asyncio
import json
import os
import secrets
import time
import uuid
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from docket.db import Document, Event
from docket.sample_preview import PREVIEW_HEADER
from docket.sandbox import raw_key
from docket.sweep import DELETED, record_complete
from docket.uploads import set_uploads
from tests import hostile_pdfs
from tests.browser.test_sandbox_marker import (
    container_logs,
    docker,
    folder,
    found,
    left_on_disk,
    uncompressed_pdf,
)
from tests.browser.test_upload_browser import beta_environment, start_beta
from tests.sandboxes import make_sandbox, sandbox_cookie
from tests.test_sandbox_gate import pg_dump
from tests.workflow.test_sandbox_deletion import leftovers
from tests.workflow.test_sweep import objects

PUBLIC = Path(__file__).resolve().parent.parent / "public_pdfs"
BASE = "http://localhost:8000"
CRAFTED = {
    "text-ops-990k-x20-pages": lambda: hostile_pdfs.text_operators_pages(990_000),
    "text-ops-990k": lambda: hostile_pdfs.text_operators(990_000),
    "form-fanout": hostile_pdfs.form_fanout,
    "flate-bomb-2gib": hostile_pdfs.flate_bomb,
    "real-pages-5000": lambda: hostile_pdfs.many_pages(5000),
}
# compose.prod.yaml's worker, flag for flag.
HARDENED = [
    "--memory",
    "768m",
    "--cpus",
    "1",
    "--restart",
    "unless-stopped",
    "--pids-limit",
    "128",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges:true",
    "--read-only",
    "--tmpfs",
    "/tmp",
]


def visitor(token: str, address: str) -> dict:
    return {"Origin": BASE, "Cookie": sandbox_cookie(token), "X-Forwarded-For": address}


async def upload(http: httpx.AsyncClient, content: bytes, token: str, address: str) -> str:
    """Send one upload, asking again while every body slot is busy."""
    for _ in range(40):
        response = await http.post(
            "/sandbox/documents", content=content, headers=visitor(token, address), timeout=60
        )
        if response.status_code != 503:
            assert response.status_code == 200, response.text
            return response.json()["document_id"]
        await asyncio.sleep(0.25)
    raise AssertionError("Every body slot stayed busy")


async def settled(engine, document_id: str, seconds: float = 240) -> Document:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with Session(engine) as session:
            document = session.get(Document, uuid.UUID(document_id))
            if document.status not in {"received", "processing"}:
                return document
        await asyncio.sleep(0.5)
    raise AssertionError(f"Document {document_id} is still being read")


def network() -> str:
    postgres = docker("compose", "ps", "-q", "postgres")
    return next(iter(json.loads(docker("inspect", postgres))[0]["NetworkSettings"]["Networks"]))


def cgroup_mib(container: str, name: str) -> int:
    return int(docker("exec", container, "cat", f"/sys/fs/cgroup/{name}")) // 2**20


async def test_crafted_uploads_at_once_never_restart_the_worker(runtime):
    queue = "upload-stack-" + uuid.uuid4().hex
    environment = beta_environment(runtime, queue)
    engine = runtime.engine
    record_complete(engine)
    set_uploads(engine, True)
    names: list[str] = []
    worker = "docket-upload-worker-" + uuid.uuid4().hex
    try:
        # A plain docker run gets none of compose's settings, so it takes the worker's from
        # compose first and the beta's on top.
        configured = json.loads(docker("compose", "config", "--format", "json"))
        settings = configured["services"]["worker"]["environment"] | environment
        args = ["run", "-d", "--name", worker, "--network", network(), *HARDENED]
        for key in settings:
            args += ["-e", key]
        docker(*args, "docket-v01-worker", env=os.environ | settings)
        names.append(worker)
        for _ in range(150):
            if "Docket worker ready" in container_logs(worker):
                break
            await asyncio.sleep(0.2)
        else:
            raise AssertionError("Worker did not start: " + container_logs(worker))
        # The API alone, from compose; the worker above is the one under test.
        api_names: list[str] = []
        api, port = await start_api(environment, api_names)
        names += api_names
        idle = cgroup_mib(worker, "memory.current")

        _, token = make_sandbox(engine)
        async with httpx.AsyncClient(base_url="http://127.0.0.1:" + port) as http:
            crafted = await asyncio.gather(
                *(
                    upload(http, build(), token, f"192.0.2.{index + 1}")
                    for index, build in enumerate(CRAFTED.values())
                )
            )
            preview = await http.get(
                "/beta/samples/preview",
                params={"case_type": "no_record"},
                headers=visitor(token, "192.0.2.9"),
            )
            assert preview.status_code == 200, preview.text
            sample = await http.post(
                "/beta/samples",
                json={"token": preview.headers[PREVIEW_HEADER]},
                headers=visitor(token, "192.0.2.9"),
            )
            assert sample.status_code == 200, sample.text
            outcomes = [await settled(engine, document_id) for document_id in crafted]
            sampled = await settled(engine, sample.json()["document_id"])
            normal = await upload(
                http, (PUBLIC / "irs-fw9-fillable-form.pdf").read_bytes(), token, "192.0.2.10"
            )
            read = await settled(engine, normal)
        allowed = {
            ("rejected", "parse_limit"),
            ("rejected", "too_many_pages"),
            ("failed", "retries_exhausted"),
        }
        for name, document in zip(CRAFTED, outcomes, strict=True):
            assert (document.status, document.status_reason) in allowed, (name, document.status)
        reasons = {name: doc.status_reason for name, doc in zip(CRAFTED, outcomes, strict=True)}
        assert reasons["real-pages-5000"] == "too_many_pages"
        assert sampled.status == "needs_review", sampled.status_reason
        assert read.status == "needs_review"
        with Session(engine) as session:
            extract = session.scalar(
                select(Event.detail).where(Event.document_id == read.id, Event.step == "extract")
            )
        assert extract["pages"] == 6 and extract["characters"] > 30_000
        state = json.loads(docker("inspect", worker))[0]
        assert state["RestartCount"] == 0
        assert state["State"]["OOMKilled"] is False and state["State"]["Running"] is True
        peak = cgroup_mib(worker, "memory.peak")
        assert peak < 768
        print(f"Worker memory: {idle} MiB idle, {peak} MiB at the peak; reasons {reasons}")
    finally:
        for name in names:
            docker("rm", "-f", name)


async def start_api(environment: dict[str, str], names: list[str]) -> tuple[str, str]:
    name = "docket-upload-api-" + uuid.uuid4().hex
    args = ["compose", "run", "-d", "--no-deps", "--name", name, "-p", "127.0.0.1::8000"]
    for key in environment:
        args += ["-e", key]
    docker(*args, "api", env=os.environ | environment)
    names.append(name)
    port = json.loads(docker("inspect", name))[0]["NetworkSettings"]["Ports"]["8000/tcp"][0][
        "HostPort"
    ]
    async with httpx.AsyncClient(base_url="http://127.0.0.1:" + port) as client:
        for _ in range(150):
            try:
                if (await client.get("/healthz")).status_code == 200:
                    return name, port
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.2)
    raise AssertionError("Beta API did not become healthy: " + docker("logs", name))


async def test_an_uploaded_marker_leaves_every_store_and_no_log(runtime):
    queue = "upload-marker-" + uuid.uuid4().hex
    environment = beta_environment(runtime, queue)
    engine = runtime.engine
    record_complete(engine)
    set_uploads(engine, True)
    markers = {name: f"DKTUPMARK{name}{secrets.token_hex(12)}" for name in ("now", "kept")}
    names: list[str] = []
    try:
        api, port = await start_beta(environment, names)
        sandboxes, documents = {}, {}
        async with httpx.AsyncClient(base_url="http://127.0.0.1:" + port) as http:
            for index, (name, marker) in enumerate(markers.items()):
                sandboxes[name] = make_sandbox(engine)
                # Written uncompressed, so the marker's bytes are the stored object's bytes.
                content = uncompressed_pdf(["A note about nothing on file.", marker])
                documents[name] = await upload(
                    http, content, sandboxes[name][1], f"198.51.100.{index + 1}"
                )
            for name, document_id in documents.items():
                held = await settled(engine, document_id, 60)
                assert held.status == "needs_review", held.status_reason
                headers = visitor(sandboxes[name][1], "198.51.100.9")
                dismissed = await http.post(
                    f"/review/{document_id}/dismiss",
                    json={"reason": f"Dismissed: {markers[name]}"},
                    headers=headers,
                )
                assert dismissed.status_code == 200, dismissed.text
                for _ in range(100):
                    with Session(engine) as session:
                        if session.get(Document, uuid.UUID(document_id)).status == "dismissed":
                            break
                    await asyncio.sleep(0.2)

            everywhere = set(markers)
            assert found(markers, pg_dump(engine)) == everywhere
            for name, (sandbox_id, _) in sandboxes.items():
                with Session(engine) as session:
                    digest = session.get(Document, uuid.UUID(documents[name])).content_hash
                assert markers[name].encode() in runtime.read(raw_key(sandbox_id, digest))
            assert found(markers, folder("seaweedfs")) == everywhere
            assert found(markers, folder("temporal")) == everywhere

            deleted = await http.delete(
                "/sandbox", headers=visitor(sandboxes["now"][1], "198.51.100.9"), timeout=60
            )
            answered = time.monotonic()
            assert deleted.status_code == 200
            assert deleted.json() == {"deleted": True, "detail": DELETED}
        now_id, _ = sandboxes["now"]
        assert leftovers(engine, now_id) == 0
        assert objects(runtime, f"sbx/{now_id}/") == []
        assert found(markers, pg_dump(engine)) == {"kept"}
        assert await left_on_disk(markers, "now", answered) == {"kept"}
        logs = docker("compose", "logs", "--no-color") + "".join(
            container_logs(name) for name in names
        )
        assert found(markers, logs) == set()
    finally:
        for name in names:
            docker("rm", "-f", name)
