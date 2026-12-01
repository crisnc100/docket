"""U4c: in beta, ANTHROPIC_LOG stops the API, the worker and the sweep before any work. The
SDK's debug logging prints request bodies, which hold a visitor's text, into logs that the
marker test does not read."""

import os

import pytest
from typer.testing import CliRunner

from docket import sweep
from docket.api import create_app
from docket.beta import UnsafeConfig, startup_problems
from docket.cli import app
from docket.worker import run_worker
from tests.test_beta_gate import FakeRuntime, FakeTemporal, beta_environment, beta_settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("DOCKET_", "ANTHROPIC_LOG")):
            monkeypatch.delenv(name)


@pytest.mark.parametrize("value", ["debug", "info", ""])
async def test_anthropic_log_stops_the_api_the_worker_and_the_sweep(value, monkeypatch):
    settings = beta_settings()
    assert startup_problems(settings, {}) == []
    assert startup_problems(settings, {"ANTHROPIC_LOG": value}) == [
        "ANTHROPIC_LOG must be unset in beta."
    ]
    monkeypatch.setenv("ANTHROPIC_LOG", value)
    api = create_app(FakeRuntime(settings), FakeTemporal())
    with pytest.raises(UnsafeConfig):
        async with api.router.lifespan_context(api):
            pass
    with pytest.raises(UnsafeConfig):
        await run_worker(FakeRuntime(settings))

    def swept(*args, **kwargs):
        raise AssertionError("A refused sweep must stop before any work")

    monkeypatch.setattr(sweep, "sweep_once", swept)
    beta_environment(monkeypatch)
    result = CliRunner().invoke(app, ["beta-sweep"])
    assert result.exit_code == 1
    assert "ANTHROPIC_LOG must be unset in beta." in result.output


def test_local_mode_ignores_anthropic_log():
    assert startup_problems(beta_settings(docket_env="local"), {"ANTHROPIC_LOG": "debug"}) == []
