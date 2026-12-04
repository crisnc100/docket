"""Your own units on the beta stack in a real browser (web/tests/units.spec.ts): an upload
finds no unit, then is read again against the units you add (R1); the units stay in the tab,
survive "Start fresh" and go with "Delete now" (R6); while an upload checks the saved units,
neither a save nor "Delete now" can run; and unit text that looks like markup
shows as text (R7).

An upload's model answers are never recorded, so the worker runs with a scripted Messages
API on its own loopback (tests/scripted_model_worker.py). As in test_upload_browser.py, the
browser shares the API container's network and opens http://localhost:8000."""

import asyncio
import json
import os
import shutil
import subprocess
import uuid

import httpx

from docket.sweep import record_complete
from docket.uploads import set_uploads
from tests.browser.test_upload_browser import beta_environment, docker
from tests.upload_pdfs import text_pdf

LEASE = [
    "RESIDENTIAL LEASE",
    "Premises: 12 Elm Street Apt 4",
    "Tenant: Jane Roe",
    "Rent: 1200 per month",
]
SCRIPTED_WORKER = ["python", "-m", "tests.scripted_model_worker"]


async def start(environment: dict[str, str], names: list[str]) -> str:
    """The worker, with its scripted model, and the API; returns the API's container name."""
    for service, command in (
        ("worker", ["python", "-m", "tests.scripted_model_worker"]),
        ("api", []),
    ):
        name = "docket-units-browser-" + uuid.uuid4().hex
        args = ["compose", "run", "-d", "--no-deps", "--name", name]
        if service == "api":
            args += ["-p", "127.0.0.1::8000"]
        for key in environment:
            args += ["-e", key]
        docker(*args, service, *command, env=os.environ | environment)
        names.append(name)
    api = names[-1]
    port = json.loads(docker("inspect", api))[0]["NetworkSettings"]["Ports"]["8000/tcp"][0][
        "HostPort"
    ]
    async with httpx.AsyncClient(base_url="http://127.0.0.1:" + port) as client:
        for _ in range(150):
            try:
                if (await client.get("/healthz")).status_code == 200:
                    return api
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.2)
    raise AssertionError("Beta API did not become healthy: " + docker("logs", api))


async def test_playwright_your_own_units(runtime, tmp_path):
    shutil.rmtree("web/test-results", ignore_errors=True)
    files = tmp_path / "uploads"
    files.mkdir()
    (files / "elm-street-lease.pdf").write_bytes(text_pdf([LEASE]))
    files.chmod(0o755)
    environment = beta_environment(runtime, "units-" + uuid.uuid4().hex) | {
        "DOCKET_MODEL_MODE": "live",
        "DOCKET_MODEL_PROVIDER": "anthropic",
        "DOCKET_MODEL": "claude-haiku-5-5",
        "ANTHROPIC_API_KEY": "scripted-test-key",  # pragma: allowlist secret
    }
    names: list[str] = []
    record_complete(runtime.engine)
    set_uploads(runtime.engine, True)
    try:
        api = await start(environment, names)
        browser = "docket-units-browser-test-" + uuid.uuid4().hex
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
                "DOCKET_ACCESS=units",
                "-e",
                "DOCKET_UPLOAD_FILES=/uploads",
                "docket-v01-browser",
                "npx",
                "playwright",
                "test",
            ],
            capture_output=True,
            text=True,
            timeout=270,
        )
        try:
            docker("cp", browser + ":/web/test-results", "web/")
        except AssertionError:
            pass
        assert result.returncode == 0, result.stdout + result.stderr + docker("logs", names[0])
        assert "6 passed" in result.stdout and "skipped" not in result.stdout, result.stdout
        print(result.stdout)
    finally:
        for name in names:
            docker("rm", "-f", name)
