"""The 14 AP controls: post an invoice, or hold it for a person with the first failing reason.

The controls run in the plan's fixed order (builds/invoices/plan.md, "Matching and controls").
Every control that can run does, so every failure is listed; one that needs what an earlier
failure left out (no vendor, no PO) is marked not run. An invoice posts only when all 14 pass.
The tolerances are business policy in config/invoice_controls.json, not tuned to any corpus.
"""

import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from docket.invoices.erp_data import ErpData, PurchaseOrder, Vendor
from docket.invoices.glyphs import TextLayer, read_glyphs
from docket.invoices.lookup import ErpLookup, ShippedErp
from docket.invoices.match import LineMatch, VendorMatch, match_lines, match_vendor, page_text
from docket.invoices.reader import Found, Level, Reading, money_runs, read_layer

POLICY = Path("config/invoice_controls.json")
CENT = Decimal("0.01")

CONTROLS = {
    1: "readable",
    2: "arithmetic",
    3: "vendor",
    4: "bank details",
    5: "duplicate",
    6: "possible duplicate",
    7: "purchase order",
    8: "currency",
    9: "line match",
    10: "price",
    11: "quantity",
    12: "shipping",
    13: "dates",
    14: "approval",
}

# Plain words for each reason, as a person sees them in the exceptions queue.
REASONS = {
    "unreadable_text": "Text the reader cannot read safely",
    "no_text_layer": "Scanned: no text to read",
    "fields_missing": "Required fields not found",
    "totals_dont_add_up": "Totals don't add up",
    "total_unconfirmed": "Total not confirmed: other numbers on the page are not explained",
    "vendor_unknown": "Vendor not in the ERP",
    "vendor_uncertain": "Vendor not certain",
    "bank_details_changed": "Bank details changed",
    "duplicate": "Same invoice already billed",
    "possible_duplicate": "Possible duplicate",
    "no_po": "No PO",
    "po_unknown": "PO not in the ERP",
    "po_other_vendor": "PO belongs to another vendor",
    "po_closed": "PO closed",
    "currency_mismatch": "Currency differs from the PO",
    "line_not_on_po": "Line not on the PO",
    "price_variance": "Price over tolerance",
    "qty_exceeds_received": "Billed for more than arrived",
    "unplanned_freight": "Shipping not on the PO",
    "date_out_of_range": "Invoice date out of range",
    "needs_approval": "Needs approval",
}


# ISO 4217 alphabetic codes in use, and those withdrawn since 2020. Any of them printed means
# the invoice states a currency, so the vendor record's is never taken in its place.
ISO_4217 = frozenset(
    """
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BOV BRL BSD
    BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUC CUP CVE CZK DJF DKK DOP
    DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HRK HTG HUF IDR ILS
    INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD
    MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR
    PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SLL SOS
    SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW
    UZS VED VES VND VUV WST XAF XAG XAU XBA XBB XBC XBD XCD XCG XDR XOF XPD XPF XPT XSU XTS
    XUA XXX YER ZAR ZMW ZWG ZWL
    """.split()
)
VENDOR_CURRENCY_RULE = "vendor record, the same as the PO's; no currency printed"
MIXED_CURRENCY_RULE = "another currency is printed too"
# The signs and codes that name each currency the reader reads.
OWN_MARKS = {"USD": {"$", "US$", "USD"}, "EUR": {"€", "EUR"}}


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    required_fields: list[str]
    vendor_name_ratio: Decimal
    line_description_ratio: Decimal
    possible_duplicate_days: int
    price_tolerance: Decimal
    price_line_excess: Decimal
    freight_without_po_line: Decimal
    invoice_max_age_days: int
    approval_limit: Decimal


def load_policy(path: Path = POLICY) -> Policy:
    return Policy.model_validate_json(path.read_text())


@dataclass
class Result:
    control: int
    name: str
    status: str  # "pass", "fail" or "not run"
    code: str | None = None
    detail: str = ""


@dataclass
class MatchRow:
    """One invoice line beside its PO line, with what each line control found."""

    line: int
    po_line: int | None
    by: str | None
    quantity: str | None
    unit_price: str | None
    po_unit_price: str | None = None
    variance: str | None = None  # the unit price against the PO's, as a percentage
    excess: str | None = None  # what the line costs above the PO price
    open_to_bill: int | None = None


@dataclass
class Decision:
    post: bool
    reason: str | None
    results: list[Result]
    vendor: VendorMatch
    rows: list[MatchRow] = field(default_factory=list)
    # The bill an ERP receives; built only when the invoice posts.
    bill: dict[str, Any] | None = None
    missing_fields: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "decision": "post" if self.post else "hold",
            "reason": self.reason,
            "reason_words": REASONS.get(self.reason or "", None),
            "failures": [r.code for r in self.results if r.status == "fail"],
            "vendor": {
                "id": self.vendor.vendor.id if self.vendor.vendor else None,
                "signals": self.vendor.signals,
                "candidates": self.vendor.candidates,
                "detail": self.vendor.detail,
            },
            "match": [asdict(row) for row in self.rows],
            "controls": [asdict(result) for result in self.results],
            "bill": self.bill,
        }


def check_invoice(
    source: str | Path | bytes,
    erp: ErpData,
    as_of: date,
    lookup: ErpLookup | None = None,
    policy: Policy | None = None,
) -> tuple[Reading, Decision]:
    """Reads an invoice and decides it. The reader gets the ERP's records only to know how the
    vendor writes numbers and dates; the controls read the ERP through lookup."""
    return check_layer(read_glyphs(source), erp, as_of, lookup, policy)


def check_layer(
    layer: TextLayer,
    erp: ErpData,
    as_of: date,
    lookup: ErpLookup | None = None,
    policy: Policy | None = None,
) -> tuple[Reading, Decision]:
    reading = read_layer(layer, erp)
    decision = decide(reading, page_text(layer, reading), lookup or ShippedErp(erp), as_of, policy)
    return reading, decision


def decide(
    reading: Reading,
    text: list[str],
    lookup: ErpLookup,
    as_of: date,
    policy: Policy | None = None,
) -> Decision:
    policy = policy or load_policy()
    run = _Run()
    match = match_vendor(reading, text, list(lookup.vendors()), policy.vendor_name_ratio)
    vendor = match.vendor
    fields = reading.fields | {"currency": _currency(reading, text, vendor, lookup)}

    missing_fields: list[str] = []

    # 1. Readable
    if reading.status == "unreadable_text":
        held = [p.reason or "" for p in reading.pages if p.status == "unreadable_text"]
        run.fail(1, "unreadable_text", "; ".join(held))
    elif reading.status == "no_text_layer":
        run.fail(1, "no_text_layer", "a page has no text layer")
    else:
        missing = []
        for name in policy.required_fields:
            if detail := _missing(name, fields[name]):
                missing_fields.append(name)
                missing.append(detail)
        if not reading.lines:
            missing_fields.append("line_items")
            missing.append("line items")
        if missing:
            run.fail(1, "fields_missing", f"not read at a known label: {', '.join(missing)}")
        else:
            run.ok(1)

    # 2. Arithmetic
    subtotal, total = _amount(fields["subtotal"]), _amount(fields["total"])
    tax, shipping = _amount(fields["tax"]) or Decimal(0), _amount(fields["shipping"]) or Decimal(0)
    if not reading.lines or subtotal is None or total is None:
        run.skip(2, "no line items, subtotal or total read")
    else:
        faults = []
        amounts = []
        for index, item in enumerate(reading.lines, start=1):
            quantity, price, amount = (
                _amount(item[name]) for name in ("quantity", "unit_price", "amount")
            )
            if quantity is None or price is None or amount is None:
                faults.append(f"line {index} is missing a number")
                continue
            amounts.append(amount)
            if _cents(quantity * price) != amount:
                faults.append(f"line {index}: {quantity} x {price} is not {amount}")
        if not faults and sum(amounts, Decimal(0)) != subtotal:
            faults.append(
                f"the lines add up to {sum(amounts, Decimal(0))}, not the subtotal {subtotal}"
            )
        if subtotal + tax + shipping != total:
            faults.append(f"{subtotal} + {tax} + {shipping} is not the total {total}")
        if faults:
            run.fail(2, "totals_dont_add_up", "; ".join(faults))
        elif fields["total"].level != Level.CHECKED:
            words = ", ".join(found.value or "" for found in reading.unclaimed)
            run.fail(2, "total_unconfirmed", f"not explained: {words}" if words else "")
        else:
            run.ok(2)

    # 3. Vendor
    if vendor is None:
        run.fail(3, match.code or "vendor_unknown", match.detail)
    else:
        run.ok(3, match.detail)

    # 4. Bank details
    if vendor is None:
        run.skip(4, "no vendor matched")
    else:
        changed = [
            found
            for found in reading.bank_accounts
            if _compact(found.value or "") != _compact(vendor.bank_account)
        ]
        if changed:
            shown = ", ".join(f"ending {_compact(found.value or '')[-4:]}" for found in changed)
            run.fail(
                4,
                "bank_details_changed",
                f"account {shown} differs from the record's, ending {vendor.bank_account[-4:]}",
            )
        elif reading.bank_wording and not reading.bank_accounts:
            run.fail(
                4,
                "bank_details_changed",
                f"payment wording ({', '.join(reading.bank_wording)}) with no account read",
            )
        else:
            run.ok(4)

    # 5 and 6. Duplicates against the vendor's bills
    number = fields["invoice_number"].value if _read(fields["invoice_number"]) else None
    invoice_date = _date(fields["invoice_date"])
    bills = list(lookup.bills(vendor.id)) if vendor else []
    if vendor is None or number is None:
        run.skip(5, "no vendor matched or no invoice number read")
    else:
        same = [b for b in bills if normalize_number(b.invoice_number) == normalize_number(number)]
        if same:
            run.fail(5, "duplicate", f"{same[0].invoice_number} is already billed")
        else:
            run.ok(5)
    if vendor is None or number is None or total is None or invoice_date is None:
        run.skip(6, "no vendor, invoice number, total or invoice date")
    else:
        window = policy.possible_duplicate_days
        near = [
            b
            for b in bills
            if b.total == total
            and abs((b.invoice_date - invoice_date).days) <= window
            and normalize_number(b.invoice_number) != normalize_number(number)
        ]
        if near:
            run.fail(
                6,
                "possible_duplicate",
                f"{near[0].invoice_number} has the same total, dated {near[0].invoice_date}",
            )
        else:
            run.ok(6)

    # 7. Purchase order
    order: PurchaseOrder | None = None
    po = fields["po_number"]
    if vendor is None:
        run.skip(7, "no vendor matched")
    elif not _read(po):
        detail = "no PO number read"
        if po.level == Level.SUGGESTED:
            detail = f"{po.value} was found with no label, so it is not used"
        run.fail(7, "no_po", detail)
    else:
        found_order = lookup.purchase_order(po.value or "")
        if found_order is None:
            run.fail(7, "po_unknown", f"{po.value} is not in the ERP")
        elif found_order.vendor_id != vendor.id:
            run.fail(7, "po_other_vendor", f"{po.value} belongs to {found_order.vendor_id}")
        elif found_order.status != "open":
            run.fail(7, "po_closed", f"{po.value} is {found_order.status}")
        else:
            order = found_order
            run.ok(7, order.number)

    # 8. Currency
    currency = fields["currency"]
    if order is None or not _read(currency):
        run.skip(8, "no open PO of this vendor, or no currency printed")
    elif currency.value != order.currency:
        run.fail(8, "currency_mismatch", f"invoice {currency.value}, PO {order.currency}")
    else:
        run.ok(8, currency.rule if currency.rule == VENDOR_CURRENCY_RULE else "")

    # 9 to 11. The lines against the PO
    rows: list[MatchRow] = []
    if order is None or not reading.lines:
        for control in (9, 10, 11):
            run.skip(control, "no open PO of this vendor, or no line items")
    else:
        matches = match_lines(reading, order, policy.line_description_ratio)
        rows = _rows(reading, matches)
        unmapped = [row.line for row in rows if row.po_line is None]
        if unmapped:
            reasons = "; ".join(
                f"line {row.line}: {m.detail}"
                for row, m in zip(rows, matches, strict=True)
                if m.po_line is None
            )
            run.fail(9, "line_not_on_po", reasons)
        else:
            run.ok(9)
        _price(run, rows, matches, policy)
        _quantity(run, rows, matches, order, lookup)

    # 12. Shipping
    if order is None:
        run.skip(12, "no open PO of this vendor")
    else:
        cap = order.freight if order.freight is not None else policy.freight_without_po_line
        where = "the PO's freight line" if order.freight is not None else "with no freight line"
        if shipping > cap:
            run.fail(12, "unplanned_freight", f"shipping {shipping} over {cap}, {where}")
        else:
            run.ok(12)

    # 13. Dates
    if invoice_date is None:
        run.skip(13, "no invoice date read")
    else:
        oldest = as_of - timedelta(days=policy.invoice_max_age_days)
        if invoice_date > as_of or invoice_date < oldest:
            run.fail(13, "date_out_of_range", f"{invoice_date} is not between {oldest} and {as_of}")
        else:
            run.ok(13)

    # 14. Approval
    if total is None:
        run.skip(14, "no total read")
    elif total >= policy.approval_limit:
        run.fail(14, "needs_approval", f"total {total} is {policy.approval_limit} or more")
    else:
        run.ok(14)

    failures = [result for result in run.results if result.status == "fail"]
    post = not failures and all(result.status == "pass" for result in run.results)
    decision = Decision(
        post,
        failures[0].code if failures else None,
        run.results,
        match,
        rows,
        missing_fields=tuple(missing_fields),
    )
    if post and vendor is not None and order is not None and invoice_date is not None:
        decision.bill = _bill(reading, fields, vendor, order, rows, invoice_date)
    return decision


def _currency(reading: Reading, text: list[str], vendor: Vendor | None, lookup: ErpLookup) -> Found:
    """The currency printed, unless a sign or code of another currency is printed too; or
    else the matched vendor's, when it is also the currency of the vendor's PO read on the
    invoice and the invoice prints no currency sign or ISO 4217 code anywhere."""
    printed = reading.fields["currency"]
    po = reading.fields["po_number"]
    order = lookup.purchase_order(po.value or "") if _read(po) else None
    if order is not None and (vendor is None or order.vendor_id != vendor.id):
        order = None
    if _read(printed):
        # A code inside a run from the vendor's PO line descriptions is part of an item
        # ("12 AWG"), by claim 4's test in the totals guard.
        orders = lookup.purchase_orders(vendor.id) if vendor else []
        records = [_bare_words(line.description) for o in orders for line in o.lines]
        own = OWN_MARKS.get(printed.value or "", set())
        others = sorted({mark for mark in _currency_marks(text, records) if mark not in own})
        if others:
            return Found(None, Level.NOT_FOUND, MIXED_CURRENCY_RULE, ", ".join(others))
        return printed
    if vendor is None or order is None or _currency_marks(text):
        return printed
    if order.currency != vendor.currency:
        return printed
    return Found(vendor.currency, Level.READ, VENDOR_CURRENCY_RULE)


def _currency_marks(text: list[str], records: list[list[str]] | None = None) -> list[str]:
    """Every currency sign, every "$" with letters right before it ("C$", "HK$"), which
    names another dollar, and every ISO 4217 code standing apart from other letters ("CHF",
    "chf", "550CHF", "USD550"), in the text, codes returned in capitals. A code not in capitals
    that is also an English word (WORD_CODES) counts only in context. A code in a word that is
    part of a run of two or more words adjacent in one of the records is passed over."""
    marks = []
    for line in text:
        marks += [char for char in line if unicodedata.category(char) == "Sc"]
        marks += re.findall(r"[A-Za-z]+\$", line)
        tokens = [token for token in line.split() if _bare(token)]
        words = [_bare(token) for token in tokens]
        runs: set[int] | None = None
        for at, token in enumerate(tokens):
            codes = []
            for code in re.findall(r"(?<![A-Za-z])[A-Za-z]{3}(?![A-Za-z])", token):
                if code.upper() not in ISO_4217:
                    continue
                if not code.isupper() and code.upper() in WORD_CODES:
                    runs = _beside_runs(line) if runs is None else runs
                    if not (_by_money(tokens, at, code) or at in runs or _cued(words, at)):
                        continue
                codes.append(code.upper())
            if codes and not (records and _in_run(words, at, records)):
                marks += codes
    return marks


# ISO 4217 codes that are also common English words or first names ("all", "try", "top",
# "Bob"). Written in capitals they count anywhere, like every code; otherwise only touching
# or next to money, or right after "currency" or "amounts in", since "Available in all
# sizes" names no currency.
WORD_CODES = frozenset("ALL BOB COP CUP GEL LAK MAD MOP NAD PEN RON RUB SOS TND TOP TRY".split())
_MONEY = re.compile(r"([A-Za-z]{0,3})(\W?)(\d[\d.,']*)?(\W?)([A-Za-z]{0,3})")


def _by_money(tokens: list[str], at: int, code: str) -> bool:
    """Whether the code touches money in its own token ("550.00try") or the token before or
    after it is money ("Total all 550.00", "550.00 try")."""
    beside = [tokens[other] for other in (at - 1, at + 1) if 0 <= other < len(tokens)]
    return any(_is_money(text) for text in [tokens[at].replace(code, "", 1), *beside])


@dataclass
class _Piece:
    text: str


def _beside_runs(line: str) -> set[int]:
    """Indices, among the line's tokens, of those right before or after money as the reader
    finds it, so an amount grouped with spaces ("Total try 1 000,00") or a sign apart from
    its amount ("Total try $ 1000") is one run. A piece with no letter, digit or currency
    sign, such as "|", is passed over."""
    pieces = [
        _Piece(piece)
        for piece in line.split()
        if _bare(piece) or any(unicodedata.category(char) == "Sc" for char in piece)
    ]
    token_at: dict[int, int] = {}
    for rank, piece in enumerate(pieces):
        if _bare(piece.text):
            token_at[rank] = len(token_at)
    rank_of = {id(piece): rank for rank, piece in enumerate(pieces)}
    beside: set[int] = set()
    for _, run in money_runs([pieces]):
        for rank in (rank_of[id(run[0])] - 1, rank_of[id(run[-1])] + 1):
            if rank in token_at:
                beside.add(token_at[rank])
    return beside


def _cued(words: list[str], at: int) -> bool:
    """Whether the code follows "currency" ("Currency: try") or "amounts in" ("All amounts in
    try"). "in" alone is no cue: "Available in all sizes" names no currency."""
    return words[at - 1 : at] == ["currency"] or words[max(at - 2, 0) : at] == ["amounts", "in"]


def _is_money(token: str) -> bool:
    """Whether a token is money, punctuation around it aside: an amount with cents, a currency
    sign or a code ("550.00", "$550", "1.000,00", "USD550"), or a sign printed apart from its
    amount (the "HK$" of "HK$ 1,000.00"). A count or a year ("3", "2026") is not."""
    kept = [at for at, char in enumerate(token) if not unicodedata.category(char).startswith("P")]
    match = _MONEY.fullmatch(token[kept[0] : kept[-1] + 1] if kept else "")
    if match is None:
        return False
    before, lead, number, trail, after = match.groups()
    if any(mark and unicodedata.category(mark) != "Sc" for mark in (lead, trail)):
        return False
    if number is None:
        return bool(lead or trail)
    coded = any(letters.upper() in ISO_4217 for letters in (before, after) if letters)
    return bool(lead or trail) or coded or re.search(r"[.,]\d{2}$", number) is not None


def _in_run(words: list[str], at: int, records: list[list[str]]) -> bool:
    """Whether words[at] is in a run of two or more words that also stand next to each other
    in one record."""
    for record in records:
        for start in range(at + 1):
            for offset in range(len(record)):
                length = 0
                while (
                    start + length < len(words)
                    and offset + length < len(record)
                    and words[start + length] == record[offset + length]
                ):
                    length += 1
                if length >= 2 and start <= at < start + length:
                    return True
    return False


def _bare(token: str) -> str:
    return re.sub(r"^\W+|\W+$", "", token.lower())


def _bare_words(text: str) -> list[str]:
    return [word for word in map(_bare, text.split()) if word]


def _missing(name: str, found: Found) -> str | None:
    """A required field's name when it is not read, with the reason when another currency
    is printed too."""
    if _read(found):
        return None
    if found.rule == MIXED_CURRENCY_RULE:
        return f"{name} ({found.rule}: {found.text})"
    return name


def normalize_number(number: str) -> str:
    """The duplicate control's normal form: case, spaces, dashes and leading zeros ignored, so
    "INV-001042" and "inv 1042" are one number."""
    compact = re.sub(r"[\s\-]", "", number.upper())
    return re.sub(r"(?<!\d)0+(?=\d)", "", compact)


class _Run:
    def __init__(self) -> None:
        self.results: list[Result] = []

    def ok(self, control: int, detail: str = "") -> None:
        self.results.append(Result(control, CONTROLS[control], "pass", None, detail))

    def fail(self, control: int, code: str, detail: str) -> None:
        self.results.append(Result(control, CONTROLS[control], "fail", code, detail))

    def skip(self, control: int, detail: str) -> None:
        self.results.append(Result(control, CONTROLS[control], "not run", None, detail))


def _rows(reading: Reading, matches: list[LineMatch]) -> list[MatchRow]:
    return [
        MatchRow(
            index,
            m.po_line.line if m.po_line else None,
            m.by,
            item["quantity"].value,
            item["unit_price"].value,
            f"{m.po_line.unit_price:.2f}" if m.po_line else None,
        )
        for index, (item, m) in enumerate(zip(reading.lines, matches, strict=True), start=1)
    ]


def _price(run: _Run, rows: list[MatchRow], matches: list[LineMatch], policy: Policy) -> None:
    """Control 10: within the tolerance either way, and at most the excess above the PO price
    for the whole line, both inclusive."""
    over = []
    for row, m in zip(rows, matches, strict=True):
        if m.po_line is None or row.unit_price is None or row.quantity is None:
            continue
        price, wanted = Decimal(row.unit_price), m.po_line.unit_price
        excess = (price - wanted) * Decimal(row.quantity)
        row.variance = f"{(price - wanted) / wanted * 100:.1f}%" if wanted else None
        row.excess = f"{excess:.2f}"
        if (
            abs(price - wanted) > wanted * policy.price_tolerance
            or excess > policy.price_line_excess
        ):
            over.append(
                f"line {row.line}: unit price {price} vs PO {wanted}: {row.variance}, "
                f"{row.excess} over on the line; limits {policy.price_tolerance * 100:.0f}% "
                f"and {policy.price_line_excess}"
            )
    if over:
        run.fail(10, "price_variance", "; ".join(over))
    else:
        run.ok(10)


def _quantity(
    run: _Run,
    rows: list[MatchRow],
    matches: list[LineMatch],
    order: PurchaseOrder,
    lookup: ErpLookup,
) -> None:
    """Control 11: every invoice line billing one PO line counts together against what is
    open to bill on it. Counted goods get no tolerance."""
    billed: dict[int, Decimal] = defaultdict(Decimal)
    for row, m in zip(rows, matches, strict=True):
        if m.po_line is not None and row.quantity is not None:
            billed[m.po_line.line] += Decimal(row.quantity)
    over = []
    for line, quantity in sorted(billed.items()):
        open_to_bill = lookup.open_to_bill(order.number, line)
        for row in rows:
            if row.po_line == line:
                row.open_to_bill = open_to_bill
        if quantity > open_to_bill:
            over.append(f"PO line {line}: {quantity} billed, {open_to_bill} open to bill")
    if over:
        run.fail(11, "qty_exceeds_received", "; ".join(over))
    else:
        run.ok(11)


def _bill(
    reading: Reading,
    fields: dict[str, Found],
    vendor: Vendor,
    order: PurchaseOrder,
    rows: list[MatchRow],
    invoice_date: date,
) -> dict[str, Any]:
    due = _date(fields["due_date"]) or invoice_date + timedelta(days=vendor.net_days)
    return {
        "vendor_id": vendor.id,
        "vendor_name": fields["vendor_name"].value,
        "invoice_number": fields["invoice_number"].value,
        "invoice_date": invoice_date.isoformat(),
        "due_date": due.isoformat(),
        "due_date_from_terms": _date(fields["due_date"]) is None,
        "currency": fields["currency"].value,
        "currency_from_record": fields["currency"].rule == VENDOR_CURRENCY_RULE,
        "po": order.number,
        "lines": [
            {
                "po_line": row.po_line,
                "sku": item["sku"].value,
                "description": item["description"].value,
                "quantity": item["quantity"].value,
                "unit_price": item["unit_price"].value,
                "amount": item["amount"].value,
            }
            for row, item in zip(rows, reading.lines, strict=True)
        ],
        "subtotal": fields["subtotal"].value,
        "tax": fields["tax"].value or "0.00",
        "shipping": fields["shipping"].value or "0.00",
        "total": fields["total"].value,
    }


def _read(found: Found) -> bool:
    return found.value is not None and found.level in (Level.READ, Level.CHECKED)


def _amount(found: Found) -> Decimal | None:
    return Decimal(found.value) if found.value is not None else None


def _date(found: Found) -> date | None:
    return date.fromisoformat(found.value) if _read(found) and found.value else None


def _compact(text: str) -> str:
    return re.sub(r"[\s\-]", "", text).upper()


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def policy_json(path: Path = POLICY) -> dict[str, Any]:
    """The policy as written, for the eval report, so a changed tolerance shows in a diff."""
    return json.loads(path.read_text())
