"""The field eval: how many header fields, line items and boxes the reader gets right.

The generated seeds carry gold boxes from the generator, so a box is right when it overlaps
the gold box by at least half. The hand-labelled sets (wild, blind, blind-2) have no drawn
boxes: a box is right when the text poppler finds inside it equals the labelled printed value.
Poppler is the outside judge so the reader never grades its own glyphs; its answers are
recorded, so CI replays them without poppler installed.
"""

import hashlib
import json
import re
import shutil
import subprocess
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from docket.evaluation import wilson
from docket.invoices.erp_data import (
    Buyer,
    ErpData,
    OrderLine,
    PurchaseOrder,
    Receipt,
    Vendor,
    load_erp,
)
from docket.invoices.reader import Found, Level, Reading, checked_by_arithmetic, read_invoice

HEADER_FIELDS = [
    "vendor_name",
    "remit_to",
    "tax_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "po_number",
    "currency",
    "subtotal",
    "tax",
    "shipping",
    "total",
    "bank_account",
]
LINE_COLUMNS = ["description", "quantity", "unit_price", "amount"]
# The reader gives these as printed; matching them to the vendor's record is control 3's job.
AS_PRINTED = {"vendor_name", "remit_to"}
FLOORS = {"header_field": 0.98, "line_items": 0.97, "boxes": 0.95}
MIN_OVERLAP = 0.5
# Poppler counts a glyph as inside a crop when any of it is; the inset keeps a neighbour that
# merely touches the box edge out (measured in builds/invoices/measure.md).
INSET = 0.25
SETS = {
    "seed-21": Path("corpus/invoices/seed-21"),
    "seed-23": Path("corpus/invoices/seed-23"),
    "wild": Path("corpus/invoices/wild"),
    "blind": Path("corpus/invoices/blind"),
    "blind-2": Path("corpus/invoices/blind-2"),
}
# Labelled by hand from other producers: no drawn boxes, so poppler judges them.
HAND_LABELLED = {"wild", "blind", "blind-2"}
# The blind sets' vendors and POs stay in their erp_records.json and are added only for their
# evals, so the demo ERP, the generator and seeds 21 and 23 never see them.
OWN_RECORDS = {"blind", "blind-2"}
# The records give the quantity received, not when; the sets are judged as of this day.
RECEIVED_ON = date(2026, 11, 30)
REPORTS = Path("evals/invoices")
CROPS = REPORTS / "wild-crops.json"


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _printed(gold: dict[str, Any]) -> str | None:
    printed = gold.get("printed")
    if isinstance(printed, list):
        printed = " ".join(printed)
    return _clean(printed)


def _value_right(gold: dict[str, Any], found: Found, name: str = "") -> bool:
    if gold.get("labelled") is False:
        # A label outside the reader's lists: the right answer is not to claim the value,
        # unless arithmetic confirmed it, as for a total placed by position. Such a value is
        # right only when it is the labelled one.
        if checked_by_arithmetic(found):
            return found.value is not None and _clean(found.value) == _clean(str(gold["value"]))
        return found.level not in (Level.READ, Level.CHECKED)
    if name in AS_PRINTED:
        return _clean(found.value) == _printed(gold)
    if gold.get("value") is None:
        return found.value is None
    if gold.get("printed") is None and found.value is None:
        # Nothing printed, such as no shipping line: reading nothing is right.
        return True
    return found.value is not None and _clean(found.value) == _clean(str(gold["value"]))


def _overlap(first: list[float], second: list[float]) -> float:
    x0, y0 = max(first[0], second[0]), max(first[1], second[1])
    x1, y1 = min(first[2], second[2]), min(first[3], second[3])
    inner = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area = (first[2] - first[0]) * (first[3] - first[1]) + (second[2] - second[0]) * (
        second[3] - second[1]
    )
    return inner / (area - inner) if area - inner > 0 else 0.0


def _gold_box(gold: dict[str, Any], page: int) -> list[float] | None:
    boxes = [box[1:] for box in gold.get("boxes", []) if box[0] == page]
    if not boxes:
        return None
    return [
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    ]


class Cropper:
    """Text inside a box, from poppler or from the recording of an earlier poppler run."""

    def __init__(self, mode: str, recording: Path = CROPS):
        self.mode = mode
        self.recording = recording
        stored = json.loads(recording.read_text()) if recording.exists() else {}
        self.crops: dict[str, str] = stored.get("crops", {})
        self.version = stored.get("pdftotext")
        self.used: dict[str, str] = {}
        if mode == "poppler":
            if not shutil.which("pdftotext"):
                raise SystemExit("pdftotext (poppler) is not installed; use --crops replay")
            result = subprocess.run(
                ["pdftotext", "-v"], capture_output=True, text=True, check=False
            )
            self.version = (result.stderr or result.stdout).splitlines()[0]

    def text(
        self, path: Path, digest: str, page: int, box: tuple[float, float, float, float]
    ) -> str:
        key = f"{path.name}@{digest[:12]}:{page}:" + ",".join(f"{value:.2f}" for value in box)
        if self.mode == "replay":
            if key not in self.crops:
                raise SystemExit(f"Crop not recorded: {key}. Rerun with --crops poppler.")
            text = self.crops[key]
        else:
            height = float(PdfReader(path).pages[page - 1].mediabox.height)
            x0, y0, x1, y1 = box
            scale = 10  # pdftotext -r 720 gives pixels of 1/10 point
            args = [
                "pdftotext",
                "-r",
                "720",
                "-f",
                str(page),
                "-l",
                str(page),
                "-x",
                str(round((x0 + INSET) * scale)),
                "-y",
                str(round((height - y1 + INSET) * scale)),
                "-W",
                str(round((x1 - x0 - 2 * INSET) * scale)),
                "-H",
                str(round((y1 - y0 - 2 * INSET) * scale)),
                str(path),
                "-",
            ]
            text = subprocess.run(args, capture_output=True, text=True, check=True).stdout
        self.used[key] = text
        return text

    def save(self) -> None:
        if self.mode != "poppler":
            return
        self.recording.parent.mkdir(parents=True, exist_ok=True)
        document = {"pdftotext": self.version, "crops": dict(sorted(self.used.items()))}
        self.recording.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")


class _Tally:
    def __init__(self) -> None:
        self.counts: dict[str, list[int]] = {}

    def add(self, name: str, right: bool) -> None:
        entry = self.counts.setdefault(name, [0, 0])
        entry[0] += int(right)
        entry[1] += 1

    def rate(self, name: str) -> dict[str, Any]:
        right, total = self.counts.get(name, [0, 0])
        return {
            "right": right,
            "total": total,
            "rate": round(right / total, 4) if total else None,
            "wilson_95": [round(value, 4) for value in wilson(right, total) or []] or None,
        }


def with_records(erp: ErpData, path: Path) -> ErpData:
    """The ERP plus a set's own vendors and POs from its erp_records.json, as a new object.
    A vendor id or PO number already in the ERP, or repeated in the file, fails loudly."""
    records = json.loads(path.read_text())
    vendors = [Vendor.model_validate({"aliases": []} | record) for record in records["vendors"]]
    orders: list[PurchaseOrder] = []
    receipts: list[Receipt] = []
    for record in records["purchase_orders"]:
        lines = [
            OrderLine(
                line=line["line"],
                sku=line["sku"],
                description=line["description"],
                unit_price=line["unit_price"],
                quantity=line["ordered"],
            )
            for line in record["lines"]
        ]
        orders.append(PurchaseOrder.model_validate(record | {"lines": lines}))
        receipts += [
            Receipt(
                po=record["number"], line=line["line"], quantity=line["received"], date=RECEIVED_ON
            )
            for line in record["lines"]
            if line["received"]
        ]
    ids = Counter([vendor.id for vendor in [*erp.vendors, *vendors]])
    ids.update(order.number for order in [*erp.purchase_orders, *orders])
    clashes = sorted(key for key, count in ids.items() if count > 1)
    if clashes:
        raise ValueError(f"{path}: already in the ERP or repeated: {', '.join(clashes)}")
    return ErpData(
        vendors=[*erp.vendors, *vendors],
        purchase_orders=[*erp.purchase_orders, *orders],
        receipts=[*erp.receipts, *receipts],
        bills=list(erp.bills),
        buyer=erp.buyer,
    )


def set_erp(name: str) -> ErpData:
    """The ERP a set is judged against: the demo ERP, plus the set's own vendors and POs
    (OWN_RECORDS), with the set's own buyer when its invoices are addressed to another one."""
    folder = SETS[name]
    erp = load_erp()
    if name in OWN_RECORDS:
        erp = with_records(erp, folder / "erp_records.json")
    buyer = folder / "buyer.json"
    if buyer.exists():
        erp = ErpData(
            vendors=erp.vendors,
            purchase_orders=erp.purchase_orders,
            receipts=erp.receipts,
            bills=erp.bills,
            buyer=Buyer.model_validate_json(buyer.read_text()),
        )
    return erp


def _group(invoice: dict[str, Any], name: str) -> str:
    if name in HAND_LABELLED:
        return name
    return "F" if invoice["layout"] == "F" else "A-E"


def evaluate(name: str, erp: ErpData | None = None, crops: str = "replay") -> dict[str, Any]:
    folder = SETS[name]
    if erp is None:
        erp = set_erp(name)
    labels = json.loads((folder / "labels.json").read_text())
    digests = json.loads((folder / "digests.json").read_text())
    wild = name in HAND_LABELLED
    cropper = Cropper(crops, REPORTS / f"{name}-crops.json") if wild else None
    tallies: dict[str, _Tally] = {}
    levels: Counter[str] = Counter()
    triggers: Counter[str] = Counter()
    misses: list[dict[str, Any]] = []
    scans = {"total": 0, "held_with_no_fields": 0}
    for invoice in labels["invoices"]:
        path = folder / invoice["file"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != digests[invoice["file"]]:
            raise SystemExit(f"{path} does not match its pinned digest")
        reading = read_invoice(path, erp)
        for page in reading.pages:
            if page.status == "unreadable_text" and page.reason:
                triggers[page.reason.split(":")[0]] += 1
        group = _group(invoice, name)
        tally = tallies.setdefault(group, _Tally())
        if invoice.get("scanned"):
            _score_scan(reading, tally, scans)
            continue
        _score_fields(invoice, reading, tally, levels, misses, path, digest, cropper)
        _score_lines(invoice, reading, tally, levels, misses, path, digest, cropper)
    if cropper:
        cropper.save()
    report: dict[str, Any] = {
        "schema": "docket.invoice-field-eval.v1",
        "set": name,
        "invoices": len(labels["invoices"]),
        "groups": {},
        "levels": dict(sorted(levels.items())),
        "unreadable_triggers": dict(sorted(triggers.items())),
        "scans": scans,
        "misses": misses,
    }
    if cropper:
        report["box_judge"] = f"text inside the box, by {cropper.version}"
    else:
        report["box_judge"] = f"overlap with the gold box of at least {MIN_OVERLAP}"
    for group, tally in sorted(tallies.items()):
        report["groups"][group] = {
            "header_fields": {field: tally.rate(f"field:{field}") for field in HEADER_FIELDS},
            "header_fields_all": tally.rate("fields"),
            "line_items": tally.rate("lines"),
            "line_items_extra": tally.counts.get("extra_lines", [0, 0])[1],
            "wrong_at_checked": tally.counts.get("wrong_at_checked", [0, 0])[1],
            "line_sku": tally.rate("sku"),
            "boxes": tally.rate("boxes"),
        }
    if name == "seed-23" and "A-E" in report["groups"]:
        report["floors"] = _floors(report["groups"]["A-E"])
    return report


def _floors(group: dict[str, Any]) -> dict[str, bool]:
    fields = group["header_fields"]
    return {
        "header_fields_each_at_least_98": all(
            item["rate"] is None or item["rate"] >= FLOORS["header_field"]
            for item in fields.values()
        ),
        "line_items_at_least_97": (group["line_items"]["rate"] or 0) >= FLOORS["line_items"],
        "boxes_at_least_95": (group["boxes"]["rate"] or 0) >= FLOORS["boxes"],
    }


def _box_right(
    gold: dict[str, Any],
    found: Found,
    path: Path,
    digest: str,
    cropper: Cropper | None,
) -> bool | None:
    """None when there is nothing to judge: no gold box, or nothing printed. A value with
    something to judge and no box from the reader, or a box on a page the gold box is not
    on, is a miss."""
    if cropper is None:
        if not gold.get("boxes"):
            return None
        if found.box is None or found.page is None:
            return False
        target = _gold_box(gold, found.page)
        if target is None:
            return False
        return _overlap(list(found.box), target) >= MIN_OVERLAP
    printed = _printed(gold)
    if printed is None:
        return None
    if found.box is None or found.page is None:
        return False
    return _clean(cropper.text(path, digest, found.page, found.box)) == printed


def _score_scan(reading: Reading, tally: _Tally, scans: dict[str, int]) -> None:
    scans["total"] += 1
    empty = all(f.value is None for f in reading.fields.values()) and not reading.lines
    scans["held_with_no_fields"] += int(reading.status == "no_text_layer" and empty)
    # A scan has no text layer to read, so any value on it at checked is wrong.
    cells = [*reading.fields.values(), *(cell for line in reading.lines for cell in line.values())]
    for cell in cells:
        if cell.level == Level.CHECKED:
            tally.add("wrong_at_checked", False)


def _score_fields(invoice, reading: Reading, tally, levels, misses, path, digest, cropper) -> None:
    for field in HEADER_FIELDS:
        gold = invoice["fields"].get(field, {"printed": None, "value": None})
        found = reading.fields[field]
        right = _value_right(gold, found, field)
        tally.add(f"field:{field}", right)
        tally.add("fields", right)
        levels[f"{field}:{found.level}"] += 1
        if not right and found.level == Level.CHECKED:
            tally.add("wrong_at_checked", False)
        if not right:
            misses.append(
                {
                    "file": invoice["file"],
                    "field": field,
                    "gold": gold.get("value"),
                    "read": found.value,
                    "level": str(found.level),
                    "rule": found.rule,
                }
            )
        elif found.value is not None:
            boxed = _box_right(gold, found, path, digest, cropper)
            if boxed is not None:
                tally.add("boxes", boxed)
                if not boxed:
                    misses.append(
                        {"file": invoice["file"], "field": field, "box": list(found.box or ())}
                    )


def _score_lines(invoice, reading: Reading, tally, levels, misses, path, digest, cropper) -> None:
    gold_lines = invoice["lines"]
    read_lines = reading.lines
    for index, gold in enumerate(gold_lines):
        found = read_lines[index] if index < len(read_lines) else None
        right = found is not None and all(_value_right(gold[c], found[c]) for c in LINE_COLUMNS)
        tally.add("lines", right)
        if found is not None:
            for column in [*LINE_COLUMNS, "sku"]:
                cell = gold.get(column, {"printed": None, "value": None})
                if found[column].level == Level.CHECKED and not _value_right(cell, found[column]):
                    tally.add("wrong_at_checked", False)
        if found is not None and gold.get("sku", {}).get("value") is not None:
            tally.add("sku", _value_right(gold["sku"], found["sku"]))
        if not right:
            misses.append(
                {
                    "file": invoice["file"],
                    "line": index + 1,
                    "gold": {c: gold[c]["value"] for c in LINE_COLUMNS},
                    "read": {c: found[c].value for c in LINE_COLUMNS} if found else None,
                }
            )
            continue
        assert found is not None
        for column in [*LINE_COLUMNS, "sku"]:
            if column not in gold or gold[column].get("value") is None:
                continue
            levels[f"line.{column}:{found[column].level}"] += 1
            # A box is judged only for a right value, as for header fields: a SKU not read
            # is already a miss in the SKU count.
            if column == "sku" and not _value_right(gold["sku"], found["sku"]):
                continue
            boxed = _box_right(gold[column], found[column], path, digest, cropper)
            if boxed is not None:
                tally.add("boxes", boxed)
                if not boxed:
                    misses.append(
                        {
                            "file": invoice["file"],
                            "line": index + 1,
                            "column": column,
                            "box": list(found[column].box or ()),
                        }
                    )
    for found in read_lines[len(gold_lines) :]:
        tally.add("extra_lines", False)
        # A row that is not on the invoice has no right value, so any of it at checked is wrong.
        for cell in found.values():
            if cell.level == Level.CHECKED:
                tally.add("wrong_at_checked", False)


def markdown(report: dict[str, Any]) -> str:
    out = [f"# Invoice field eval: {report['set']}", ""]
    out.append(f"{report['invoices']} invoices. Boxes judged by {report['box_judge']}.")
    out.append("")
    for group, data in report["groups"].items():
        out += [
            f"## {group}",
            "",
            "| Measure | Right | Of | Rate | 95% Wilson |",
            "| --- | --- | --- | --- | --- |",
        ]
        rows = [("All header fields", data["header_fields_all"])]
        rows += [(f"`{field}`", data["header_fields"][field]) for field in HEADER_FIELDS]
        rows += [
            ("Line items, four columns", data["line_items"]),
            ("Line SKU", data["line_sku"]),
            ("Boxes", data["boxes"]),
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
            f"Lines read that are not on the invoice: {data['line_items_extra']}.",
            "",
            f"Values wrong at `checked`: {data['wrong_at_checked']}.",
            "",
        ]
    if "floors" in report:
        out += ["## Floors (seed 23, layouts A to E)", ""]
        out += [
            f"- {name}: {'PASS' if passed else 'FAIL'}" for name, passed in report["floors"].items()
        ]
        out.append("")
    scans = report["scans"]
    if scans["total"]:
        out += [
            f"Scans: {scans['held_with_no_fields']} of {scans['total']} read as `no_text_layer` "
            "with no fields.",
            "",
        ]
    triggers = report["unreadable_triggers"]
    out.append(
        "Pages held as `unreadable_text`: "
        + (", ".join(f"{name} {count}" for name, count in triggers.items()) if triggers else "none")
        + "."
    )
    out += ["", f"Misses listed in the JSON report: {len(report['misses'])}.", ""]
    return "\n".join(out)


def write(report: dict[str, Any], folder: Path = REPORTS) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    json_path = folder / f"{report['set']}.json"
    md_path = folder / f"{report['set']}.md"
    json_path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    md_path.write_text(markdown(report))
    return json_path, md_path
