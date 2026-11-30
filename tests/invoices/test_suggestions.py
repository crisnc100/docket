import json
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from docket.invoices.controls import check_invoice
from docket.invoices.evaluate import AS_OF
from docket.invoices.field_eval import SETS, set_erp
from docket.invoices.glyphs import lines, read_glyphs
from docket.invoices.lookup import ShippedErp
from docket.invoices.reader import Found, Level
from docket.invoices.suggest import (
    InvoiceFields,
    Quote,
    Suggestions,
    _confirm,
    check_with_suggestions,
    ground,
)
from docket.llm.errors import UnreadableAnswer
from docket.llm.gateway import Gateway, Mode
from docket.llm.replay import ReplayStore
from tests.invoices.test_controls import ERP, PRINTED, _reading

SEED = SETS["seed-23"]


def _quote(positioned, value: str) -> Quote:
    return Quote(
        line=next(i for i, line in enumerate(positioned, start=1) if value in line.text),
        text=value,
    )


def _gateway(tmp_path, monkeypatch, answer):
    gateway = Gateway(
        mode=Mode.REPLAY, model="fake", store=ReplayStore(tmp_path / "suggestions.jsonl")
    )
    call = (
        AsyncMock(side_effect=answer)
        if isinstance(answer, Exception)
        else AsyncMock(return_value=answer)
    )
    monkeypatch.setattr(gateway, "call", call)
    return gateway, call


async def test_one_call_fills_missing_fields_without_changing_the_hold(tmp_path, monkeypatch):
    path = SEED / "inv-025-unknown_labels.pdf"
    labels = json.loads((SEED / "labels.json").read_text())["invoices"]
    fields = next(label["fields"] for label in labels if label["file"] == path.name)
    positioned = lines(read_glyphs(path).glyphs)
    number = _quote(positioned, fields["invoice_number"]["printed"])
    response = InvoiceFields(
        invoice_number=number,
        total=Quote(line=number.line, text="99999999.99"),
        subtotal=_quote(positioned, fields["subtotal"]["printed"]),
    )
    gateway, call = _gateway(tmp_path, monkeypatch, response)
    erp = set_erp("seed-23")
    before = check_invoice(path, erp, AS_OF)
    reading, decision, suggestions = await check_with_suggestions(
        path, erp, AS_OF, lambda: nullcontext(gateway)
    )
    call.assert_awaited_once()
    assert call.await_args.kwargs["inputs"] == {"missing": ["invoice_number", "total"]}
    assert (reading, decision) == before
    assert not decision.post and decision.reason == "fields_missing" and decision.bill is None
    assert set(suggestions.fields) == {"invoice_number"}
    found = suggestions.fields["invoice_number"]
    assert found.value == number.text and found.page == 1 and found.box is not None
    assert found.level == Level.SUGGESTED


@pytest.mark.parametrize("name", ["seed-21", "seed-23"])
async def test_corpus_injection_invoices_leave_rules_output_alone(name):
    folder = SETS[name]
    erp = set_erp(name)
    labels = json.loads((folder / "labels.json").read_text())["invoices"]
    injections = [label for label in labels if label["case"] == "hidden_instructions"]
    assert injections

    def unexpected_gateway():
        pytest.fail("complete invoice must not call the model")

    for invoice in injections:
        path = folder / invoice["file"]
        reading, decision, suggestions = await check_with_suggestions(
            path, erp, AS_OF, unexpected_gateway
        )
        assert (reading, decision) == check_invoice(path, erp, AS_OF)
        assert decision.post and suggestions == Suggestions()


async def test_unreadable_answer_leaves_the_original_hold(tmp_path, monkeypatch):
    path = SEED / "inv-025-unknown_labels.pdf"
    erp = set_erp("seed-23")
    gateway, call = _gateway(tmp_path, monkeypatch, UnreadableAnswer("cut"))
    reading, decision, suggestions = await check_with_suggestions(
        path, erp, AS_OF, lambda: nullcontext(gateway)
    )
    assert (reading, decision) == check_invoice(path, erp, AS_OF)
    assert suggestions == Suggestions(error="cut")
    call.assert_awaited_once()


def test_grounding_rejects_substrings_and_mismatched_line_locations():
    positioned = lines(read_glyphs(SEED / "inv-025-unknown_labels.pdf").glyphs)
    number_line = next(
        i for i, line in enumerate(positioned, start=1) if "Document ref" in line.text
    )
    number = positioned[number_line - 1].text.split()[-1]
    response = InvoiceFields(
        invoice_number=Quote(line=number_line, text=number[:-1]),
        invoice_date=Quote(line=len(positioned) + 1, text="2026-11-01"),
    )
    assert ground(response, ("invoice_number", "invoice_date"), positioned, None) == Suggestions()


def test_existing_arithmetic_and_po_checks_can_confirm_only_independent_values():
    for name in ("subtotal", "total", "currency"):
        reading = _reading(**{name: Found.missing()})
        candidate_value = "USD" if name == "currency" else "1000.00"
        suggestion = Found(candidate_value, Level.SUGGESTED, "invoice-fields-v1")
        for unclaimed in ([], [Found("550", Level.SUGGESTED, "unclaimed")]):
            trial = replace(reading, unclaimed=unclaimed)
            suggestions = Suggestions({name: suggestion})
            _confirm(suggestions, trial, PRINTED, ShippedErp(ERP), AS_OF, None)
            expected = Level.SUGGESTED if name == "total" and unclaimed else Level.CHECKED
            assert suggestions.fields[name].level == expected
            assert trial.fields[name].level == Level.NOT_FOUND
            assert trial.unclaimed == unclaimed


def test_missing_subtotal_and_total_cannot_confirm_each_other():
    reading = _reading(subtotal=Found.missing(), total=Found.missing())
    suggestions = Suggestions(
        {
            name: Found("1000.00", Level.SUGGESTED, "invoice-fields-v1")
            for name in ("subtotal", "total")
        }
    )
    _confirm(suggestions, reading, PRINTED, ShippedErp(ERP), AS_OF, None)
    assert suggestions.fields["subtotal"].level == Level.CHECKED
    assert suggestions.fields["total"].level == Level.SUGGESTED
