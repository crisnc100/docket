import re
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine

from docket.beta_samples import live_answers_on
from docket.invoices.controls import (
    ISO_4217,
    OWN_MARKS,
    Decision,
    Policy,
    check_layer,
    decide,
)
from docket.invoices.erp_data import ErpData
from docket.invoices.glyphs import Line, lines, read_glyphs
from docket.invoices.lookup import ShippedErp
from docket.invoices.match import page_text
from docket.invoices.reader import (
    Found,
    Level,
    Reading,
    _check,
    _find_date,
    _found_json,
    _parse_id,
    _plain,
    _span_box,
    checked_by_arithmetic,
    parse_amount,
    parse_quantity,
)
from docket.llm.anthropic import AnthropicTransport
from docket.llm.budget import Budget, DailyBudget, RunBudget, load_prices
from docket.llm.errors import BudgetExceeded, MaybeBilled, NoAnswer, UnreadableAnswer
from docket.llm.gateway import Gateway, Mode
from docket.llm.replay import ReplayStore
from docket.prompts import invoice_fields_request
from docket.settings import Settings

MAX_INVOICE_OUTPUT_TOKENS = 512
RECORDINGS = Path("evals/recordings/invoice-fields-anthropic.jsonl")


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line: int
    text: str
    occurrence: int | None = None


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Quote
    quantity: Quote
    unit_price: Quote
    amount: Quote
    sku: Quote | None = None


class InvoiceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_number: Quote | None = None
    invoice_date: Quote | None = None
    currency: Quote | None = None
    subtotal: Quote | None = None
    total: Quote | None = None
    line_items: list[Item] = Field(default_factory=list)


@dataclass
class Suggestions:
    fields: dict[str, Found] = field(default_factory=dict)
    lines: list[dict[str, Found]] = field(default_factory=list)
    error: str | None = None

    def to_json(self) -> dict:
        return {
            "fields": {name: _found_json(found) for name, found in self.fields.items()},
            "lines": [
                {name: _found_json(found) for name, found in row.items()} for row in self.lines
            ],
            "error": self.error,
        }


def _ground(
    quote: Quote, positioned: list[Line], parse: Callable[[str], str | None]
) -> Found | None:
    if not 1 <= quote.line <= len(positioned) or not quote.text or quote.text.strip() != quote.text:
        return None
    line = positioned[quote.line - 1]
    # Bound the quote so a prefix of an ID, amount or date cannot ground a shorter value.
    boundary = r"[\w.,/'$€£+\-]"
    span = rf"(?<!{boundary}){re.escape(quote.text)}(?!{boundary})"
    matches = list(re.finditer(span, line.text))
    occurrence = (
        quote.occurrence if quote.occurrence is not None else (1 if len(matches) == 1 else 0)
    )
    if not 1 <= occurrence <= len(matches) or (value := parse(quote.text)) is None:
        return None
    return Found(
        value,
        Level.SUGGESTED,
        "invoice-fields-v1",
        quote.text,
        line.page,
        _span_box(line.words, *matches[occurrence - 1].span()),
    )


def _currency(text: str) -> str | None:
    if text in ISO_4217:
        return text
    return next((code for code, marks in OWN_MARKS.items() if text in marks), None)


def _amount(text: str) -> str | None:
    value = parse_amount(text)
    return format(value, ".2f") if value is not None else None


def _quantity(text: str) -> str | None:
    return _plain(parse_quantity(text))


def _items(items: list[Item], positioned: list[Line]) -> list[dict[str, Found]]:
    rows = {}
    for item in items:
        quotes = {
            "description": (item.description, str),
            "quantity": (item.quantity, _quantity),
            "unit_price": (item.unit_price, _amount),
            "amount": (item.amount, _amount),
        }
        if len({quote.line for quote, _ in quotes.values()}) != 1:
            continue
        row = {
            name: found
            for name, (quote, parse) in quotes.items()
            if (found := _ground(quote, positioned, parse)) is not None
        }
        if len(row) != len(quotes) or len({found.box for found in row.values()}) != len(row):
            continue
        if item.sku and item.sku.line == item.description.line:
            sku = _ground(item.sku, positioned, str)
            if sku and sku.box not in {found.box for found in row.values()}:
                row["sku"] = sku
        rows.setdefault(item.description.line, row)
    return [rows[line] for line in sorted(rows)]


def ground(
    answer: InvoiceFields,
    missing: tuple[str, ...],
    positioned: list[Line],
    locale: str | None,
) -> Suggestions:
    def invoice_date(text: str) -> str | None:
        value, ambiguous, span = _find_date(text, locale)
        return value.isoformat() if value and not ambiguous and span == (0, len(text)) else None

    def invoice_number(text: str) -> str | None:
        return text if text == _parse_id(text) else None

    candidates = {
        "invoice_number": (answer.invoice_number, invoice_number),
        "invoice_date": (answer.invoice_date, invoice_date),
        "currency": (answer.currency, _currency),
        "subtotal": (answer.subtotal, _amount),
        "total": (answer.total, _amount),
    }
    return Suggestions(
        fields={
            name: found
            for name, (quote, parse) in candidates.items()
            if name in missing and quote and (found := _ground(quote, positioned, parse))
        },
        lines=_items(answer.line_items, positioned) if "line_items" in missing else [],
    )


def _confirm(
    suggestions: Suggestions,
    reading: Reading,
    text: list[str],
    lookup: ShippedErp,
    as_of: date,
    policy: Policy | None,
) -> None:
    # Check each candidate against rules evidence alone. The scratch reading never supplies
    # the decision or rewrites the totals guard's claims.
    for name in ("subtotal", "total", "currency"):
        found = suggestions.fields.get(name)
        if not found:
            continue
        candidate = replace(found, level=Level.READ)
        trial = replace(reading, fields=reading.fields | {name: candidate})
        if name == "currency":
            if decide(trial, text, lookup, as_of, policy).results[7].status == "pass":
                suggestions.fields[name] = replace(
                    found, level=Level.CHECKED, rule=f"{found.rule}; checked: currency matches PO"
                )
        else:
            if name == "total" and reading.fields["subtotal"].level not in (
                Level.READ,
                Level.CHECKED,
            ):
                continue
            trial = replace(
                trial,
                fields={key: replace(value) for key, value in trial.fields.items()},
                lines=[{key: replace(value) for key, value in row.items()} for row in trial.lines],
            )
            _check(trial, None, None)
            checked = trial.fields[name]
            if checked_by_arithmetic(checked):
                suggestions.fields[name] = checked


async def check_with_suggestions(
    source: str | Path | bytes,
    erp: ErpData,
    as_of: date,
    gateway_for: Callable[[], AbstractContextManager[Gateway]],
    *,
    synthetic: bool = False,
    policy: Policy | None = None,
) -> tuple[Reading, Decision, Suggestions]:
    layer = read_glyphs(source)
    lookup = ShippedErp(erp)
    reading, decision = check_layer(layer, erp, as_of, lookup, policy)
    if not decision.missing_fields:
        return reading, decision, Suggestions()

    positioned = lines(layer.glyphs)
    text = "\n".join(f"{index}: {line.text}" for index, line in enumerate(positioned, start=1))
    request = invoice_fields_request(text, decision.missing_fields, InvoiceFields)
    with gateway_for() as gateway:
        try:
            answer = await gateway.call(
                **request, source="synthetic_corpus" if synthetic else "invoice"
            )
        except UnreadableAnswer as exc:
            return reading, decision, Suggestions(error=exc.reason)
        except (BudgetExceeded, NoAnswer, MaybeBilled) as exc:
            if gateway.mode != Mode.LIVE:
                raise
            return reading, decision, Suggestions(error=type(exc).__name__)
    locale = erp.vendor(reading.vendor_id).locale if reading.vendor_id else None
    suggestions = ground(answer, decision.missing_fields, positioned, locale)
    _confirm(suggestions, reading, page_text(layer, reading), lookup, as_of, policy)
    return reading, decision, suggestions


@contextmanager
def invoice_gateway(
    settings: Settings, mode: Literal[Mode.LIVE, Mode.RECORD], store: ReplayStore, budget: Decimal
) -> Iterator[Gateway]:
    if settings.docket_model_provider != "anthropic":
        raise ValueError("Invoice suggestions require the Anthropic provider")
    prices = load_prices().ceiling(settings.docket_model)
    transport = AnthropicTransport(settings, MAX_INVOICE_OUTPUT_TOKENS)
    engine = create_engine(settings.database_url)
    try:
        yield Gateway(
            mode=mode,
            model=settings.docket_model,
            provider=settings.docket_model_provider,
            store=store,
            prices=prices,
            max_output_tokens=MAX_INVOICE_OUTPUT_TOKENS,
            transport=transport,
            budget=Budget(
                RunBudget(budget),
                DailyBudget(
                    engine, min(Decimal(1), Decimal(str(settings.docket_daily_budget_usd)))
                ),
            ),
            live_allowed=(lambda: live_answers_on(engine))
            if settings.docket_env == "beta"
            else None,
        )
    finally:
        engine.dispose()
