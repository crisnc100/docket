"""Data for the front page's "Vendor bills" playback, built from committed files only.

The page never runs the reader or the controls. It plays back what `check_invoice` decides for
four committed invoices, beside the headline of the committed outcome reports.
`tests/test_invoice_front_demo.py` fails when web/public/home/bills.json, or a PDF copied
beside it, drifts from this output.

Regenerate with: uv run python -m docket.invoices.front_demo
"""

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

from docket.invoices.controls import CONTROLS, REASONS, check_invoice, load_policy, policy_json
from docket.invoices.evaluate import AS_OF, GROUP_NAMES, report_path
from docket.invoices.field_eval import SETS, set_erp
from docket.invoices.lookup import ShippedErp
from docket.invoices.reader import Found

OUTPUT = Path("web/public/home/bills.json")
PDF_FOLDER = Path("web/public/home/bills")
PDF_URL = "/home/bills/"

# Order is the order of the page's tabs. Three seed-23 invoices from layouts A to E, the part
# never used to change the reader, and one wild invoice printed by another producer.
DOCUMENTS = (
    ("seed-23", "inv-042-clean.pdf", "Matches its PO"),
    ("seed-23", "inv-068-price_over_tolerance.pdf", "Price 4% over the PO"),
    ("seed-23", "inv-076-bank_details_changed.pdf", "Bank details changed"),
    ("wild", "chrome-1.pdf", "Printed from Chrome"),
)
# The outcome reports in the order the README's results table lists them.
HEADLINE_SETS = ("seed-23", "wild", "blind", "blind-2")


def _found(found: Found) -> dict[str, Any]:
    return {
        "value": found.value,
        "level": found.level.value,
        "rule": found.rule,
        "text": found.text,
        "page": found.page,
        "box": [round(value, 2) for value in found.box] if found.box else None,
    }


def _labels(set_name: str) -> dict[str, Any]:
    return json.loads((SETS[set_name] / "labels.json").read_text())


def _flagged(controls: list[dict[str, Any]], row: dict[str, Any]) -> list[str]:
    """The failing line controls that name this row in their detail. Controls 9 and 10 name
    invoice lines ("line 2: ..."), control 11 names PO lines ("PO line 5: ...")."""
    names = {
        "line_not_on_po": f"line {row['line']}:",
        "price_variance": f"line {row['line']}:",
        "qty_exceeds_received": f"PO line {row['po_line']}:",
    }
    flagged = []
    for control in controls:
        prefix = names.get(control["code"] or "")
        if control["status"] != "fail" or prefix is None:
            continue
        if any(part.strip().startswith(prefix) for part in control["detail"].split(";")):
            flagged.append(control["code"])
    return flagged


def _document(set_name: str, filename: str, title: str) -> dict[str, Any]:
    path = SETS[set_name] / filename
    labels = _labels(set_name)
    as_of = date.fromisoformat(labels["as_of"]) if "as_of" in labels else AS_OF
    erp = set_erp(set_name)
    lookup = ShippedErp(erp)
    reading, decision = check_invoice(path, erp, as_of, lookup, load_policy())
    result = decision.to_json()
    # Control 7 passed whenever there are match rows, so this is the PO they were matched to.
    po = reading.fields["po_number"].value
    order = lookup.purchase_order(po) if po and result["match"] else None
    po_lines = {line.line: line for line in order.lines} if order else {}
    rows = []
    for row in result["match"]:
        po_line = po_lines.get(row["po_line"])
        rows.append(
            row
            | {
                "po_description": po_line.description if po_line else None,
                "flagged": _flagged(result["controls"], row),
            }
        )
    first = next((c for c in result["controls"] if c["status"] == "fail"), None)
    return {
        "id": Path(filename).stem,
        "title": title,
        "set": set_name,
        "file": filename,
        "pdf": PDF_URL + filename,
        "as_of": as_of.isoformat(),
        "pages": len(reading.pages),
        "vendor": {
            "id": result["vendor"]["id"],
            "signals": result["vendor"]["signals"],
            "po": order.number if order else None,
        },
        "fields": {name: _found(found) for name, found in reading.fields.items()},
        "lines": [{name: _found(found) for name, found in line.items()} for line in reading.lines],
        "match": rows,
        "decision": {
            "post": decision.post,
            "reason": decision.reason,
            "reason_words": result["reason_words"],
            "detail": first["detail"] if first else "",
            "failures": result["failures"],
        },
        "controls": result["controls"],
        "bill": decision.bill,
    }


def _headline() -> dict[str, Any]:
    rows = []
    for set_name in HEADLINE_SETS:
        report = json.loads(report_path(set_name, "json").read_text())
        for group, data in report["groups"].items():
            rows.append(
                {
                    "set": set_name,
                    "group": group,
                    "name": GROUP_NAMES.get(group, group),
                    "report": str(report_path(set_name, "md")),
                    "invoices": data["invoices"],
                    "posted_right": data["posted_right"]["right"],
                    "should_post": data["should_post"],
                    "held_right": data["held_right"]["right"],
                    "should_hold": data["should_hold"],
                    "wrong_postings": data["wrong_postings"],
                }
            )
    return {
        "invoices": sum(row["invoices"] for row in rows),
        "sets": len(rows),
        "wrong_postings": sum(row["wrong_postings"] for row in rows),
        "rows": rows,
    }


def build() -> dict[str, Any]:
    policy = policy_json()
    return {
        "checks": len(CONTROLS),
        "policy": {
            "price_tolerance_percent": f"{float(policy['price_tolerance']) * 100:g}",
            "price_line_excess": policy["price_line_excess"],
            "freight_without_po_line": policy["freight_without_po_line"],
            "approval_limit": policy["approval_limit"],
            "invoice_max_age_days": policy["invoice_max_age_days"],
            "possible_duplicate_days": policy["possible_duplicate_days"],
        },
        "reasons": REASONS,
        "headline": _headline(),
        "documents": [_document(*document) for document in DOCUMENTS],
    }


def render() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=False) + "\n"


def write() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render())
    PDF_FOLDER.mkdir(parents=True, exist_ok=True)
    for set_name, filename, _ in DOCUMENTS:
        shutil.copyfile(SETS[set_name] / filename, PDF_FOLDER / filename)


if __name__ == "__main__":
    write()
