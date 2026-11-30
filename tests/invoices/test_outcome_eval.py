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


def _posted(invoice, **line_changes):
    gold = invoice["lines"][0]
    line = {
        column: gold[column]["value"]
        for column in ("description", "quantity", "unit_price", "amount")
    }
    bill = {
        "vendor_id": invoice["vendor_id"],
        "po": invoice["po"],
        "invoice_number": invoice["fields"]["invoice_number"]["value"],
        "currency": invoice["fields"]["currency"]["value"],
        "total": invoice["fields"]["total"]["value"],
        "lines": [{"po_line": gold["po_line"], **line, **line_changes}],
    }
    return bill


def test_a_different_description_is_listed_apart_and_a_different_number_is_a_wrong_posting():
    labels = json.loads((SEED / "labels.json").read_text())
    invoice = next(
        i for i in labels["invoices"] if i["expected"] == "posted" and len(i["lines"]) == 1
    )
    cut = _posted(invoice, description="Cut at the page break")
    assert evaluate._bill_differences(invoice, cut) == []
    assert evaluate._description_differences(invoice, cut) == [1]
    for column in ("po_line", "quantity", "unit_price", "amount"):
        changed = _posted(invoice, **{column: "999"})
        assert evaluate._bill_differences(invoice, changed), column


def test_a_posted_bill_in_another_currency_is_a_wrong_posting():
    labels = json.loads((SEED / "labels.json").read_text())
    invoice = next(
        i for i in labels["invoices"] if i["expected"] == "posted" and len(i["lines"]) == 1
    )
    bill = _posted(invoice) | {"currency": invoice["fields"]["currency"]["value"]}
    assert evaluate._bill_differences(invoice, bill) == []
    other = "EUR" if bill["currency"] == "USD" else "USD"
    assert evaluate._bill_differences(invoice, bill | {"currency": other}) == ["currency"]
