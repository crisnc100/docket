"""Matching an invoice to the ERP's records: its vendor (control 3) and each line's PO line
(control 9). Each match keeps the evidence it rests on, so a person sees why.

The vendor is matched here from the invoice's own words, never from the reader's vendor
lookup: the reader picks a vendor only to know how numbers and dates are written, and a
control that reused that pick would check the reader against itself.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher

from docket.invoices.erp_data import OrderLine, PurchaseOrder, Vendor
from docket.invoices.glyphs import TextLayer, lines
from docket.invoices.reader import Found, Level, Reading

TAX_ID = "tax id"
NAME = "name"
REMIT_TO = "remit-to address"


@dataclass
class VendorMatch:
    vendor: Vendor | None
    signals: list[str]
    # Every vendor with at least one signal, and its signals.
    candidates: dict[str, list[str]] = field(default_factory=dict)
    code: str | None = None
    detail: str = ""


@dataclass
class LineMatch:
    po_line: OrderLine | None
    by: str | None  # "sku" or "description"
    detail: str


def page_text(layer: TextLayer, reading: Reading) -> list[str]:
    """The text of every line the reader read, item table included, page by page."""
    readable = {page.page for page in reading.pages if page.status == "text"}
    return [line.text for line in lines(glyph for glyph in layer.glyphs if glyph.page in readable)]


def match_vendor(
    reading: Reading, text: list[str], vendors: list[Vendor], name_ratio: Decimal
) -> VendorMatch:
    """Two of three signals for one vendor, and none for any other (plan, control 3): the tax
    id read equals the record's; the name read equals the legal name or an alias, or is
    spelled within name_ratio of one; the record's remit-to address appears in the text."""
    tax_id = _value(reading.fields["tax_id"])
    name = _value(reading.fields["vendor_name"])
    words = [_words(line) for line in text]
    candidates: dict[str, list[str]] = {}
    for vendor in vendors:
        signals = []
        if tax_id and _compact(tax_id) == _compact(vendor.tax_id):
            signals.append(TAX_ID)
        if name and _name_matches(name, vendor, name_ratio):
            signals.append(NAME)
        if _address_appears(vendor.remit_to, words):
            signals.append(REMIT_TO)
        if signals:
            candidates[vendor.id] = signals
    by_id = {vendor.id: vendor for vendor in vendors}
    if not candidates:
        return VendorMatch(None, [], {}, "vendor_unknown", "no vendor's tax id, name or address")
    best = max(candidates, key=lambda vendor_id: len(candidates[vendor_id]))
    if len(candidates) > 1:
        named = ", ".join(f"{vendor_id} ({', '.join(s)})" for vendor_id, s in candidates.items())
        return VendorMatch(None, [], candidates, "vendor_uncertain", f"two vendors named: {named}")
    if len(candidates[best]) < 2:
        return VendorMatch(
            None,
            [],
            candidates,
            "vendor_uncertain",
            f"one signal only for {best}: {candidates[best][0]}",
        )
    return VendorMatch(by_id[best], candidates[best], candidates, None, ", ".join(candidates[best]))


def match_lines(
    reading: Reading, order: PurchaseOrder, description_ratio: Decimal
) -> list[LineMatch]:
    """Each invoice line's PO line: by SKU, or else by a description within description_ratio
    at the PO's unit price. Similar descriptions can name different items ("x 2 in" and "x 3
    in"), so a description maps a line only at the PO's price, and a tie maps it to neither."""
    matches = []
    for item in reading.lines:
        sku = item["sku"].value
        by_sku = [po for po in order.lines if sku and _compact(po.sku) == _compact(sku)]
        if len(by_sku) == 1:
            matches.append(LineMatch(by_sku[0], "sku", f"SKU {sku}"))
            continue
        description = item["description"].value or ""
        price = item["unit_price"].value
        scored = [
            (_ratio(description, po.description), po)
            for po in order.lines
            if price is not None and Decimal(price) == po.unit_price
        ]
        scored = [(ratio, po) for ratio, po in scored if ratio >= float(description_ratio)]
        top = max((ratio for ratio, _ in scored), default=None)
        best = [po for ratio, po in scored if ratio == top]
        if len(best) == 1:
            matches.append(
                LineMatch(best[0], "description", f"description {top:.2f} at the PO's unit price")
            )
        else:
            reason = "two PO lines match equally" if best else "no PO line by SKU or description"
            matches.append(LineMatch(None, None, reason))
    return matches


def _value(found: Found) -> str | None:
    return found.value if found.level in (Level.READ, Level.CHECKED) else None


def _compact(text: str) -> str:
    return re.sub(r"[\s\-.]", "", text).upper()


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _ratio(first: str, second: str) -> float:
    return SequenceMatcher(None, _key(first), _key(second)).ratio()


def _name_matches(name: str, vendor: Vendor, ratio: Decimal) -> bool:
    return any(
        _key(name) == _key(known) or _ratio(name, known) >= float(ratio)
        for known in [vendor.legal_name, *vendor.aliases]
    )


def _words(text: str) -> list[str]:
    return [word for word in (re.sub(r"^\W+|\W+$", "", w.lower()) for w in text.split()) if word]


def _address_appears(address: str, lines_words: list[list[str]]) -> bool:
    """Each comma-separated part of the address appears, word for word, within one line."""
    parts = [_words(part) for part in address.split(",")]
    return all(
        any(_contains(line, part) for line in lines_words) for part in parts if part
    ) and any(parts)


def _contains(line: list[str], part: list[str]) -> bool:
    return any(line[i : i + len(part)] == part for i in range(len(line) - len(part) + 1))
