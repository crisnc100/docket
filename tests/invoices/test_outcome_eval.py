import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from docket.cli import app
from docket.invoices import evaluate
from docket.invoices.controls import POLICY, load_policy
from docket.invoices.corpus import BUYER
from docket.invoices.erp_data import load_erp
from docket.invoices.field_eval import SETS, set_erp

SEED = Path("corpus/invoices/seed-23")
REPORTED = ("seed-23", "wild", "blind", "blind-2")


@pytest.mark.parametrize("name", REPORTED)
def test_each_outcome_report_was_built_with_the_tolerances_in_config(name):
    # A tolerance changed without rebuilding the reports fails here, and the replay fails on
    # any decision it changes.
    report = json.loads(evaluate.report_path(name, "json").read_text())
    assert report["policy"] == json.loads(POLICY.read_text())


def test_the_policy_loads_and_forbids_unknown_keys(tmp_path):
    assert load_policy().approval_limit == 10000
    extra = json.loads(POLICY.read_text()) | {"price_tolerence": "0.05"}
    (tmp_path / "policy.json").write_text(json.dumps(extra))
    with pytest.raises(ValueError, match="price_tolerence"):
        load_policy(tmp_path / "policy.json")


def test_the_demo_buyer_record_is_the_buyer_the_generator_prints():
    buyer = load_erp().buyer
    assert buyer is not None
    assert [buyer.name, *buyer.addresses] == [BUYER[0], ", ".join(BUYER[1:])]


@pytest.mark.parametrize("name", [name for name in SETS if (SETS[name] / "buyer.json").exists()])
def test_a_set_with_its_own_buyer_is_judged_with_it(name):
    buyer = set_erp(name).buyer
    assert buyer is not None and buyer != load_erp().buyer


def test_check_command_decides_with_no_services_and_no_model_key(monkeypatch):
    for variable in ("DATABASE_URL", "TEMPORAL_ADDRESS", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    labels = json.loads((SEED / "labels.json").read_text())
    clean = next(i for i in labels["invoices"] if i["case"] == "clean" and i["layout"] != "F")
    result = CliRunner().invoke(
        app, ["invoice", "check", str(SEED / clean["file"]), "--as-of", labels["as_of"]]
    )
    assert result.exit_code == 0, result.output
    output = json.loads(result.output)
    assert (output["decision"], output["reason"]) == ("post", None)
    assert output["bill"]["total"] == clean["fields"]["total"]["value"]
    assert [control["status"] for control in output["controls"]] == ["pass"] * 14
