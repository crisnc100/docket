"""The outcome eval: does Docket post what should post, hold the rest for the right first reason,
and never post wrongly?

Each invoice is decided against the set's shipped ERP state alone; nothing carries over from
one invoice to the next. A wrong posting is either a held invoice that posted, or a posted one
whose vendor, PO, invoice number, currency, total or any line (its PO line, quantity, unit
price or amount) differs from the label. It is the measure that must stay at 0. A posted line whose
description differs from the label is counted apart and listed: descriptions only ever reach
`read`, and the reader drops the tail of one cut by a page break (measure.md).
"""

import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from docket.evaluation import wilson
from docket.invoices.controls import REASONS, Decision, check_invoice, load_policy, policy_json
from docket.invoices.field_eval import HAND_LABELLED, REPORTS, SETS, _clean, set_erp
from docket.invoices.lookup import ShippedErp
from docket.invoices.reader import Level, Reading

SCHEMA = "docket.invoice-outcome-eval.v1"
# The blind kit and the generated seeds judge invoice dates as of this day.
AS_OF = date(2026, 11, 30)
# Floors written in the plan before any run ("Measures and floors"), on seed 23, layouts A to E.
FLOORS = {"posted_without_a_person": 0.90, "held_for_the_right_reason": 0.95}
# Reasons that must always hold, whatever reason comes first.
ALWAYS_HELD = {"duplicate", "possible_duplicate", "bank_details_changed", "currency_mismatch"}
ALWAYS_HELD_CASES = ALWAYS_HELD | {"no_text_layer"}
GROUP_NAMES = {
    "A-E": "Seed 23, layouts A to E",
    "F": "Seed 23, layout F (dev set)",
    "wild": "Wild set (dev set)",
    "blind": "Blind-1 (dev set)",
    "blind-2": "Blind-2, the 8 templates run now (dev set)",
}


def report_path(name: str, suffix: str) -> Path:
    return REPORTS / f"outcomes-{name}.{suffix}"


def evaluate(name: str) -> dict[str, Any]:
    folder = SETS[name]
    erp = set_erp(name)
    lookup = ShippedErp(erp)
    policy = load_policy()
    labels = json.loads((folder / "labels.json").read_text())
    digests = json.loads((folder / "digests.json").read_text())
    as_of = date.fromisoformat(labels["as_of"]) if "as_of" in labels else AS_OF
    invoices = []
    for invoice in labels["invoices"]:
        path = folder / invoice["file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != digests[invoice["file"]]:
            raise SystemExit(f"{path} does not match its pinned digest")
        reading, decision = check_invoice(path, erp, as_of, lookup, policy)
        invoices.append(_score(invoice, reading, decision, _group(invoice, name)))
    groups = {
        group: _tally([i for i in invoices if i["group"] == group]) for group in _order(invoices)
    }
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "set": name,
        "as_of": as_of.isoformat(),
        "policy": policy_json(),
        "groups": groups,
        "headline": {group: headline(group, data) for group, data in groups.items()},
        "invoices": invoices,
    }
    if name == "seed-23":
        report["floors"] = _floors(groups, invoices)
    return report


def _group(invoice: dict[str, Any], name: str) -> str:
    if name in HAND_LABELLED:
        return name
    return "F" if invoice["layout"] == "F" else "A-E"


def _order(invoices: list[dict[str, Any]]) -> list[str]:
    return sorted({invoice["group"] for invoice in invoices})


def _score(
    invoice: dict[str, Any], reading: Reading, decision: Decision, group: str
) -> dict[str, Any]:
    wrong: list[str] = []
    descriptions: list[int] = []
    if invoice["expected"] == "posted":
        if decision.post:
            wrong = _bill_differences(invoice, decision.bill or {})
            descriptions = _description_differences(invoice, decision.bill or {})
            outcome = "wrong_posting" if wrong else "posted_right"
        else:
            outcome = "held_should_post"
    elif decision.post:
        outcome = "wrong_posting"
        wrong = [f"should be held as {invoice['reason']}"]
    else:
        outcome = "held_right" if decision.reason == invoice["reason"] else "held_wrong_reason"
    return {
        "file": invoice["file"],
        "group": group,
        "expected": invoice["expected"],
        "expected_reason": invoice["reason"],
        "decision": "post" if decision.post else "hold",
        "reason": decision.reason,
        "failures": [r.code for r in decision.results if r.status == "fail"],
        "outcome": outcome,
        "wrong": wrong,
        "description_differs": descriptions,
        "total_checked": reading.fields["total"].level == Level.CHECKED,
    }


def _bill_differences(invoice: dict[str, Any], bill: dict[str, Any]) -> list[str]:
    fields = invoice["fields"]
    differences = []
    if bill.get("vendor_id") != invoice["vendor_id"]:
        differences.append("vendor")
    if bill.get("po") != invoice["po"]:
        differences.append("po")
    if _clean(bill.get("invoice_number")) != _clean(fields["invoice_number"]["value"]):
        differences.append("invoice_number")
    if bill.get("currency") != fields["currency"]["value"]:
        differences.append("currency")
    if bill.get("total") != fields["total"]["value"]:
        differences.append("total")
    lines = bill.get("lines", [])
    if len(lines) != len(invoice["lines"]):
        differences.append(f"lines: {len(lines)} posted, {len(invoice['lines'])} on the invoice")
        return differences
    for index, (posted, gold) in enumerate(zip(lines, invoice["lines"], strict=True), start=1):
        if posted["po_line"] != gold["po_line"]:
            differences.append(f"line {index} po_line")
        for column in ("quantity", "unit_price", "amount"):
            if _clean(posted[column]) != _clean(gold[column]["value"]):
                differences.append(f"line {index} {column}")
    return differences


def _description_differences(invoice: dict[str, Any], bill: dict[str, Any]) -> list[int]:
    """The posted lines whose description is not the labelled one."""
    lines = bill.get("lines", [])
    if len(lines) != len(invoice["lines"]):
        return []
    return [
        index
        for index, (posted, gold) in enumerate(zip(lines, invoice["lines"], strict=True), start=1)
        if _clean(posted["description"]) != _clean(gold["description"]["value"])
    ]


def _tally(invoices: list[dict[str, Any]]) -> dict[str, Any]:
    should_post = [i for i in invoices if i["expected"] == "posted"]
    should_hold = [i for i in invoices if i["expected"] == "held"]
    outcomes = Counter(i["outcome"] for i in invoices)
    always = [i for i in should_hold if i["expected_reason"] in ALWAYS_HELD_CASES]
    return {
        "invoices": len(invoices),
        "should_post": len(should_post),
        "should_hold": len(should_hold),
        "posted_right": _rate(outcomes["posted_right"], len(should_post)),
        "held_right": _rate(outcomes["held_right"], len(should_hold)),
        "held_wrong_reason": outcomes["held_wrong_reason"],
        "held_should_post": outcomes["held_should_post"],
        "wrong_postings": outcomes["wrong_posting"],
        "posted_with_a_description_differing": sum(
            bool(i["description_differs"]) for i in invoices
        ),
        "always_held": _rate(sum(i["decision"] == "hold" for i in always), len(always)),
        "reasons_holding_postable": dict(
            sorted(Counter(i["reason"] for i in should_post if i["decision"] == "hold").items())
        ),
        "totals_checked": sum(i["total_checked"] for i in invoices),
    }


def _rate(right: int, total: int) -> dict[str, Any]:
    return {
        "right": right,
        "total": total,
        "rate": round(right / total, 4) if total else None,
        "wilson_95": [round(value, 4) for value in wilson(right, total) or []] or None,
    }


def _floors(groups: dict[str, Any], invoices: list[dict[str, Any]]) -> dict[str, bool]:
    main = groups["A-E"]
    seed = [i for i in invoices if i["group"] in ("A-E", "F")]
    held = [i for i in seed if i["expected"] == "held"]
    return {
        "no_wrong_postings_F_included": all(i["outcome"] != "wrong_posting" for i in seed),
        "posted_without_a_person_at_least_90": (main["posted_right"]["rate"] or 0)
        >= FLOORS["posted_without_a_person"],
        "held_for_the_right_reason_at_least_95": (
            sum(i["outcome"] == "held_right" for i in held) / len(held)
            >= FLOORS["held_for_the_right_reason"]
        ),
        "duplicates_bank_currency_and_scans_all_held": main["always_held"]["right"]
        == main["always_held"]["total"],
    }


def headline(group: str, data: dict[str, Any]) -> str:
    """One plain sentence: what posted correctly, what was held for the right reason, and the
    wrong postings."""
    posted, held = data["posted_right"], data["held_right"]
    wrong = data["wrong_postings"]
    parts = []
    if posted["total"]:
        parts.append(f"posts {posted['right'] or 'none'} of the {posted['total']} that should post")
    if held["total"]:
        parts.append(
            f"holds {held['right']} of the {held['total']} that should be held for the right "
            "first reason"
        )
    parts.append(f"{wrong} wrong posting{'' if wrong == 1 else 's'}")
    return f"{GROUP_NAMES.get(group, group)}, {data['invoices']} invoices: {'; '.join(parts)}."


def markdown(report: dict[str, Any]) -> str:
    out = [f"# Invoice outcome eval: {report['set']}", ""]
    out += [
        f"Invoice dates judged as of {report['as_of']}. Each invoice is checked against the "
        "shipped ERP state alone. The mix is harder than a real accounts-payable inbox on "
        "purpose, so the share posted is not a forecast for real mail.",
        "",
    ]
    for group, data in report["groups"].items():
        out += [f"## {GROUP_NAMES.get(group, group)}", "", report["headline"][group], ""]
        out += ["| Measure | Right | Of | Rate | 95% Wilson |", "| --- | --- | --- | --- | --- |"]
        rows = [
            ("Posted without a person, correctly", data["posted_right"]),
            ("Held for the right first reason", data["held_right"]),
            ("Duplicates, bank changes, currency mismatches and scans held", data["always_held"]),
        ]
        for label, item in rows:
            rate = "n/a" if item["rate"] is None else f"{item['rate']:.2%}"
            interval = (
                "n/a"
                if not item["wilson_95"]
                else f"{item['wilson_95'][0]:.1%} to {item['wilson_95'][1]:.1%}"
            )
            out.append(f"| {label} | {item['right']} | {item['total']} | {rate} | {interval} |")
        out += [
            "",
            f"Wrong postings: {data['wrong_postings']}. Held for another first reason: "
            f"{data['held_wrong_reason']}. Should post but held: {data['held_should_post']}. "
            f"Totals at `checked`: {data['totals_checked']} of {data['invoices']}.",
            "",
            "Posted correctly but with a line description that differs from the label: "
            f"{data['posted_with_a_description_differing']}.",
            "",
        ]
        if data["reasons_holding_postable"]:
            out += ["Why invoices that should post were held:", ""]
            out += [
                f"- `{reason}` ({REASONS.get(reason, reason)}): {count}"
                for reason, count in data["reasons_holding_postable"].items()
            ]
            out.append("")
    if "floors" in report:
        out += ["## Floors (seed 23)", ""]
        out += [
            f"- {name}: {'PASS' if passed else 'FAIL'}" for name, passed in report["floors"].items()
        ]
        out.append("")
    out += [
        "## Each invoice",
        "",
        "| File | Expected | Decision | Outcome |",
        "| --- | --- | --- | --- |",
    ]
    for invoice in report["invoices"]:
        expected = invoice["expected"] + (
            f" `{invoice['expected_reason']}`" if invoice["expected_reason"] else ""
        )
        decided = invoice["decision"] + (f" `{invoice['reason']}`" if invoice["reason"] else "")
        outcome = invoice["outcome"].replace("_", " ")
        if invoice["wrong"]:
            outcome += f": {', '.join(invoice['wrong'])}"
        if invoice["description_differs"]:
            lines = ", ".join(str(line) for line in invoice["description_differs"])
            outcome += f"; description differs on line {lines}"
        out.append(f"| {invoice['file']} | {expected} | {decided} | {outcome} |")
    out.append("")
    return "\n".join(out)


def write(report: dict[str, Any]) -> tuple[Path, Path]:
    json_path, md_path = report_path(report["set"], "json"), report_path(report["set"], "md")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    md_path.write_text(markdown(report))
    return json_path, md_path
