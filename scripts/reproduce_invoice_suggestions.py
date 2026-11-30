import argparse
import asyncio
import hashlib
import json
from collections import Counter
from contextlib import nullcontext
from datetime import date
from decimal import Decimal, InvalidOperation

from anthropic import APIStatusError

from docket.invoices.controls import check_invoice, load_policy
from docket.invoices.evaluate import AS_OF, _group, _score
from docket.invoices.field_eval import REPORTS, SETS, _clean, set_erp
from docket.invoices.suggest import (
    MAX_INVOICE_OUTPUT_TOKENS,
    RECORDINGS,
    Suggestions,
    check_with_suggestions,
    invoice_gateway,
)
from docket.llm.archive import check_live_archive, pack_live
from docket.llm.budget import load_prices, money
from docket.llm.errors import GatewayError
from docket.llm.gateway import Gateway, Mode
from docket.llm.replay import ReplayStore
from docket.settings import Settings

MODEL = "claude-haiku-5-5"
ARCHIVE = RECORDINGS.with_name("invoice-fields-anthropic-exchange.jsonl.gz")
REPORT = REPORTS / "model-suggestions"
GROUPS = ("wild", "layout F", "seed-23 A–E", "seed-21", "blind", "blind-2")
MAX_RECORDING_COST = Decimal("0.05")
MAX_CALL_COST = Decimal("0.0006")


def field_matches(observed, expected):
    return _clean(observed) == _clean(expected)


def score_suggestions(invoice, suggestions: Suggestions):
    correct = {
        name: field_matches(found.value, invoice["fields"][name]["value"])
        for name, found in suggestions.fields.items()
    }
    if suggestions.lines:
        expected_rows = invoice["lines"]
        correct["line_items"] = len(suggestions.lines) == len(expected_rows) and all(
            all(field_matches(found.value, expected[name]["value"]) for name, found in row.items())
            for row, expected in zip(suggestions.lines, expected_rows, strict=True)
        )
    return correct


async def evaluate(gateway: Gateway) -> dict:
    policy = load_policy()
    rows = []
    for name in ("wild", "seed-23", "seed-21", "blind", "blind-2"):
        folder = SETS[name]
        erp = set_erp(name)
        labels = json.loads((folder / "labels.json").read_text())
        digests = json.loads((folder / "digests.json").read_text())
        as_of = date.fromisoformat(labels["as_of"]) if "as_of" in labels else AS_OF
        for invoice in labels["invoices"]:
            filename = invoice["file"]
            path = folder / filename
            pdf = path.read_bytes()
            if hashlib.sha256(pdf).hexdigest() != digests[filename]:
                raise ValueError(f"{path} does not match its pinned digest")
            baseline_reading, baseline = check_invoice(pdf, erp, as_of, policy=policy)
            reading, decision, suggested = await check_with_suggestions(
                pdf, erp, as_of, lambda: nullcontext(gateway), synthetic=True, policy=policy
            )
            if baseline.to_json() != decision.to_json() or baseline_reading != reading:
                raise ValueError(f"Suggestions changed rules output on {path}")
            group = name
            if name == "seed-23":
                group = "layout F" if _group(invoice, name) == "F" else "seed-23 A–E"
            correct = score_suggestions(invoice, suggested)
            rows.append(
                {
                    "file": filename,
                    "group": group,
                    "rules_outcome": _score(invoice, baseline_reading, baseline, group)["outcome"],
                    "suggestions_outcome": _score(invoice, reading, decision, group)["outcome"],
                    "rules_held": not baseline.post,
                    "missing": list(baseline.missing_fields),
                    "all_correct": bool(correct)
                    and set(correct) == set(baseline.missing_fields)
                    and all(correct.values()),
                    "correct": correct,
                    "suggestions": suggested.to_json(),
                }
            )
    entries = gateway.store.entries()
    if set(gateway.used_recordings) != {entry.key for entry in entries}:
        raise ValueError("Invoice recording contains answers the evaluation did not use")
    prices = load_prices().ceiling(gateway.model)
    costs = []
    for entry in entries:
        if (
            not entry.live
            or entry.provenance is None
            or entry.provenance["provider"] != gateway.provider
            or entry.provenance["model"] != gateway.model
            or entry.input_tokens is None
            or entry.output_tokens is None
            or entry.cost_usd is None
        ):
            raise ValueError(f"Missing invoice recording provenance or usage for {entry.key}")
        cost = Decimal(entry.cost_usd)
        if cost != prices.cost(entry.input_tokens, entry.output_tokens):
            raise ValueError(f"Invoice recording cost differs from the price snapshot: {entry.key}")
        if entry.output_tokens > MAX_INVOICE_OUTPUT_TOKENS:
            raise ValueError(f"Invoice recording exceeded the output cap: {entry.key}")
        costs.append(cost)
    return {
        "schema": "docket.invoice-suggestions.v1",
        "model": gateway.model,
        "provider": gateway.provider,
        "recorded_dates": sorted(
            {entry.provenance["recorded"] for entry in entries if entry.provenance}
        ),
        "recorded_answers": len(entries),
        "recording_cost_usd": str(sum(costs, Decimal(0))),
        "max_answer_cost_usd": str(max(costs, default=Decimal(0))),
        "groups": {
            group: tally([row for row in rows if row["group"] == group]) for group in GROUPS
        },
        "invoices": rows,
    }


def tally(rows):
    correct = Counter(
        name for row in rows for name, is_correct in row["correct"].items() if is_correct
    )
    errors = Counter(row["suggestions"]["error"] for row in rows if row["suggestions"]["error"])
    held = sum(row["rules_held"] for row in rows)
    return {
        "invoices": len(rows),
        "held": held,
        "eligible": sum(bool(row["missing"]) for row in rows),
        "rules_only": {
            "fields_found": 0,
            "all_correct": 0,
            "wrong_suggestions": 0,
            "wrong_postings": sum(row["rules_outcome"] == "wrong_posting" for row in rows),
        },
        "with_suggestions": {
            "fields_found": sum(correct.values()),
            "fields_by_name": dict(sorted(correct.items())),
            "all_correct": sum(row["all_correct"] for row in rows),
            "wrong_suggestions": sum(
                not is_correct for row in rows for is_correct in row["correct"].values()
            ),
            "wrong_postings": sum(row["suggestions_outcome"] == "wrong_posting" for row in rows),
            "unreadable_answers": dict(sorted(errors.items())),
        },
    }


def markdown(report: dict) -> str:
    lines = [
        "# Invoice model suggestions",
        "",
        "| Set | Held | Invoices with missing fields | Fields found (rules → model) | "
        "All missing fields correct (rules → model) | Wrong suggestions (rules → model) | "
        "Wrong postings (rules → model) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        data = report["groups"][group]
        rules = data["rules_only"]
        model = data["with_suggestions"]
        held = data["held"]
        share = (
            f"{model['all_correct']}/{held} ({model['all_correct'] / held:.1%})" if held else "—"
        )
        lines.append(
            f"| {group} | {held} | {data['eligible']} | "
            f"{rules['fields_found']} → {model['fields_found']} | "
            f"0/{held} → {share} | "
            f"{rules['wrong_suggestions']} → {model['wrong_suggestions']} | "
            f"{rules['wrong_postings']} → {model['wrong_postings']} |"
        )
    lines.extend(
        [
            "",
            "The share uses all rules-held invoices as its denominator. Its numerator requires a",
            "correct suggestion for every missing required field. It measures how much missing",
            "data a reviewer could confirm together. Other control failures still need review.",
            "A line-item suggestion counts as one required field and must match all printed rows",
            "and required cells in order. Wrong suggestions count grounded values differing from",
            "the labels. Unreadable answers and quotes dropped at grounding leave fields empty.",
            "",
            "Wild and layout F are dev sets. No invoice on either set triggered the model.",
            "",
            f"Anthropic {report['model']} returned {report['recorded_answers']} answers on "
            f"{', '.join(report['recorded_dates'])}.",
            f"Total cost was ${report['recording_cost_usd']} and the highest answer cost "
            f"was ${report['max_answer_cost_usd']}.",
            "",
            "`uv run python scripts/reproduce_invoice_suggestions.py` reproduces the tables "
            "and per-invoice JSON from saved answers.",
            "",
        ]
    )
    return "\n".join(lines)


def verify_floors(report: dict) -> None:
    for group, data in report["groups"].items():
        for mode in ("rules_only", "with_suggestions"):
            if data[mode]["wrong_postings"]:
                raise ValueError(f"{group}, {mode}: {data[mode]['wrong_postings']} wrong postings")
    if Decimal(report["recording_cost_usd"]) >= MAX_RECORDING_COST:
        raise ValueError(f"Recording cost reached ${report['recording_cost_usd']}")
    if Decimal(report["max_answer_cost_usd"]) >= MAX_CALL_COST:
        raise ValueError(f"Highest answer cost reached ${report['max_answer_cost_usd']}")


async def run(mode: str, budget: Decimal | None) -> None:
    store = ReplayStore(RECORDINGS)
    if mode == "record":
        assert budget is not None
        settings = Settings(docket_model=MODEL, docket_model_provider="anthropic")
        with invoice_gateway(settings, Mode.RECORD, store, budget) as gateway:
            try:
                report = await evaluate(gateway)
            finally:
                print(f"Record pass charged ${gateway.actual_cost_usd}", flush=True)
            pack_live(gateway.exchange.pending, RECORDINGS, ARCHIVE)
    else:
        gateway = Gateway(mode=Mode.REPLAY, model=MODEL, store=store, provider="anthropic")
        report = await evaluate(gateway)

    check_live_archive(ARCHIVE, RECORDINGS)
    outputs = {
        REPORT.with_suffix(".json"): json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        REPORT.with_suffix(".md"): markdown(report),
    }
    for path, contents in outputs.items():
        if mode == "record":
            path.write_text(contents)
        elif path.read_text() != contents:
            raise ValueError(f"Replayed invoice suggestions differ from {path}")
    verify_floors(report)
    print(f"Invoice suggestions {mode}: {report['recorded_answers']} recorded answers")


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay or record invoice suggestion evidence.")
    parser.add_argument("--mode", choices=("record", "replay"), default="replay")
    parser.add_argument("--budget", type=Decimal, help="Record run cap in USD, below 0.05.")
    args = parser.parse_args()
    try:
        if args.mode == "record" and not (
            args.budget is not None
            and args.budget.is_finite()
            and 0 < args.budget < MAX_RECORDING_COST
            and money(args.budget) < MAX_RECORDING_COST
        ):
            parser.error("Record mode needs --budget greater than 0 and below 0.05.")
        if args.mode == "replay" and args.budget is not None:
            parser.error("--budget is for record mode.")
        asyncio.run(run(args.mode, args.budget))
    except APIStatusError as exc:
        parser.exit(1, f"FAIL: invoice model request returned HTTP {exc.status_code}.\n")
    except (OSError, ValueError, GatewayError, InvalidOperation) as exc:
        parser.exit(1, f"FAIL: {exc}\n")


if __name__ == "__main__":
    main()
