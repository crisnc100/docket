"""Reads a vendor invoice's fields and line items from glyph positions, with rules only.

One reader serves every layout. Header fields are found by their labels, line items by a
table header row, and the vendor's record (when the tax id or name finds it) settles the
number and date formats. Without a label, the invoice number may come from the document's
title and the subtotal from its place among the totals. Each value carries a level:

- checked: read by a rule and confirmed by arithmetic or by the ERP's records;
- read: found by its label, by its place in the item table, or beside the title;
- suggested: found by its pattern or its place among the totals alone, with no label;
- not_found.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from dataclasses import field as dataclass_field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from itertools import permutations
from pathlib import Path
from typing import Any, Protocol

from docket.invoices.erp_data import Buyer, ErpData, PurchaseOrder, Vendor
from docket.invoices.glyphs import Line, TextLayer, Word, lines, normalize, read_glyphs

# A page with fewer visible characters than this has no text layer (plan, "Scans").
MIN_TEXT_CHARS = 20
# Words further apart than this many font sizes belong to different phrases (cells).
PHRASE_GAP = 0.8
CENT = Decimal("0.01")

LABELS: dict[str, list[str]] = {
    "invoice_number": [
        "invoice no.",
        "invoice no",
        "invoice #",
        "invoice number",
        "invoice num",
        "inv. number",
        "inv. no.",
        "inv #",
        "bill no.",
        "bill #",
        "bill number",
    ],
    "invoice_date": ["invoice date", "date", "bill date", "date of issue", "issue date", "dated"],
    "due_date": [
        "due date",
        "due",
        "payment due",
        "due by",
        "payment due date",
        "date due",
        "pay by",
    ],
    "po_number": [
        "po number",
        "po #",
        "po no.",
        "po",
        "p.o.",
        "p.o. number",
        "p.o. #",
        "purchase order",
        "purchase order no.",
        "your order",
        "your po",
        "customer po",
        "order no.",
    ],
    "tax_id": [
        "tax id",
        "ein",
        "fed tax id",
        "federal tax id",
        "federal ein",
        "tin",
        "vat id",
        "vat no.",
        "vat number",
        "vat reg. no.",
    ],
    "subtotal": ["subtotal", "sub-total", "sub total", "net amount", "net total"],
    "tax": ["tax", "sales tax", "vat"],
    "shipping": [
        "shipping",
        "freight",
        "delivery",
        "shipping & handling",
        "shipping and handling",
        "s&h",
    ],
    "total": [
        "total",
        "total due",
        "amount due",
        "balance due",
        "invoice total",
        "grand total",
        "total amount due",
        "please pay this amount",
    ],
    "bank_account": [
        "account",
        "account no.",
        "account number",
        "bank account",
        "acct",
        "acct.",
        "iban",
    ],
    "remit_to": ["remit to", "remit payment to", "please remit to"],
}

COLUMN_TITLES: dict[str, list[str]] = {
    "sku": [
        "item",
        "sku",
        "code",
        "item code",
        "item #",
        "item no.",
        "cat. no.",
        "catalog no.",
        "part no.",
        "part #",
        "part number",
        "product code",
    ],
    "description": ["description", "item description", "details", "product", "service"],
    "quantity": ["qty", "qty.", "quantity", "units"],
    # A bare "unit" ranks below every other unit-price title (_table_header), so it is the
    # unit price only when the row has no other: beside "Price" or "Unit Price" it is a unit
    # of measure or a pack size, a column of its own. The list stops growing here; titles
    # outside it end as fields_missing (plan, "Labels the reader does not know").
    "unit_price": ["unit price", "price", "rate", "unit cost", "price each", "each", "unit"],
    "amount": [
        "amount",
        "total",
        "line total",
        "ext. price",
        "extended",
        "extension",
        "line amount",
    ],
}
REQUIRED_COLUMNS = ("description", "quantity", "unit_price", "amount")
NUMERIC_COLUMNS = ("quantity", "unit_price", "amount")

# A phrase holding one of these words is a document title ("Service Invoice", "Invoice
# CFS-10846", "Factuur"), never the vendor's name.
TITLE_WORDS = {"invoice", "factuur", "rechnung", "bill", "statement"}
REMIT_STOPS = re.compile(r"@|www\.|https?:|\b(phone|tel|fax|email)\b|bill to|ship to|sold to", re.I)

MONTHS = {
    name: index
    for index, names in enumerate(
        [
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ],
        start=1,
    )
    for name in names
}


class Level(StrEnum):
    CHECKED = "checked"
    READ = "read"
    SUGGESTED = "suggested"
    NOT_FOUND = "not_found"


Box = tuple[float, float, float, float]


@dataclass
class Found:
    value: str | None
    level: Level
    rule: str
    text: str | None = None
    page: int | None = None
    box: Box | None = None

    @classmethod
    def missing(cls, rule: str = "no label found") -> "Found":
        return cls(None, Level.NOT_FOUND, rule)


@dataclass
class PageStatus:
    page: int
    status: str  # "text", "no_text_layer" or "unreadable_text"
    reason: str | None = None


@dataclass
class Reading:
    pages: list[PageStatus]
    vendor_id: str | None
    fields: dict[str, Found]
    lines: list[dict[str, Found]] = dataclass_field(default_factory=list)
    # Control 4 holds an invoice that talks about payment details while no account was read,
    # and compares every account read, not only the first.
    bank_wording: list[str] = dataclass_field(default_factory=list)
    bank_accounts: list[Found] = dataclass_field(default_factory=list)
    # Words holding a digit, outside the item table, that no claim explains (_unclaimed). While
    # any is left the total is not checked: it may be the real balance, or money the reader
    # cannot see as money ("550", "CHF 550", "550,-").
    unclaimed: list[Found] = dataclass_field(default_factory=list)

    @property
    def status(self) -> str:
        """unreadable_text wins over no_text_layer: it names a specific trigger."""
        statuses = {page.status for page in self.pages}
        if not self.pages or "unreadable_text" in statuses:
            return "unreadable_text"
        if "no_text_layer" in statuses:
            return "no_text_layer"
        return "text"

    def to_json(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "pages": [asdict(page) for page in self.pages],
            "vendor_id": self.vendor_id,
            "fields": {name: _found_json(found) for name, found in self.fields.items()},
            "lines": [
                {name: _found_json(found) for name, found in line.items()} for line in self.lines
            ],
            "bank": {
                "wording": self.bank_wording,
                "accounts": [_found_json(found) for found in self.bank_accounts],
            },
            "unclaimed": [_found_json(found) for found in self.unclaimed],
        }


def _found_json(found: Found) -> dict[str, Any]:
    data = asdict(found)
    data["box"] = [round(value, 2) for value in found.box] if found.box else None
    return data


# Phrases: the words of a line, split into cells at wide gaps.


def _phrases(line: Line) -> list[list[Word]]:
    phrases: list[list[Word]] = []
    for word in line.words:
        size = word.glyphs[0].size
        if phrases and word.x0 - phrases[-1][-1].x1 <= PHRASE_GAP * size:
            phrases[-1].append(word)
        else:
            phrases.append([word])
    return phrases


def _text(words: Sequence[Word]) -> str:
    return " ".join(word.text for word in words)


def _box(words: Iterable[Word]) -> Box:
    words = list(words)
    return (
        min(w.x0 for w in words),
        min(w.y0 for w in words),
        max(w.x1 for w in words),
        max(w.y1 for w in words),
    )


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().strip().rstrip(":")).strip()


# Value parsers. Each returns the value in its normal form, or None.

CURRENCY_MARK = r"[$€£]|USD|EUR"
_AMOUNT = re.compile(rf"^(?:{CURRENCY_MARK})?\s?(-?\(?)([\d.,' ]*\d)\)?\s?(?:{CURRENCY_MARK})?$")


def parse_amount(text: str) -> Decimal | None:
    """The last separator is the decimal point when exactly two digits follow it, so
    "1.234,56" and "1,234.56" both read 1234.56, whatever the locale."""
    match = _AMOUNT.match(text.strip())
    if not match:
        return None
    sign, digits = match.groups()
    digits = digits.replace(" ", "").replace("'", "")
    last = max(digits.rfind("."), digits.rfind(","))
    if last >= 0 and len(digits) - last - 1 == 2:
        whole, cents = digits[:last], digits[last + 1 :]
    else:
        whole, cents = digits, "00"
    if not re.fullmatch(r"\d{1,3}([.,]\d{3})*|\d+", whole):
        return None
    try:
        value = Decimal(re.sub(r"[.,]", "", whole) + "." + cents)
    except InvalidOperation:
        return None
    return -value if sign else value


def parse_quantity(text: str) -> Decimal | None:
    """Counted goods: thousands separators allowed, and a decimal part only when it is not
    a group of exactly three digits."""
    text = text.strip()
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+|\d+", text):
        return Decimal(re.sub(r"[.,]", "", text))
    if re.fullmatch(r"\d+[.,]\d{1,2}", text):
        return Decimal(text.replace(",", "."))
    return None


def parse_date(text: str, locale: str | None) -> tuple[date | None, bool]:
    """(date, ambiguous). A numeric date whose day and month could swap needs the vendor's
    locale; without it the date stays unresolved."""
    value, ambiguous, _ = _find_date(text, locale)
    return value, ambiguous


def _find_date(text: str, locale: str | None) -> tuple[date | None, bool, tuple[int, int] | None]:
    """parse_date, plus where in text the date was printed."""
    lead = len(text) - len(text.lstrip())
    text = text.strip().rstrip(".,")

    def span(match: re.Match[str]) -> tuple[int, int]:
        return lead + match.start(), lead + match.end()

    match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if match:
        return _safe_date(int(match[1]), int(match[2]), int(match[3])), False, span(match)
    match = re.search(r"\b([a-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})\b", text, re.I)
    if match and match[1].lower() in MONTHS:
        month = MONTHS[match[1].lower()]
        return _safe_date(int(match[3]), month, int(match[2])), False, span(match)
    match = re.search(r"\b(\d{1,2})[\s\-.]+([a-z]{3,9})\.?[\s\-.,]+(\d{4})\b", text, re.I)
    if match and match[2].lower() in MONTHS:
        month = MONTHS[match[2].lower()]
        return _safe_date(int(match[3]), month, int(match[1])), False, span(match)
    match = re.search(r"\b(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})\b", text)
    if match:
        first, second, year = int(match[1]), int(match[3]), int(match[4])
        if first > 12:
            return _safe_date(year, second, first), False, span(match)
        if second > 12:
            return _safe_date(year, first, second), False, span(match)
        if first == second:
            return _safe_date(year, first, second), False, span(match)
        if locale is None:
            return None, True, span(match)
        if locale == "en-US":
            return _safe_date(year, first, second), False, span(match)
        return _safe_date(year, second, first), False, span(match)
    return None, False, None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_id(text: str) -> str | None:
    """The first token, when it holds a digit: an ID that does not start the candidate
    ("Ref. order 4500012345") belongs to some other label."""
    for token in text.split():
        token = token.strip(",;:()")
        if not _has_content(token):
            continue
        if re.search(r"\d", token) and len(token) <= 30:
            return token
        return None
    return None


def _has_content(text: str) -> bool:
    return any(char.isalnum() for char in text)


def _parse_tax_id(text: str) -> str | None:
    text = text.strip(" ,;:")
    return text if re.search(r"\d", text) and len(text) <= 30 else None


# An IBAN, its groups spaced or not, or a run of at least six digits that single spaces or
# dashes may split. Whatever follows (a full stop, a comma, "BIC ...") is left behind.
_ACCOUNT = re.compile(
    r"^[\s:#.,]*(?P<account>[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?"
    r"|\d(?:[ -]?\d){5,33})(?![A-Za-z0-9/])"
)
BANK_WORDING = re.compile(r"\b(account|acct|a/c|iban|routing|ach|wire)\b", re.IGNORECASE)


def _span_box(words: Sequence[Word], start: int, end: int) -> Box:
    """The box of the glyphs behind characters start to end of _text(words), so a value
    read from part of a phrase is boxed without its neighbours."""
    glyphs = []
    offset = 0
    for index, word in enumerate(words):
        if index:
            offset += 1
        for glyph in word.glyphs:
            length = len(normalize(glyph.text))
            if offset < end and offset + length > start:
                glyphs.append(glyph)
            offset += length
    return (
        min(g.x0 for g in glyphs),
        min(g.y0 for g in glyphs),
        max(g.x1 for g in glyphs),
        max(g.y1 for g in glyphs),
    )


# Label matching.


@dataclass(frozen=True)
class _Label:
    field: str
    line: Line
    phrase: int  # index of the phrase holding the label
    start: int  # first word of the label within the phrase
    end: int  # word after the label within the phrase

    def words(self) -> list[Word]:
        return _phrases(self.line)[self.phrase][self.start : self.end]


_LABEL_WORDS = {
    field: sorted((tuple(_key(label).split()) for label in labels), key=len, reverse=True)
    for field, labels in LABELS.items()
}


def _match_labels(line: Line) -> list[_Label]:
    """Every label in the line, longest first, never two on the same words."""
    found = []
    for phrase_index, phrase in enumerate(_phrases(line)):
        keys = [_key(word.text) for word in phrase]
        position = 0
        while position < len(keys):
            best: tuple[int, str] | None = None
            for field, options in _LABEL_WORDS.items():
                for option in options:
                    if tuple(keys[position : position + len(option)]) == option and (
                        best is None or len(option) > best[0]
                    ):
                        best = (len(option), field)
            if best:
                found.append(_Label(best[1], line, phrase_index, position, position + best[0]))
                position += best[0]
            else:
                position += 1
    return found


def _is_label_only(words: Sequence[Word]) -> bool:
    keys = tuple(_key(word.text) for word in words)
    return any(keys == option for options in _LABEL_WORDS.values() for option in options)


def _is_label_start(words: Sequence[Word]) -> bool:
    keys = tuple(_key(word.text) for word in words)
    return any(
        keys[: len(option)] == option for options in _LABEL_WORDS.values() for option in options
    )


# The item table.


@dataclass
class _Table:
    columns: dict[str, tuple[float, float]]  # column -> header x0, x1
    size: float

    def ordered(self) -> list[str]:
        return sorted(self.columns, key=lambda name: self.columns[name][0])

    def cells(self, line: Line) -> dict[str, list[Word]]:
        """Splits a row once between each pair of neighbouring columns, at the widest gap
        that crosses the space between their titles; failing that, at the widest gap
        between the start of the left title and the end of the right one."""
        words = list(line.words)
        order = self.ordered()
        cuts: list[int] = []
        for left, right in zip(order, order[1:], strict=False):
            (left_x0, left_x1), (right_x0, right_x1) = self.columns[left], self.columns[right]
            crossing: tuple[float, int] | None = None
            within: tuple[float, int] | None = None
            for index in range(len(words) - 1):
                start, end = words[index].x1, words[index + 1].x0
                gap = end - start
                if start <= right_x0 and end >= left_x1 and (crossing is None or gap > crossing[0]):
                    crossing = (gap, index + 1)
                if start >= left_x0 and end <= right_x1 and (within is None or gap > within[0]):
                    within = (gap, index + 1)
            best = crossing or within
            if best is None:
                middle = (left_x1 + right_x0) / 2
                cut = sum(1 for word in words if (word.x0 + word.x1) / 2 < middle)
            else:
                cut = best[1]
            cuts.append(max(cut, cuts[-1] if cuts else 0))
        bounds = [0, *cuts, len(words)]
        return {name: words[bounds[i] : bounds[i + 1]] for i, name in enumerate(order)}

    def inside(self, line: Line) -> Line | None:
        """The line's words within the table's span, or None when it has none there."""
        margin = 3 * self.size
        left = min(x0 for x0, _ in self.columns.values()) - margin
        right = max(x1 for _, x1 in self.columns.values()) + margin
        words = tuple(word for word in line.words if word.x0 >= left and word.x1 <= right)
        if not words:
            return None
        return line if len(words) == len(line.words) else Line(line.page, line.baseline, words)

    def description_zone(self) -> tuple[float, float]:
        order = self.ordered()
        index = order.index("description")
        left = self.columns["description"][0] - self.size
        right = self.columns[order[index + 1]][0] if index + 1 < len(order) else float("inf")
        return left, right


def _header_titles(
    line: Line,
) -> tuple[
    dict[str, tuple[float, float]],
    list[tuple[str, tuple[float, float]]],
    list[tuple[float, float]],
]:
    """The known columns a header line names, its unknown phrases (key, span), and the spans
    of titles that lost their column to a better one."""
    options = sorted(
        (
            (tuple(_key(t).split()), column)
            for column, titles in COLUMN_TITLES.items()
            for t in titles
        ),
        key=lambda item: len(item[0]),
        reverse=True,
    )
    matches: list[tuple[str, int, tuple[float, float]]] = []
    unknown: list[tuple[str, tuple[float, float]]] = []
    # Titles never span two cells, so "Item" and "Description" side by side stay two columns.
    for phrase in _phrases(line):
        keys = [_key(word.text) for word in phrase]
        position = 0
        matched = False
        while position < len(keys):
            for words, column in options:
                if tuple(keys[position : position + len(words)]) == words:
                    span = phrase[position : position + len(words)]
                    rank = 0 if words == ("unit",) else len(words)
                    matches.append((column, rank, (span[0].x0, span[-1].x1)))
                    position += len(words)
                    matched = True
                    break
            else:
                position += 1
        if not matched:
            unknown.append((_key(_text(phrase)), (phrase[0].x0, phrase[-1].x1)))
    # The highest-ranked title for a column (the longest, with bare "unit" last) wins it; a
    # lower one is a column of its own. On a tie the first wins.
    found: dict[str, tuple[int, tuple[float, float]]] = {}
    beaten: list[tuple[float, float]] = []
    for column, length, span in matches:
        if column not in found:
            found[column] = (length, span)
        elif length > found[column][0]:
            beaten.append(found[column][1])
            found[column] = (length, span)
        else:
            beaten.append(span)
    return {column: span for column, (_, span) in found.items()}, unknown, beaten


def _table_header(line: Line, assignment: dict[str, str] | None = None) -> _Table | None:
    """The table a header line describes. An assignment gives missing columns to unknown
    titles by their text, as worked out by _by_elimination."""
    columns, unknown, beaten = _header_titles(line)
    for column, title in (assignment or {}).items():
        spans = [span for key, span in unknown if key == title]
        if not spans:
            return None
        columns[column] = spans[0]
        unknown = [(key, span) for key, span in unknown if span != spans[0]]
    if not all(column in columns for column in REQUIRED_COLUMNS):
        return None
    # A title the reader does not know, between known ones, is a column whose cells are
    # cut around and ignored (a unit of measure, a line number). One outside the known
    # titles is not a column.
    first = min(x0 for x0, _ in columns.values())
    last = max(x1 for _, x1 in columns.values())
    spans = [span for _, span in unknown] + beaten
    inner = sorted(span for span in spans if span[0] > first and span[1] < last)
    for index, span in enumerate(inner, start=1):
        columns[f"unnamed_{index}"] = span
    return _Table(columns, line.words[0].glyphs[0].size)


@dataclass
class _Row:
    cells: dict[str, list[Word]]
    description: list[Word]


def _read_table(
    page_lines: dict[int, list[Line]], assignment: dict[str, str] | None = None
) -> tuple[list[_Row], set[int]]:
    """Rows of the item table across pages, and the ids of the words the table used.

    Only words inside the table's span count, so a side column of invoice details next to
    the table neither ends it nor joins its rows. A line with only a description is held
    until the next row is known, then given to the row the spacing puts it with, or to
    neither (_settle).
    """
    rows: list[_Row] = []
    used: set[int] = set()
    table: _Table | None = None
    still_open = False
    # Lines held when a page ended, and the line they hang from. They may end the last row
    # or begin the next page's first, so they join neither when the table goes on to read a
    # row on the next page, and continue the last row when it does not.
    carried: list[Line] = []
    carried_hang: Line | None = None
    for page in sorted(page_lines):
        found_header = False
        previous: Line | None = None
        # The line held lines hang from: this page's header, then the last row's numbers.
        hang: Line | None = None
        anchor: Line | None = None
        pending: list[Line] = []
        for whole in page_lines[page]:
            header = _table_header(whole, assignment)
            if header:
                if table is not None:
                    _give(rows, pending, used, hang, table.size)
                pending = []
                table, found_header, still_open = header, True, True
                line = table.inside(whole) or whole
                used.update(id(word) for word in line.words)
                previous, hang, anchor = line, line, None
                continue
            if table is None or not still_open:
                continue
            line = table.inside(whole)
            if line is None or (not found_header and not rows):
                continue
            # A rule drawn with characters ("-----", "=====") neither ends the table nor
            # joins a row. Only a line with no letter or digit at all is passed over.
            if not any(char.isalnum() for char in line.text):
                continue
            row = _row(table, line)
            if row:
                before, above = _settle(anchor, pending, line, table.size, first=not rows)
                _give(rows, before, used, hang, table.size)
                row.description[:0] = [word for held in above for word in held.words]
                # Held lines sit between rows, so they are the table's even when they join
                # neither row.
                used.update(id(word) for held in [*carried, *pending] for word in held.words)
                carried = []
                rows.append(row)
                used.update(id(word) for word in line.words)
                pending, previous, hang, anchor = [], line, line, line
                found_header = True
                continue
            if previous is not None and _continues(table, line, previous):
                pending.append(line)
                previous = line
                continue
            _give(rows, pending, used, hang, table.size)
            pending = []
            if found_header:
                still_open = False
        if table is None:
            continue
        _give(rows, carried, used, carried_hang, table.size)
        carried, carried_hang = _tail(pending, hang, table.size), hang
    if table is not None:
        _give(rows, carried, used, carried_hang, table.size)
    return rows, used


# How much wider (in font sizes) the gap between two rows must be than the gaps between
# the lines inside one before it counts as the border. The seed invoices set lines inside a
# row 14.5 pt apart and rows 16 pt apart, at 10 pt.
ROW_GAP_MARGIN = 0.05


def _settle(
    anchor: Line | None, pending: list[Line], line: Line, size: float, first: bool
) -> tuple[list[Line], list[Line]]:
    """The description lines held between the previous row's numbers (anchor) and this
    row's numbers (line), split into those that end the previous row and those that begin
    this one. Rows are set further apart than the lines inside one, even if only by a point,
    so a gap wider than every other one is the border between the two rows. When no gap
    stands out, or no row comes before on this page, nothing shows where one row ends, so the
    lines join neither: a row then misses part of its description rather than taking another
    item's. Lines before the table's first row can only begin it."""
    if not pending:
        return [], []
    if first:
        return [], pending
    if anchor is None:
        return [], []
    run = [anchor, *pending, line]
    gaps = [upper.baseline - lower.baseline for upper, lower in zip(run[:-1], run[1:], strict=True)]
    border = gaps.index(max(gaps))
    others = gaps[:border] + gaps[border + 1 :]
    if gaps[border] - max(others) > ROW_GAP_MARGIN * size:
        return pending[:border], pending[border:]
    return [], []


def _give(
    rows: list[_Row], held: list[Line], used: set[int], hang: Line | None, size: float
) -> None:
    """Held description lines that continue the last row (_tail)."""
    if not rows:
        return
    for line in _tail(held, hang, size):
        rows[-1].description.extend(line.words)
        used.update(id(word) for word in line.words)


def _tail(held: list[Line], hang: Line | None, size: float) -> list[Line]:
    """The held lines that can continue the row above, each within 2.2 sizes of the line
    above it; from the first one further down, they are not part of the table."""
    tail: list[Line] = []
    above = hang
    for line in held:
        if above is None or above.baseline - line.baseline > 2.2 * size:
            break
        tail.append(line)
        above = line
    return tail


def _find_table(page_lines: dict[int, list[Line]]) -> tuple[list[_Row], set[int]]:
    """The item table: by its known titles, or else by elimination."""
    rows, used = _read_table(page_lines)
    if rows:
        return rows, used
    for page in sorted(page_lines):
        for line in page_lines[page]:
            found = _by_elimination(line, page_lines)
            if found is not None:
                return found
    return [], set()


def _by_elimination(
    line: Line, page_lines: dict[int, list[Line]]
) -> tuple[list[_Row], set[int]] | None:
    """A header missing one or two of the four columns, read by giving the missing ones to
    the line's unknown titles. An assignment is kept only when it reads rows and quantity x
    unit price = amount on every one, and only when exactly one assignment does; with both
    quantity and unit price unknown, the arithmetic cannot tell them apart, so none is
    tried."""
    columns, unknown, _ = _header_titles(line)
    missing = [column for column in REQUIRED_COLUMNS if column not in columns]
    if not missing or len(missing) > 2 or {"quantity", "unit_price"} <= set(missing):
        return None
    titles = list(dict.fromkeys(key for key, _ in unknown))
    passing = []
    for chosen in permutations(titles, len(missing)):
        rows, used = _read_table(page_lines, dict(zip(missing, chosen, strict=True)))
        if rows and all(_adds_up(row) for row in rows):
            passing.append((rows, used))
    return passing[0] if len(passing) == 1 else None


def _adds_up(row: _Row) -> bool:
    quantity = parse_quantity(_text(row.cells["quantity"]))
    price = parse_amount(_text(row.cells["unit_price"]))
    amount = parse_amount(_text(row.cells["amount"]))
    if quantity is None or price is None or amount is None:
        return False
    return _cents(quantity * price) == amount


def _row(table: _Table, line: Line) -> _Row | None:
    cells = table.cells(line)
    if not cells["description"]:
        return None
    for column in NUMERIC_COLUMNS:
        text = _text(cells[column])
        parse = parse_quantity if column == "quantity" else parse_amount
        if not cells[column] or parse(text) is None:
            return None
    return _Row(cells, list(cells["description"]))


def _continues(table: _Table, line: Line, previous: Line) -> bool:
    """A line with only a description, close enough to be held: as far below the last line
    as rows are set apart, since it may begin the next row."""
    size = table.size
    if previous.baseline - line.baseline > 3.2 * size:
        return False
    left, right = table.description_zone()
    return all(word.x0 >= left and word.x1 <= right for word in line.words)


# Header fields.


def _value_candidates(label: _Label, lines_by_page: dict[int, list[Line]]) -> list[list[Word]]:
    """Where a label's value may sit, in the order to try: after the label on its own line,
    then below it. In a row of labels with nothing between them, the values sit below, and
    whatever lies to the right belongs to another block."""
    phrases = _phrases(label.line)
    candidates: list[list[Word]] = []
    rest = phrases[label.phrase][label.end :]
    if rest:
        candidates.append(rest)
    right: list[list[Word]] = []
    for phrase in phrases[label.phrase + 1 :]:
        if _is_label_start(phrase):
            break
        right.append(phrase)
    label_row = sum(1 for phrase in phrases if _is_label_only(phrase)) >= 2
    below: list[list[Word]] = []
    words = label.words()
    x0, x1 = words[0].x0, words[-1].x1
    size = words[0].glyphs[0].size
    page_lines = lines_by_page[label.line.page]
    index = page_lines.index(label.line)
    for line_below in page_lines[index + 1 : index + 4]:
        if label.line.baseline - line_below.baseline > 3.2 * size:
            break
        under = [p for p in _phrases(line_below) if p[0].x0 < x1 + size and p[-1].x1 > x0 - size]
        if not under:
            continue
        # Another label under this one starts a field of its own, and what lies below it is
        # that field's value, not this one's.
        if _is_label_start(under[0]):
            break
        below.append(under[0])
    return candidates + (below + right if label_row else right + below)


def _read_field(
    field: str,
    labels: list[_Label],
    lines_by_page: dict[int, list[Line]],
    parse,
) -> Found:
    for label in labels:
        if label.field != field:
            continue
        for words in _value_candidates(label, lines_by_page):
            text = _text(words)
            value = parse(text)
            if value is not None:
                return Found(
                    str(value),
                    Level.READ,
                    f"label '{_text(label.words())}'",
                    text,
                    label.line.page,
                    _box(words),
                )
    return Found.missing()


def _read_amount(name: str, labels: list[_Label], lines_by_page: dict[int, list[Line]]) -> Found:
    """A totals amount: its label must start its cell, so "Shipping label" in a description
    is not one, and the last such label wins, so a "Total" column title above the totals
    block is passed over."""
    starting = [label for label in labels if label.field == name and label.start == 0]
    return _read_field(name, list(reversed(starting)), lines_by_page, _amount_text)


def _read_bank(
    labels: list[_Label], lines_by_page: dict[int, list[Line]]
) -> tuple[Found, list[Found]]:
    """The first account read, and every distinct account read after any bank label."""
    accounts: list[Found] = []
    for label in labels:
        if label.field != "bank_account":
            continue
        for words in _value_candidates(label, lines_by_page) + _next_line_start(
            label, lines_by_page
        ):
            match = _ACCOUNT.match(_text(words))
            if match is None:
                continue
            value = re.sub(r"[ -]", "", match["account"])
            if value not in {found.value for found in accounts}:
                rule = f"label '{_text(label.words())}'"
                box = _span_box(words, match.start("account"), match.end("account"))
                accounts.append(
                    Found(value, Level.READ, rule, match["account"], label.line.page, box)
                )
            break
    return (accounts[0] if accounts else Found.missing()), accounts


def _bank_wording(all_lines: list[Line], rows: list[_Row]) -> list[str]:
    """Bank words anywhere but in a read item row's cells, where "wire" is a product. A note
    joined to the last row's description ("Wire payment to ...") still counts."""
    in_rows = {id(word) for row in rows for cell in row.cells.values() for word in cell}
    found = set()
    for line in all_lines:
        text = " ".join(word.text for word in line.words if id(word) not in in_rows)
        found.update(match.lower() for match in BANK_WORDING.findall(text))
    return sorted(found)


def _next_line_start(label: _Label, lines_by_page: dict[int, list[Line]]) -> list[list[Word]]:
    """A label that ends its line may have its value wrapped to the start of the next."""
    if label.words()[-1] is not label.line.words[-1]:
        return []
    page_lines = lines_by_page[label.line.page]
    index = page_lines.index(label.line)
    size = label.words()[0].glyphs[0].size
    if (
        index + 1 < len(page_lines)
        and label.line.baseline - page_lines[index + 1].baseline <= 2.5 * size
    ):
        return [_phrases(page_lines[index + 1])[0]]
    return []


def _vendor_name(lines_by_page: dict[int, list[Line]]) -> tuple[Found, list[Word] | None]:
    first = lines_by_page.get(min(lines_by_page)) if lines_by_page else None
    if not first:
        return Found.missing(), None
    top = max(word.y1 for line in first for word in line.words)
    best: tuple[float, float, list[Word]] | None = None
    for line in first:
        if line.baseline < top - 160:
            break
        for phrase in _phrases(line):
            if _is_title(phrase) or _is_label_start(phrase):
                continue
            if not re.search(r"[A-Za-z]{2}", _text(phrase)):
                continue
            size = max(glyph.size for word in phrase for glyph in word.glyphs)
            if best is None or size > best[0] + 0.1:
                best = (size, line.baseline, phrase)
    if best is None:
        return Found.missing(), None
    phrase = best[2]
    text = _text(phrase)
    return Found(
        text, Level.READ, "largest heading at the top of page 1", text, phrase[0].page, _box(phrase)
    ), phrase


def _is_title(phrase: Sequence[Word]) -> bool:
    return any(word.text.lower().strip(".,:;()") in TITLE_WORDS for word in phrase)


_ID_SHAPED = re.compile(r"(?=.*\d)[A-Za-z0-9][A-Za-z0-9\-/._]{3,29}")
_DATE_SHAPED = re.compile(r"\d{1,4}[/.\-]\d{1,2}([/.\-]\d{1,4})?")


def _id_token(words: Sequence[Word]) -> Found | None:
    """A lone token that looks like a document number: four or more characters with a
    digit, and not a date or an amount."""
    if len(words) != 1:
        return None
    token = words[0].text.strip(",;:()").lstrip("#")
    if not _ID_SHAPED.fullmatch(token) or _DATE_SHAPED.fullmatch(token):
        return None
    if re.fullmatch(r"[\d.,]+", token) and re.search(r"[.,]\d{2}$", token):
        return None
    return Found(token, Level.READ, "", token, words[0].page, _box(words))


def _title_number(lines_by_page: dict[int, list[Line]]) -> Found:
    """The invoice number printed with the document title, tried after every label: an
    ID-shaped token after the title on its line ("Invoice CFS-10846", "PARTS INVOICE
    TR-9642"), or the one token directly under the title. A title is a phrase of at most
    three words holding a title word, with nothing after it but that token, so a sentence
    or a label ("Bill to", "Invoice date") is not one."""
    first = lines_by_page[min(lines_by_page)] if lines_by_page else []
    for index, line in enumerate(first):
        phrases = _phrases(line)
        for at, phrase in enumerate(phrases):
            if len(phrase) > 3 or not _is_title(phrase):
                continue
            title_end = max(i for i, word in enumerate(phrase) if _is_title([word])) + 1
            rest = phrase[title_end:]
            if rest:
                found = _id_token(rest)
                if found is not None:
                    return replace(found, rule="the number on the title line")
                continue
            if at + 1 < len(phrases):
                found = _id_token(phrases[at + 1])
                if found is not None:
                    return replace(found, rule="the number on the title line")
            if index + 1 < len(first):
                size = phrase[0].glyphs[0].size
                below = first[index + 1]
                if line.baseline - below.baseline <= 2.2 * size:
                    under = [
                        p
                        for p in _phrases(below)
                        if p[0].x0 < phrase[-1].x1 + size and p[-1].x1 > phrase[0].x0 - size
                    ]
                    found = _id_token(under[0]) if len(under) == 1 else None
                    if found is not None:
                        return replace(found, rule="the number under the title")
    return Found.missing()


def _remit_to(
    labels: list[_Label], lines_by_page: dict[int, list[Line]], name: list[Word] | None
) -> Found:
    """An address always holds a street number or a postcode, so text with no digit (a
    sentence, a tagline, a contact name) is not one."""
    found = _remit_to_text(labels, lines_by_page, name)
    if found.value is not None and not any(char.isdigit() for char in found.value):
        return Found.missing("no digit in the remit-to text")
    return found


def _remit_to_text(
    labels: list[_Label], lines_by_page: dict[int, list[Line]], name: list[Word] | None
) -> Found:
    for label in labels:
        if label.field == "remit_to":
            candidates = _value_candidates(label, lines_by_page)
            if candidates:
                words = candidates[0]
                return Found(
                    _text(words),
                    Level.READ,
                    "label 'remit to'",
                    _text(words),
                    label.line.page,
                    _box(words),
                )
    if not name:
        return Found.missing()
    page_lines = lines_by_page[name[0].page]
    start = next(i for i, line in enumerate(page_lines) if name[0] in line.words)
    size = name[-1].glyphs[0].size
    left, right = name[0].x0, name[-1].x1
    baseline = page_lines[start].baseline
    picked: list[list[Word]] = []
    for line in page_lines[start + 1 :]:
        gap_limit = 2.2 * (size if not picked else picked[-1][0].glyphs[0].size)
        if baseline - line.baseline > gap_limit:
            break
        aligned = [
            p for p in _phrases(line) if abs(p[0].x0 - left) < 2 or abs(p[-1].x1 - right) < 2
        ]
        if not aligned:
            # A line of another block (the invoice details) can sit between address lines.
            continue
        phrase = aligned[0]
        if _is_label_start(phrase) or REMIT_STOPS.search(_text(phrase)):
            break
        picked.append(phrase)
        baseline = line.baseline
        if len(picked) == 3:
            break
    if not picked:
        return Found.missing("no address under the vendor name")
    words = [word for phrase in picked for word in phrase]
    text = " ".join(_text(phrase) for phrase in picked)
    return Found(text, Level.READ, "lines under the vendor name", text, name[0].page, _box(words))


def _currency(all_lines: list[Line], vendor: Vendor | None) -> Found:
    """The currency printed: a sign anywhere, a code as a word of its own, or a code on an
    amount in any of the forms the totals guard reads as money ("500.00EUR", "USD550")."""
    text = " ".join(line.text for line in all_lines)
    codes = {
        code
        for line in all_lines
        for _, words in _money_runs(line)
        for code in re.findall(r"USD|EUR", _text(words))
    }
    euro = "€" in text or re.search(r"\bEUR\b", text) or "EUR" in codes
    dollar = "$" in text or re.search(r"\bUSD\b", text) or "USD" in codes
    if euro and not dollar:
        return Found("EUR", Level.READ, "euro sign or EUR printed", "€")
    if dollar and not euro:
        return Found("USD", Level.READ, "dollar sign or USD printed", "$")
    if vendor and not (euro or dollar):
        return Found(vendor.currency, Level.SUGGESTED, "vendor record; no currency printed")
    return Found.missing(
        "no currency printed" if not (euro or dollar) else "both currencies printed"
    )


def _find_vendor(erp: ErpData | None, tax_id: str | None, name: str | None) -> Vendor | None:
    """The record that settles number and date formats. Tax id first, then the exact name
    or an alias; a close spelling is control 3's job, not the reader's."""
    if erp is None:
        return None
    if tax_id:
        wanted = re.sub(r"[\s\-.]", "", tax_id).upper()
        for vendor in erp.vendors:
            if re.sub(r"[\s\-.]", "", vendor.tax_id).upper() == wanted:
                return vendor
    if name:
        wanted = _name_key(name)
        for vendor in erp.vendors:
            if wanted in {
                _name_key(vendor.legal_name),
                *(_name_key(alias) for alias in vendor.aliases),
            }:
                return vendor
    return None


def _name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9&]+", " ", name.lower()).strip()


def _unused(all_lines: list[Line], used: set[int]) -> list[Line]:
    """The lines as they are without the table's words."""
    free = []
    for line in all_lines:
        words = tuple(word for word in line.words if id(word) not in used)
        if words:
            free.append(
                line if len(words) == len(line.words) else Line(line.page, line.baseline, words)
            )
    return free


def _suggest_date(free: list[Line], locale: str | None) -> Found:
    for line in free:
        for phrase in _phrases(line):
            text = _text(phrase)
            value, _, where = _find_date(text, locale)
            if value and where:
                # A date with no known label often shares its phrase with an unknown one
                # ("Rechnungsdatum 03.11.2026"); the box holds only the date.
                box = _span_box(phrase, *where)
                return Found(
                    value.isoformat(),
                    Level.SUGGESTED,
                    "a date with no label",
                    text,
                    line.page,
                    box,
                )
    return Found.missing()


def _suggest_po(free: list[Line], erp: ErpData | None, vendor: Vendor | None) -> Found:
    if erp is None or vendor is None:
        return Found.missing()
    numbers = {order.number for order in erp.purchase_orders if order.vendor_id == vendor.id}
    for line in free:
        for word in line.words:
            token = word.text.strip(",;:()")
            if token in numbers:
                return Found(
                    token,
                    Level.SUGGESTED,
                    "one of the vendor's PO numbers, with no label",
                    token,
                    line.page,
                    _box([word]),
                )
    return Found.missing()


def _cell(words: list[Word], value: str | None, rule: str) -> Found:
    if not words or value is None:
        return Found.missing("empty cell")
    return Found(value, Level.READ, rule, _text(words), words[0].page, _box(words))


def read_invoice(source: str | Path | bytes, erp: ErpData | None = None) -> Reading:
    layer = read_glyphs(source)
    return read_layer(layer, erp)


def read_layer(layer: TextLayer, erp: ErpData | None = None) -> Reading:
    statuses = []
    held = {item.page: item for item in layer.unreadable}
    chars: dict[int, int] = {}
    for glyph in layer.glyphs:
        if glyph.text.strip():
            chars[glyph.page] = chars.get(glyph.page, 0) + 1
    for page in range(1, layer.page_count + 1):
        if page in held:
            statuses.append(
                PageStatus(page, "unreadable_text", f"{held[page].trigger}: {held[page].detail}")
            )
        elif chars.get(page, 0) < MIN_TEXT_CHARS:
            statuses.append(PageStatus(page, "no_text_layer", f"{chars.get(page, 0)} characters"))
        else:
            statuses.append(PageStatus(page, "text"))
    if None in held:
        statuses.append(
            PageStatus(0, "unreadable_text", f"{held[None].trigger}: {held[None].detail}")
        )
    readable = {status.page for status in statuses if status.status == "text"}
    glyphs = [glyph for glyph in layer.glyphs if glyph.page in readable]
    all_lines = lines(glyphs)
    lines_by_page: dict[int, list[Line]] = {}
    for line in all_lines:
        lines_by_page.setdefault(line.page, []).append(line)

    rows, used = _find_table(lines_by_page)
    free = _unused(all_lines, used)
    lines_by_page = {}
    for line in free:
        lines_by_page.setdefault(line.page, []).append(line)
    labels = [label for line in free for label in _match_labels(line)]

    fields: dict[str, Found] = {}
    fields["vendor_name"], name_words = _vendor_name(lines_by_page)
    fields["tax_id"] = _read_field("tax_id", labels, lines_by_page, _parse_tax_id)
    vendor = _find_vendor(erp, fields["tax_id"].value, fields["vendor_name"].value)
    locale = vendor.locale if vendor else None
    fields["remit_to"] = _remit_to(labels, lines_by_page, name_words)
    fields["invoice_number"] = _read_field("invoice_number", labels, lines_by_page, _parse_id)
    if fields["invoice_number"].level == Level.NOT_FOUND:
        fields["invoice_number"] = _title_number(lines_by_page)
    for name in ("invoice_date", "due_date"):
        fields[name] = _read_date(name, labels, lines_by_page, locale)
    fields["po_number"] = _read_field("po_number", labels, lines_by_page, _parse_id)
    fields["currency"] = _currency(all_lines, vendor)
    for name in ("subtotal", "tax", "shipping", "total"):
        fields[name] = _read_amount(name, labels, lines_by_page)
    fields["bank_account"], bank_accounts = _read_bank(labels, lines_by_page)
    if fields["invoice_date"].level == Level.NOT_FOUND and fields["invoice_date"].text is None:
        fields["invoice_date"] = _suggest_date(free, locale)
    if fields["po_number"].level == Level.NOT_FOUND:
        fields["po_number"] = _suggest_po(free, erp, vendor)

    items = []
    for row in rows:
        quantity = parse_quantity(_text(row.cells["quantity"]))
        price = parse_amount(_text(row.cells["unit_price"]))
        amount = parse_amount(_text(row.cells["amount"]))
        item = {
            "sku": _cell(
                row.cells.get("sku", []), _text(row.cells.get("sku", [])) or None, "sku column"
            ),
            "description": _cell(row.description, _text(row.description), "description column"),
            "quantity": _cell(row.cells["quantity"], _plain(quantity), "quantity column"),
            "unit_price": _cell(row.cells["unit_price"], _money(price), "unit price column"),
            "amount": _cell(row.cells["amount"], _money(amount), "amount column"),
        }
        items.append(item)

    wording = _bank_wording(all_lines, rows)
    _place_totals(_totals_block(lines_by_page, rows, fields), fields, items, lines_by_page)
    orders = [o for o in erp.purchase_orders if vendor and o.vendor_id == vendor.id] if erp else []
    known = _Known(
        _record_words(vendor, erp.buyer if erp else None, orders),
        _vouched(orders),
        _bare(vendor.customer_number) if vendor and vendor.customer_number else None,
        _repeatable_number(fields["invoice_number"]),
        layer.page_count,
        locale,
        _compact(vendor.tax_id) if vendor else None,
    )
    # A PO number found with no label is left out of claim 1: only claim 5 explains its word,
    # and only when it is one of the vendor's PO numbers.
    values = [
        (name, found)
        for name, found in fields.items()
        if name != "po_number" or found.level != Level.SUGGESTED
    ]
    guarded: dict[int, list[Line]] = {}
    for line in _unused(all_lines, used - _below_last_row(rows, all_lines)):
        guarded.setdefault(line.page, []).append(line)
    reading = Reading(
        statuses,
        vendor.id if vendor else None,
        fields,
        items,
        wording,
        bank_accounts,
        _unclaimed(
            guarded,
            [*values, *(("bank_account", found) for found in bank_accounts)],
            fields["total"],
            known,
        ),
    )
    _check(reading, erp, vendor)
    return reading


# The totals block: the amount rows around the totals the labels found, and below the table.

TOTAL_FIELDS = ("subtotal", "tax", "shipping", "total")
BY_POSITION_SUBTOTAL = "the first amount in the totals block equal to the lines' sum"
BY_POSITION_TOTAL = "the last amount in the totals block equal to subtotal + tax + shipping"
# Values placed by position start at suggested and become checked through arithmetic only.
BY_POSITION = {BY_POSITION_SUBTOTAL, BY_POSITION_TOTAL}
LINE_ARITHMETIC = "quantity x unit price = amount"
SUBTOTAL_ARITHMETIC = "the lines add up to the subtotal"
TOTAL_ARITHMETIC = "subtotal + tax + shipping = total"
ARITHMETIC = (LINE_ARITHMETIC, SUBTOTAL_ARITHMETIC, TOTAL_ARITHMETIC)


@dataclass
class _AmountRow:
    line: Line
    amount: Decimal
    words: list[Word]


def _money_value(text: str) -> Decimal | None:
    """An amount printed as money: one parse_amount reads that has cents or a currency sign
    or code ("50.00", "$550", "550.00 USD", "EUR 920,00"). A bare whole number, such as an
    account number, a postcode or a page number, is not money."""
    text = text.strip(",;:").rstrip(".")
    match = _AMOUNT.match(text.strip())
    amount = parse_amount(text)
    if match is None or amount is None:
        return None
    cents = re.search(r"[.,]\d{2}$", match[2])
    return amount if cents or re.search(CURRENCY_MARK, text) else None


def _trailing_amount(line: Line) -> _AmountRow | None:
    """The money a line ends with ("Subtotal 500.00", "Amount payable 816.00 USD", "Please
    remit 1 500.00 USD", "Balance payable | USD | 550")."""
    runs = _money_runs(line)
    if not runs or runs[-1][1][-1] is not line.words[-1]:
        return None
    amount, words = runs[-1]
    return _AmountRow(line, amount, [word for word in words if not _is_currency_mark(word.text)])


# The most numbers one amount is printed in: "1 234 567.89" is three.
MAX_MONEY_UNITS = 6
_NUMBER_WORD = re.compile(rf"^(?:{CURRENCY_MARK})?[-(]?\d[\d.,']*\)?(?:{CURRENCY_MARK})?$")


def _money_runs(line: Line) -> list[tuple[Decimal, list[Word]]]:
    """The amounts a line prints as money, each with its words. Numbers next to each other
    in one phrase join into one amount when parse_amount reads them together, as it reads a
    number grouped with spaces ("1 500.00"); numbers in different cells stay apart. A sign or
    code belongs to the number beside it, in its own cell or not ("USD | 550"), and to the
    number after it when it sits between two ("18 € 88,50")."""
    return money_runs(_phrases(line))


class Texted(Protocol):
    @property
    def text(self) -> str: ...


def money_runs[T: Texted](phrases: Sequence[Sequence[T]]) -> list[tuple[Decimal, list[T]]]:
    """_money_runs over phrases of any pieces of text, so the controls, which see a page's
    lines as plain text, find money the way the reader does."""
    words = [word for phrase in phrases for word in phrase]
    phrase_of = {id(word): index for index, phrase in enumerate(phrases) for word in phrase}
    units: list[list[T]] = []
    index = 0
    while index < len(words):
        word = words[index]
        after = words[index + 1] if index + 1 < len(words) else None
        if _is_currency_mark(word.text):
            if after is not None and _is_number_word(after.text):
                units.append([word, after])
                index += 2
                continue
            units.append([word])
        elif _is_number_word(word.text):
            unit = [word]
            beyond = words[index + 2] if index + 2 < len(words) else None
            if (
                after is not None
                and _is_currency_mark(after.text)
                and (beyond is None or not _is_number_word(beyond.text))
            ):
                unit.append(after)
                index += 1
            units.append(unit)
        else:
            units.append([])
        index += 1
    runs: list[tuple[Decimal, list[T]]] = []
    start = 0
    while start < len(units):
        stop = start
        while (
            stop < min(len(units), start + MAX_MONEY_UNITS)
            and units[stop]
            and (
                stop == start or phrase_of[id(units[stop - 1][-1])] == phrase_of[id(units[stop][0])]
            )
        ):
            stop += 1
        for end in range(stop, start, -1):
            joined = [word for unit in units[start:end] for word in unit]
            amount = _money_value(" ".join(word.text for word in joined))
            if amount is not None:
                runs.append((amount, joined))
                start = end
                break
        else:
            start += 1
    return runs


def _is_number_word(text: str) -> bool:
    return _NUMBER_WORD.match(text.strip(",;:").rstrip(".")) is not None


def _grouped_numbers(line: Line) -> dict[int, Decimal]:
    """Ids of the words in numbers next to each other in one phrase that parse_amount reads
    as one amount, with or without cents ("500 500" reads 500500.00), each with that amount."""
    amounts: dict[int, Decimal] = {}
    for phrase in _phrases(line):
        start = 0
        while start < len(phrase):
            for end in range(min(len(phrase), start + MAX_MONEY_UNITS), start + 1, -1):
                run = phrase[start:end]
                amount = _word_amount(_text(run))
                if amount is not None and all(_is_number_word(word.text) for word in run):
                    amounts |= {id(word): amount for word in run}
                    start = end
                    break
            else:
                start += 1
    return amounts


def _totals_block(
    lines_by_page: dict[int, list[Line]], rows: list[_Row], fields: dict[str, Found]
) -> list[_AmountRow]:
    """Amount rows next to each other, top to bottom, starting from the lines the totals
    fields were read from and from the first line under the table. A row is next to another
    when no line without an amount, and no gap of more than 3.2 sizes, lies between them;
    lines with no letter or digit (rules) are passed over."""
    anchors: set[int] = set()
    for name in TOTAL_FIELDS:
        line = _source_line(fields[name], lines_by_page)
        if line is not None:
            anchors.add(id(line))
    if rows:
        last = [word for cell in rows[-1].cells.values() for word in cell]
        page, bottom = last[0].page, min(word.y0 for word in last)
        below = [line for line in lines_by_page.get(page, []) if line.baseline < bottom]
        firsts = [line for line in below if any(char.isalnum() for char in line.text)]
        if firsts:
            anchors.add(id(firsts[0]))
    block: dict[int, _AmountRow] = {}
    for page_lines in lines_by_page.values():
        for index, line in enumerate(page_lines):
            if id(line) not in anchors or _trailing_amount(line) is None:
                continue
            for step in (-1, 1):
                at, previous = index, line
                while 0 <= at < len(page_lines):
                    current = page_lines[at]
                    if not any(char.isalnum() for char in current.text):
                        at += step
                        continue
                    size = current.words[0].glyphs[0].size
                    if abs(previous.baseline - current.baseline) > 3.2 * size:
                        break
                    row = _trailing_amount(current)
                    if row is None:
                        break
                    block[id(current)] = row
                    previous = current
                    at += step
    rows_in_order = list(block.values())
    rows_in_order.sort(key=lambda row: (row.line.page, -row.line.baseline))
    return rows_in_order


def _place_totals(
    block: list[_AmountRow],
    fields: dict[str, Found],
    items: list[dict[str, Found]],
    lines_by_page: dict[int, list[Line]],
) -> None:
    """Totals whose labels were not found, placed by position in the totals block: the
    first amount equal to the lines' sum is the subtotal, and the last amount equal to
    subtotal + tax + shipping is the total. A row another field took is never reused."""

    def free_rows() -> list[_AmountRow]:
        taken = {id(_source_line(fields[name], lines_by_page)) for name in TOTAL_FIELDS}
        return [row for row in block if id(row.line) not in taken]

    def placed(row: _AmountRow, rule: str) -> Found:
        return Found(
            _money(row.amount),
            Level.SUGGESTED,
            rule,
            row.line.text,
            row.line.page,
            _box(row.words),
        )

    amounts = [item["amount"].value for item in items]
    if fields["subtotal"].level == Level.NOT_FOUND and items and all(amounts):
        line_sum = sum((Decimal(amount or 0) for amount in amounts), Decimal(0))
        row = next((row for row in free_rows() if row.amount == line_sum), None)
        if row is not None:
            fields["subtotal"] = placed(row, BY_POSITION_SUBTOTAL)
    subtotal = fields["subtotal"].value
    if fields["total"].level == Level.NOT_FOUND and subtotal is not None:
        extras = [Decimal(fields[name].value or 0) for name in ("tax", "shipping")]
        block_sum = Decimal(subtotal) + sum(extras, Decimal(0))
        matches = [row for row in free_rows() if row.amount == block_sum]
        if matches:
            fields["total"] = placed(matches[-1], BY_POSITION_TOTAL)


def _source_line(found: Found, lines_by_page: dict[int, list[Line]]) -> Line | None:
    if found.box is None or found.page is None:
        return None
    x0, y0, x1, y1 = found.box
    for line in lines_by_page.get(found.page, []):
        for word in line.words:
            middle_x, middle_y = (word.x0 + word.x1) / 2, (word.y0 + word.y1) / 2
            if x0 <= middle_x <= x1 and y0 <= middle_y <= y1:
                return line
    return None


# The totals guard. Page-wide, outside the item table, every word holding a digit keeps the
# total from checked unless one of six claims explains it (docs/adr/011-invoice-controls.md):
#   1. it is one of the words a value the reader read was parsed from: for a labelled ID or
#      date, only the words its parse took, never the rest of the phrase after its label;
#   2. the whole amount it is part of equals the total, so neither "500 500.00" nor
#      "500 500" (both 500,500.00) restates a total of 500.00;
#   3. a typed parse consumed it whole: a full date, an N% word, or a labelled terms, page,
#      routing or phone value; a page number no higher than the document's page count;
#   4. it sits in a run of two or more adjacent words from the matched vendor's record (its
#      phone and its PO lines' descriptions included) or the buyer's own name and addresses;
#   5. it equals one of the matched vendor's PO numbers or PO line SKUs in the ERP, or, right
#      after a customer or client label, the vendor record's customer number, and it does not
#      read as an amount, so an all-digit SKU equal to a balance never explains it;
#   6. it equals the invoice number read at a label, when that number has a letter, "-" or "/"
#      between its first and last digit, so a bare amount ("550", "USD550") never is one.
# Beyond claim 3's typed values, nothing is claimed by the line, zone or shape it sits in:
# each money form the reader did not recognise as money was a way past the earlier guard, and
# a word with a digit covers them all.
# The item table ends at its last priced row: description lines given to that row from below
# face the guard too, since a total or a note set in the description column joins them.

# Typed values, each found after its own label. These labels are not field labels: adding them
# to LABELS would change where other fields' values stop.
TYPED_LABELS: dict[str, list[str]] = {
    "terms": ["terms", "payment terms", "terms of payment"],
    "page": ["page", "pg.", "pg"],
    "routing": [
        "routing",
        "routing no.",
        "routing number",
        "routing #",
        "aba",
        "aba no.",
        "aba routing",
    ],
    "phone": ["phone", "tel", "tel.", "telephone", "fax", "ph", "ph.", "mobile"],
}
TYPED_VALUES: dict[str, re.Pattern[str]] = {
    "terms": re.compile(r"(?:net\s?\d{1,3}(?:\s+days?)?|\d{1,3}\s+days?(?:\s+net)?)(?!\w)", re.I),
    "page": re.compile(r"\d{1,3}(?:\s*(?:of|/)\s*\d{1,3})?(?!\w)", re.I),
    "routing": re.compile(r"\d{9}(?!\w)"),
    "phone": re.compile(
        r"(?:\+?1[\s.\-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.\-])\d{3}[\s.\-]\d{4}(?!\w)"
        r"|\+\d{1,3}(?:[\s.\-]\d{1,4}){2,5}(?!\w)"
    ),
}
_TYPED_LABEL_WORDS = {
    kind: sorted((tuple(_key(label).split()) for label in labels), key=len, reverse=True)
    for kind, labels in TYPED_LABELS.items()
}
CUSTOMER_LABELS = [
    "customer",
    "customer id",
    "customer no.",
    "customer no",
    "customer number",
    "customer #",
    "customer account",
    "customer code",
    "client",
    "client id",
    "client no.",
    "client no",
    "client number",
    "client #",
    "client account",
    "client code",
]
_CUSTOMER_LABEL_WORDS = {
    "customer": sorted(
        (tuple(_key(label).split()) for label in CUSTOMER_LABELS), key=len, reverse=True
    )
}
_PERCENT = re.compile(r"[(\[]?[-+]?\d+(?:[.,]\d+)?%[)\]]?[,;:.]?")
UNCLAIMED_RULE = "a word with a digit outside the item table that nothing explains"


@dataclass
class _Known:
    """What claims 3 to 6 check the page against."""

    records: list[tuple[str, ...]]
    vouched: set[str]
    customer_number: str | None
    invoice_number: str | None
    page_count: int
    locale: str | None = None
    tax_id: str | None = None


def _unclaimed(
    lines_by_page: dict[int, list[Line]],
    values: Sequence[tuple[str, Found]],
    total: Found,
    known: _Known,
) -> list[Found]:
    """The words holding a digit that no claim explains, in reading order."""
    parsed: set[int] = set()
    for name, found in values:
        parsed |= _value_words(lines_by_page, name, found, known)
    total_value = Decimal(total.value) if total.value is not None else None
    claimed = _typed_words(lines_by_page, known.page_count)
    claimed |= _customer_words(lines_by_page, known.customer_number)
    unclaimed = []
    for page in sorted(lines_by_page):
        for line in lines_by_page[page]:
            in_runs = _record_runs(line, known.records)
            run_of = _grouped_numbers(line)
            run_of |= {id(word): amount for amount, words in _money_runs(line) for word in words}
            for word in line.words:
                if not any(char.isdigit() for char in word.text):
                    continue
                if id(word) in claimed or id(word) in in_runs:
                    continue
                if _bare(word.text) in known.vouched and _word_amount(word.text) is None:
                    continue
                if _bare(word.text) == known.invoice_number:
                    continue
                if id(word) in parsed:
                    continue
                if total_value is not None:
                    amount = run_of[id(word)] if id(word) in run_of else _word_amount(word.text)
                    if amount == total_value:
                        continue
                unclaimed.append(
                    Found(word.text, Level.READ, UNCLAIMED_RULE, line.text, page, _box([word]))
                )
    return unclaimed


def _bare(text: str) -> str:
    """A word without the punctuation around it, so "Inc.," and "Inc" are one word."""
    return re.sub(r"^\W+|\W+$", "", text.lower())


def _value_words(
    lines_by_page: dict[int, list[Line]], name: str, found: Found, known: _Known
) -> set[int]:
    """Claim 1: ids of the words a value was parsed from. Each lies inside the value's box and
    is one of its own words, since a box joining several address lines may cover other text
    between them. A labelled invoice number or PO is the first token of the phrase after its
    label, and a labelled date its start, so only those words count. A tax id is the whole
    phrase, so with more than one word it counts only as the matched vendor's tax id."""
    if found.value is None or found.box is None or found.page is None or not found.text:
        return set()
    tokens = {_bare(token) for token in found.text.split()}
    words = [
        word
        for line in lines_by_page.get(found.page, [])
        for word in line.words
        if _in_box(word, found.box) and _bare(word.text) in tokens
    ]
    labelled = found.rule.startswith("label ")
    if labelled and name in ("invoice_number", "po_number"):
        first = next((word for word in words if word.text.strip(",;:()") == found.value), None)
        return {id(first)} if first else set()
    if labelled and name in ("invoice_date", "due_date"):
        _, _, where = _find_date(found.text, known.locale)
        if where is None or _text(words) != found.text:
            return set()
        return _consumed(words, *where)
    if name == "tax_id" and len(words) > 1 and _compact(found.value) != known.tax_id:
        return set()
    return {id(word) for word in words}


def _in_box(word: Word, box: Box) -> bool:
    middle_x, middle_y = (word.x0 + word.x1) / 2, (word.y0 + word.y1) / 2
    return box[0] <= middle_x <= box[2] and box[1] <= middle_y <= box[3]


def _compact(text: str) -> str:
    return re.sub(r"[\s\-.]", "", text).upper()


def _word_amount(text: str) -> Decimal | None:
    """The word read as an amount, so "$317.09" and "317.09." both read 317.09."""
    return parse_amount(text.strip(",;:").rstrip("."))


def _typed_words(lines_by_page: dict[int, list[Line]], page_count: int) -> set[int]:
    """Claim 3: ids of the words a typed parse consumed whole. A page number above the page
    count is not one, so a balance under or beside the word "Page" stays unexplained."""
    claimed: set[int] = set()
    for page_lines in lines_by_page.values():
        for line in page_lines:
            for phrase in _phrases(line):
                text = _text(phrase)
                for start, end in _date_spans(text):
                    claimed.update(_consumed(phrase, start, end))
                claimed.update(id(word) for word in phrase if _PERCENT.fullmatch(word.text))
            for label in _typed_labels(line):
                for words in _value_candidates(label, lines_by_page):
                    match = TYPED_VALUES[label.field].match(_text(words))
                    if match and (label.field != "page" or _page_fits(match.group(), page_count)):
                        claimed.update(_consumed(words, match.start(), match.end()))
                        break
    return claimed


def _page_fits(text: str, page_count: int) -> bool:
    """A page number of this document ("2", "2 of 3"): no higher than its page count, and
    any count after "of" or "/" is the page count itself."""
    numbers = [int(number) for number in re.findall(r"\d+", text)]
    return 1 <= numbers[0] <= page_count and all(number == page_count for number in numbers[1:])


def _customer_words(lines_by_page: dict[int, list[Line]], customer_number: str | None) -> set[int]:
    """Claim 5, for the customer number: the word right after a customer or client label,
    when it is the vendor record's customer number."""
    claimed: set[int] = set()
    if customer_number is None:
        return claimed
    for page_lines in lines_by_page.values():
        for line in page_lines:
            for label in _typed_labels(line, _CUSTOMER_LABEL_WORDS):
                candidates = _value_candidates(label, lines_by_page)
                if not candidates:
                    continue
                word = candidates[0][0]
                if _bare(word.text) == customer_number and _word_amount(word.text) is None:
                    claimed.add(id(word))
    return claimed


def _date_spans(text: str) -> list[tuple[int, int]]:
    """Every full date in the text, each found once: a found date is blanked out and the
    search runs again, since _find_date tries its formats in turn, not left to right."""
    spans = []
    while True:
        value, ambiguous, where = _find_date(text, None)
        if where is None or not (value or ambiguous):
            return spans
        spans.append(where)
        text = text[: where[0]] + " " * (where[1] - where[0]) + text[where[1] :]


def _consumed(words: Sequence[Word], start: int, end: int) -> set[int]:
    """The words of _text(words) whose letters and digits all lie between start and end."""
    consumed = set()
    offset = 0
    for word in words:
        text = word.text
        inner = [offset + i for i, char in enumerate(text) if char.isalnum()]
        if inner and start <= inner[0] and inner[-1] < end:
            consumed.add(id(word))
        offset += len(text) + 1
    return consumed


def _typed_labels(
    line: Line, kinds: dict[str, list[tuple[str, ...]]] = _TYPED_LABEL_WORDS
) -> list[_Label]:
    found = []
    for phrase_index, phrase in enumerate(_phrases(line)):
        keys = [_key(word.text) for word in phrase]
        position = 0
        while position < len(keys):
            best: tuple[int, str] | None = None
            for kind, options in kinds.items():
                for option in options:
                    if tuple(keys[position : position + len(option)]) == option and (
                        best is None or len(option) > best[0]
                    ):
                        best = (len(option), kind)
            if best:
                found.append(_Label(best[1], line, phrase_index, position, position + best[0]))
                position += best[0]
            else:
                position += 1
    return found


def _record_words(
    vendor: Vendor | None, buyer: Buyer | None, orders: list[PurchaseOrder]
) -> list[tuple[str, ...]]:
    """Claim 4's sources, each as its bare words: the matched vendor's record, the
    descriptions on its PO lines, and the buyer's name and addresses."""
    texts: list[str] = []
    if vendor is not None:
        texts += [vendor.legal_name, *vendor.aliases, vendor.remit_to, vendor.tax_id]
        texts += [vendor.terms, vendor.bank_account]
        texts += [vendor.phone] if vendor.phone else []
        texts += [line.description for order in orders for line in order.lines]
    if buyer is not None:
        texts += [buyer.name, *buyer.addresses]
    records = [tuple(word for word in map(_bare, text.split()) if word) for text in texts]
    return [record for record in records if record]


def _vouched(orders: list[PurchaseOrder]) -> set[str]:
    """Claim 5, as bare words: the matched vendor's PO numbers and PO line SKUs."""
    words = {_bare(order.number) for order in orders}
    words |= {_bare(line.sku) for order in orders for line in order.lines}
    return {word for word in words if word}


def _repeatable_number(invoice_number: Found) -> str | None:
    """Claim 6, as a bare word: the invoice number when it was read at a label and has a
    letter, "-" or "/" between its first and last digit."""
    number = invoice_number.value
    if number and invoice_number.rule.startswith("label ") and _marked_inside(number):
        return _bare(number) or None
    return None


def _marked_inside(number: str) -> bool:
    digits = [index for index, char in enumerate(number) if char.isdigit()]
    inside = number[digits[0] + 1 : digits[-1]] if digits else ""
    return any(char.isalpha() or char in "-/" for char in inside)


def _below_last_row(rows: list[_Row], all_lines: list[Line]) -> set[int]:
    """Ids of the description words given to the table's last priced row from lines below
    it."""
    if not rows:
        return set()
    last = rows[-1]
    line_of = {id(word): line for line in all_lines for word in line.words}
    priced = line_of[id(last.cells["amount"][0])]
    return {
        id(word)
        for word in last.description
        if (line_of[id(word)].page, -line_of[id(word)].baseline) > (priced.page, -priced.baseline)
    }


def _record_runs(line: Line, records: list[tuple[str, ...]]) -> set[int]:
    """Claim 4: ids of the line's words in a run of two or more adjacent words that also stand
    next to each other in one record. Words with no letter or digit ("·", "|") are passed over
    on the page, as they are dropped from the records."""
    words = [(word, _bare(word.text)) for word in line.words]
    words = [(word, bare) for word, bare in words if bare]
    claimed: set[int] = set()
    for record in records:
        for start in range(len(words)):
            for at in range(len(record)):
                length = 0
                while (
                    start + length < len(words)
                    and at + length < len(record)
                    and words[start + length][1] == record[at + length]
                ):
                    length += 1
                if length >= 2:
                    claimed.update(id(word) for word, _ in words[start : start + length])
    return claimed


def _is_currency_mark(text: str) -> bool:
    return re.fullmatch(CURRENCY_MARK, text.strip(",;:.")) is not None


def _amount_text(text: str) -> str | None:
    return _money(parse_amount(text))


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def _plain(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(int(value)) if value == value.to_integral_value() else str(value.normalize())


def _read_date(
    name: str, labels: list[_Label], lines_by_page: dict[int, list[Line]], locale: str | None
) -> Found:
    ambiguous: Found | None = None
    for label in labels:
        if label.field != name:
            continue
        for words in _value_candidates(label, lines_by_page):
            text = _text(words)
            value, unsure, where = _find_date(text, locale)
            # The date must start the candidate, so "Order date 2026-11-02" or "Shipped
            # 2026-11-02 via UPS" beside or under another date's label is not its value.
            if where is None or _has_content(text[: where[0]]):
                continue
            if value:
                return Found(
                    value.isoformat(),
                    Level.READ,
                    f"label '{_text(label.words())}'",
                    text,
                    label.line.page,
                    _box(words),
                )
            if unsure and ambiguous is None:
                ambiguous = Found(
                    None,
                    Level.NOT_FOUND,
                    "day and month could swap, and no vendor record gives the format",
                    text,
                    label.line.page,
                    _box(words),
                )
    return ambiguous or Found.missing()


def _check(reading: Reading, erp: ErpData | None, vendor: Vendor | None) -> None:
    """Raises values to checked where arithmetic or the ERP's records confirm them."""
    fields = reading.fields
    amounts = []
    for item in reading.lines:
        quantity, price, amount = (item[name].value for name in NUMERIC_COLUMNS)
        if (
            quantity
            and price
            and amount
            and _cents(Decimal(quantity) * Decimal(price)) == Decimal(amount)
        ):
            for name in NUMERIC_COLUMNS:
                _raise(item[name], LINE_ARITHMETIC)
        if amount:
            amounts.append(Decimal(amount))
    subtotal = fields["subtotal"].value
    if (
        subtotal
        and reading.lines
        and len(amounts) == len(reading.lines)
        and sum(amounts) == Decimal(subtotal)
    ):
        _raise(fields["subtotal"], SUBTOTAL_ARITHMETIC)
    total = fields["total"].value
    # A total read from the wrong row ("Total before tax") still adds up, so it is checked only
    # when every number around it is explained (_unclaimed). An amount equal to the total
    # restates it; if the wrong total was read, the true balance differs and stays unclaimed.
    if subtotal and total and not reading.unclaimed:
        extras = [fields[name] for name in ("tax", "shipping") if fields[name].value]
        if Decimal(subtotal) + sum((Decimal(f.value or 0) for f in extras), Decimal(0)) == Decimal(
            total
        ):
            for found in [fields["total"], *extras]:
                _raise(found, TOTAL_ARITHMETIC)
    if erp and vendor:
        po = fields["po_number"].value
        if po and fields["po_number"].level == Level.READ:
            if any(
                order.number == po and order.vendor_id == vendor.id for order in erp.purchase_orders
            ):
                _raise(fields["po_number"], "a PO of this vendor in the ERP")
        tax_id = fields["tax_id"].value
        if (
            tax_id
            and re.sub(r"[\s\-.]", "", tax_id).upper()
            == re.sub(r"[\s\-.]", "", vendor.tax_id).upper()
        ):
            _raise(fields["tax_id"], "the tax id on the vendor's record")


def _raise(found: Found, rule: str) -> None:
    by_position = found.level == Level.SUGGESTED and found.rule in BY_POSITION
    if found.level == Level.READ or by_position:
        found.level = Level.CHECKED
        found.rule = f"{found.rule}; checked: {rule}"


def checked_by_arithmetic(found: Found) -> bool:
    """Whether a value reached checked because the numbers around it add up, not because the
    ERP's records hold it."""
    return found.level == Level.CHECKED and any(
        (found.rule or "").endswith(f"checked: {rule}") for rule in ARITHMETIC
    )


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)
