"""Uploads on the beta stack in a real browser (web/tests/uploads.spec.ts): with the switch at
its default the page offers no upload (U7); an HTML or SVG file named .pdf is refused in the
browser and never rendered (U10); "Upload and read" stays disabled until the visitor ticks
that the document is fine to share, and the warning and box stay shown while sending is off;
a real upload is read, shows what was read under the name
the visitor chose, and the request carries no name; a busy answer turns sending off only
until the page checks again; a scan gets the no-text hint and a crafted file is refused at
the parser's limits.

As in test_beta_browser.py, the browser shares the API container's network and opens
http://localhost:8000, so Chromium keeps the Secure sandbox cookie."""

import asyncio
import json
import os
import secrets
import shutil
import subprocess
import uuid
from pathlib import Path

import httpx
from sqlalchemy import text
from sqlalchemy.engine import make_url

from docket.sweep import record_complete
from docket.uploads import set_uploads
from tests import hostile_pdfs

PUBLIC = Path(__file__).resolve().parent.parent / "public_pdfs"


def docker(*args, env=None):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def beta_environment(runtime, queue: str) -> dict[str, str]:
    with runtime.engine.connect() as connection:
        schema = connection.execute(text("select current_schema()")).scalar_one()
    url = make_url(runtime.settings.database_url).set(host="postgres", port=5432)
    return {
        "DATABASE_URL": url.update_query_dict(
            {"options": "-csearch_path=" + schema}
        ).render_as_string(hide_password=False),
        "DOCKET_TASK_QUEUE": queue,
        "S3_BUCKET": runtime.settings.s3_bucket,
        "SEAWEEDFS_MASTER_URL": "http://seaweedfs:9333",
        "DOCKET_MODEL_MODE": "replay",
        "DOCKET_ENV": "beta",
        "DOCKET_ADDRESS_KEY": secrets.token_hex(32),
        "DOCKET_TRUST_PROXY": "1",
        "DOCKET_BASE_URL": "http://localhost:8000",
        "DOCKET_DAILY_BUDGET_USD": "1.00",
        "DOCKET_REVIEW_TOKEN": "",
    }


async def start_beta(environment: dict[str, str], names: list[str]) -> tuple[str, str]:
    """The beta worker and API in their own containers; returns the API's name and port."""
    for service in ("worker", "api"):
        name = "docket-upload-browser-" + uuid.uuid4().hex
        args = ["compose", "run", "-d", "--no-deps", "--name", name]
        if service == "api":
            args += ["-p", "127.0.0.1::8000"]
        for key in environment:
            args += ["-e", key]
        docker(*args, service, env=os.environ | environment)
        names.append(name)
    api = names[-1]
    port = json.loads(docker("inspect", api))[0]["NetworkSettings"]["Ports"]["8000/tcp"][0][
        "HostPort"
    ]
    async with httpx.AsyncClient(base_url="http://127.0.0.1:" + port) as client:
        for _ in range(150):
            try:
                if (await client.get("/healthz")).status_code == 200:
                    return api, port
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.2)
    raise AssertionError("Beta API did not become healthy: " + docker("logs", api))


async def run_specs(api: str, files: Path, names: list[str], grep: list[str]) -> str:
    browser = "docket-upload-browser-test-" + uuid.uuid4().hex
    names.append(browser)
    result = await asyncio.to_thread(
        subprocess.run,
        [
            "docker",
            "run",
            "--name",
            browser,
            "--init",
            "--shm-size",
            "256m",
            "--network",
            "container:" + api,
            "-v",
            f"{files}:/uploads:ro",
            "-e",
            "DOCKET_BROWSER_URL=http://localhost:8000",
            "-e",
            "DOCKET_ACCESS=uploads",
            "-e",
            "DOCKET_UPLOAD_FILES=/uploads",
            "docket-v01-browser",
            "npx",
            "playwright",
            "test",
            *grep,
        ],
        capture_output=True,
        text=True,
        timeout=270,
    )
    try:
        docker("cp", browser + ":/web/test-results", "web/")
    except AssertionError:
        pass
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


async def test_playwright_uploads_switch_refusal_and_reading(runtime, tmp_path):
    shutil.rmtree("web/test-results", ignore_errors=True)
    files = tmp_path / "uploads"
    files.mkdir()
    for name in ("irs-fw9-fillable-form.pdf", "nara-jfk-104-10003-10041-scan.pdf"):
        shutil.copy(PUBLIC / name, files / name)
    (files / "flate-bomb-chained-2gib.pdf").write_bytes(hostile_pdfs.flate_bomb_chained())
    files.chmod(0o755)
    names: list[str] = []
    record_complete(runtime.engine)
    try:
        api, _ = await start_beta(beta_environment(runtime, "upload-" + uuid.uuid4().hex), names)
        # No row in beta_flags: uploads are off.
        off = await run_specs(api, files, names, ["--grep", "U7"])
        assert "1 passed" in off and "skipped" not in off, off
        set_uploads(runtime.engine, True)
        on = await run_specs(api, files, names, ["--grep-invert", "U7"])
        assert "6 passed" in on and "skipped" not in on, on
        print(off, on)
    finally:
        for name in names:
            docker("rm", "-f", name)
