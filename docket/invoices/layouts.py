"""Page layouts for generated invoices, drawn with reportlab.

Every value is drawn with drawString at a known origin, so its gold box is exact. The layouts
differ in what a reader has to cope with: where labels sit, which words they use, the order
of the table's columns, the font, and how the invoice runs over pages.
"""

import io
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from reportlab.lib.pagesizes import letter
from reportlab.pdfbase.pdfmetrics import getFont, stringWidth
from reportlab.pdfgen import canvas

Box = tuple[int, float, float, float, float]
WIDTH, HEIGHT = letter


@dataclass(frozen=True)
class Layout:
    name: str
    font: str
    bold: str
    size: float
    title: str
    labels: dict[str, str]
    columns: tuple[str, ...]
    column_titles: dict[str, str]
    # "left": label left of its value; "above": label above it.
    label_place: str
    # "top-right", "top-left" or "side": where the invoice number, dates and PO sit.
    meta: str
    date_style: str
    symbol_on_totals: bool
    totals_on_own_page: bool = False
    row_gap: float = 16.0
    margin: float = 50.0


COMMON = {"tax_id": "Tax ID", "bank_account": "Account"}

LAYOUTS: dict[str, Layout] = {
    "A": Layout(
        name="A",
        font="Helvetica",
        bold="Helvetica-Bold",
        size=9.5,
        title="INVOICE",
        labels=COMMON
        | {
            "invoice_number": "Invoice No.",
            "invoice_date": "Invoice Date",
            "due_date": "Due Date",
            "po_number": "PO Number",
            "tax_id": "EIN",
            "subtotal": "Subtotal",
            "tax": "Sales tax",
            "shipping": "Shipping",
            "total": "Total due",
        },
        columns=("sku", "description", "quantity", "unit_price", "amount"),
        column_titles={
            "sku": "Item",
            "description": "Description",
            "quantity": "Qty",
            "unit_price": "Unit price",
            "amount": "Amount",
        },
        label_place="left",
        meta="top-right",
        date_style="long",
        symbol_on_totals=True,
    ),
    "B": Layout(
        name="B",
        font="Times-Roman",
        bold="Times-Bold",
        size=10,
        title="Bill",
        labels=COMMON
        | {
            "invoice_number": "Bill No.",
            "invoice_date": "Bill date",
            "due_date": "Payment due",
            "po_number": "Your order",
            "subtotal": "Subtotal",
            "tax": "Tax",
            "shipping": "Freight",
            "total": "Amount due",
            "bank_account": "Account no.",
        },
        columns=("quantity", "description", "sku", "unit_price", "amount"),
        column_titles={
            "quantity": "Qty",
            "description": "Description",
            "sku": "Cat. No.",
            "unit_price": "Unit price",
            "amount": "Line total",
        },
        label_place="above",
        meta="side",
        date_style="day-month",
        symbol_on_totals=True,
    ),
    "C": Layout(
        name="C",
        font="Courier",
        bold="Courier-Bold",
        size=9,
        title="INVOICE",
        labels=COMMON
        | {
            "invoice_number": "Inv. Number",
            "invoice_date": "Date",
            "due_date": "Due",
            "po_number": "P.O.",
            "tax_id": "Fed Tax ID",
            "subtotal": "Sub-total",
            "tax": "Tax",
            "shipping": "Shipping & handling",
            "total": "TOTAL",
        },
        columns=("sku", "description", "quantity", "unit_price", "amount"),
        column_titles={
            "sku": "Item",
            "description": "Description",
            "quantity": "Qty",
            "unit_price": "Price",
            "amount": "Amount",
        },
        label_place="left",
        meta="top-right",
        date_style="iso",
        symbol_on_totals=False,
    ),
    "D": Layout(
        name="D",
        font="Helvetica",
        bold="Helvetica-Bold",
        size=9,
        title="Invoice",
        labels=COMMON
        | {
            "invoice_number": "Invoice #",
            "invoice_date": "Date",
            "due_date": "Due Date",
            "po_number": "PO #",
            "subtotal": "Subtotal",
            "tax": "Sales tax",
            "shipping": "Delivery",
            "total": "Balance due",
            "bank_account": "Account no.",
        },
        columns=("description", "sku", "quantity", "unit_price", "amount"),
        column_titles={
            "description": "Description",
            "sku": "SKU",
            "quantity": "Qty",
            "unit_price": "Rate",
            "amount": "Amount",
        },
        label_place="above",
        meta="top-left",
        date_style="slash",
        symbol_on_totals=False,
    ),
    "E": Layout(
        name="E",
        font="Times-Roman",
        bold="Times-Bold",
        size=9.5,
        title="INVOICE",
        labels=COMMON
        | {
            "invoice_number": "Invoice Number",
            "invoice_date": "Invoice Date",
            "due_date": "Payment due",
            "po_number": "Purchase Order",
            "tax_id": "Federal Tax ID",
            "subtotal": "Net amount",
            "tax": "Tax",
            "shipping": "Freight",
            "total": "Invoice total",
        },
        columns=("sku", "description", "quantity", "unit_price", "amount"),
        column_titles={
            "sku": "Code",
            "description": "Description",
            "quantity": "Quantity",
            "unit_price": "Unit Price",
            "amount": "Total",
        },
        label_place="left",
        meta="top-right",
        date_style="short-month",
        symbol_on_totals=True,
        totals_on_own_page=True,
    ),
}


@dataclass
class Draft:
    """Everything printed on one invoice, already formatted as text."""

    vendor_name: str
    vendor_lines: list[str]
    tax_id: str | None
    buyer_lines: list[str]
    meta: dict[str, str]  # field -> printed value, in print order
    labels: dict[str, str]  # field -> label text, overriding the layout's
    lines: list[dict[str, str]]  # one dict per line: column -> printed value
    totals: dict[str, str]  # field -> printed value, in print order
    tax_label_suffix: str
    bank_account: str | None
    remit: str
    notes: list[str] = field(default_factory=list)
    scanned: bool = False
    ocr_layer: bool = False


@dataclass
class Drawn:
    pdf: bytes
    boxes: dict[str, list[Box]]
    pages: int


class _Pen:
    def __init__(self, layout: Layout, invisible: bool, ocr: bool):
        self.layout = layout
        self.stream = io.BytesIO()
        self.canvas = canvas.Canvas(self.stream, pagesize=letter, invariant=1, pageCompression=1)
        self.canvas.setTitle("Docket synthetic invoice")
        self.canvas.setAuthor("Docket synthetic generator")
        self.page = 1
        self.boxes: dict[str, list[Box]] = {}
        # A scan has no text layer; with ocr, its text is drawn invisible, as OCR tools do.
        self.invisible = invisible
        self.ocr = ocr

    def text(
        self,
        x: float,
        y: float,
        value: str,
        *,
        bold: bool = False,
        size: float | None = None,
        align: str = "left",
        key: str | None = None,
    ) -> float:
        font = self.layout.bold if bold else self.layout.font
        size = size or self.layout.size
        width = stringWidth(value, font, size)
        left = x - width if align == "right" else x
        if self.invisible:
            # Grey bars stand in for the printed text on the scanned image.
            self.canvas.setFillGray(0.35)
            self.canvas.rect(left, y - 1, width, size * 0.7, stroke=0, fill=1)
            self.canvas.setFillGray(0)
        if not self.invisible or self.ocr:
            text = self.canvas.beginText(left, y)
            text.setFont(font, size)
            if self.invisible:
                text.setTextRenderMode(3)
            text.textOut(value)
            self.canvas.drawText(text)
        if key is not None:
            metrics: Any = getFont(font)
            descent = metrics.face.descent / 1000 * size
            box = (self.page, left, y + descent, left + width, y + descent + size)
            self.boxes.setdefault(key, []).append(box)
        return width

    def rule(self, x0: float, y: float, x1: float, width: float = 0.5) -> None:
        self.canvas.setLineWidth(width)
        self.canvas.line(x0, y, x1, y)

    def new_page(self) -> None:
        self.canvas.showPage()
        self.page += 1

    def finish(self) -> Drawn:
        self.canvas.showPage()
        self.canvas.save()
        return Drawn(self.stream.getvalue(), self.boxes, self.page)


def draw(layout: Layout, draft: Draft) -> Drawn:
    pen = _Pen(layout, invisible=draft.scanned, ocr=draft.ocr_layer)
    labels = layout.labels | draft.labels
    margin = layout.margin
    right = WIDTH - margin
    top = HEIGHT - margin
    size = layout.size
    line_height = size * 1.45

    # The side layout keeps the vendor and the invoice details in a left column.
    side = layout.meta == "side"
    body_left = margin + 165 if side else margin

    vendor_x = margin if layout.meta != "top-left" else right
    vendor_align = "left" if layout.meta != "top-left" else "right"
    y = top
    pen.text(
        vendor_x,
        y,
        draft.vendor_name,
        bold=True,
        size=size + 5,
        align=vendor_align,
        key="vendor_name",
    )
    y -= (size + 5) * 1.3
    for line in draft.vendor_lines:
        pen.text(vendor_x, y, line, align=vendor_align, key="remit_to")
        y -= line_height
    if draft.tax_id is not None:
        label = labels["tax_id"] + " "
        if vendor_align == "left":
            offset = pen.text(vendor_x, y, label)
            pen.text(vendor_x + offset, y, draft.tax_id, key="tax_id")
        else:
            id_width = pen.text(vendor_x, y, draft.tax_id, align="right", key="tax_id")
            pen.text(vendor_x - id_width, y, label, align="right")
        y -= line_height
    vendor_bottom = y

    if side:
        y = vendor_bottom - 18
        for name, value in draft.meta.items():
            pen.text(margin, y, labels[name], size=size - 1.5)
            y -= size * 1.2
            pen.text(margin, y, value, size=size + 0.5, key=name)
            y -= line_height + 4
        pen.text(right, top, layout.title, size=size + 14, align="right")
        meta_bottom = top - (size + 14) * 1.6
    elif layout.label_place == "left":
        block_right = right if layout.meta == "top-right" else margin + 260
        label_x = block_right - 210
        title_x = block_right if layout.meta == "top-right" else margin
        title_align = "right" if layout.meta == "top-right" else "left"
        pen.text(title_x, top, layout.title, bold=True, size=size + 9, align=title_align)
        y = top - (size + 9) * 1.5
        for name, value in draft.meta.items():
            pen.text(label_x, y, labels[name])
            pen.text(block_right, y, value, bold=True, align="right", key=name)
            y -= line_height
        meta_bottom = y
    else:
        # Labels above values, in a row of cells.
        title_x = margin if layout.meta == "top-left" else right
        title_align = "left" if layout.meta == "top-left" else "right"
        pen.text(title_x, top, layout.title, bold=True, size=size + 9, align=title_align)
        y = top - (size + 9) * 1.8
        cell = 92.0
        x = margin
        for name, value in draft.meta.items():
            pen.text(x, y, labels[name], size=size - 1.5)
            pen.text(x, y - size * 1.25, value, bold=True, key=name)
            x += cell
        meta_bottom = y - size * 2.6

    y = min(vendor_bottom, meta_bottom) - 14
    pen.text(body_left, y, "Bill to", bold=True, size=size - 1)
    y -= line_height
    for line in draft.buyer_lines:
        pen.text(body_left, y, line)
        y -= line_height
    y -= 12

    # Column x positions: text columns are left-aligned at their start, numbers are
    # right-aligned at their end.
    table_width = right - body_left
    shares = {"sku": 0.17, "description": 0.43, "quantity": 0.1, "unit_price": 0.14, "amount": 0.16}
    positions: dict[str, tuple[float, float]] = {}
    x = body_left
    for column in layout.columns:
        width = table_width * shares[column]
        positions[column] = (x, x + width)
        x += width
    numeric = {"quantity", "unit_price", "amount"}

    def header_row(y: float) -> float:
        for column in layout.columns:
            start, end = positions[column]
            if column in numeric:
                pen.text(end - 4, y, layout.column_titles[column], bold=True, align="right")
            else:
                pen.text(start + 2, y, layout.column_titles[column], bold=True)
        pen.rule(body_left, y - 4, right, 0.8)
        return y - layout.row_gap - 2

    bottom_limit = margin + 30
    y = header_row(y)
    description_width = positions["description"][1] - positions["description"][0] - 8
    for index, line in enumerate(draft.lines, start=1):
        wrapped = _wrap(line["description"], layout.font, size, description_width)
        needed = layout.row_gap + (len(wrapped) - 1) * line_height
        if y - needed < bottom_limit:
            pen.new_page()
            y = header_row(top)
        for column in layout.columns:
            start, end = positions[column]
            value = line.get(column)
            if value is None:
                continue
            key = f"line.{index}.{column}"
            if column == "description":
                for offset, part in enumerate(wrapped):
                    pen.text(start + 2, y - offset * line_height, part, key=key)
            elif column in numeric:
                pen.text(end - 4, y, value, align="right", key=key)
            else:
                pen.text(start + 2, y, value, key=key)
        y -= needed

    if layout.totals_on_own_page:
        pen.text(body_left, y - 10, "Totals and remittance on the next page.", size=size - 1)
        pen.new_page()
        y = top
        pen.text(margin, y, "REMITTANCE", bold=True, size=size + 3)
        y -= 30
    else:
        y -= 8
        needed = (len(draft.totals) + 4) * line_height + 20 * len(draft.notes)
        if y - needed < margin:
            pen.new_page()
            y = top
    label_x = right - 200
    for name, value in draft.totals.items():
        label = labels[name] + (draft.tax_label_suffix if name == "tax" else "")
        bold = name == "total"
        pen.text(label_x, y, label, bold=bold)
        pen.text(right - 4, y, value, bold=bold, align="right", key=name)
        y -= line_height + (2 if bold else 0)

    y -= 16
    pen.text(margin, y, draft.remit, size=size - 1)
    y -= line_height
    if draft.bank_account is not None:
        label = labels["bank_account"] + " "
        offset = pen.text(margin, y, label, size=size - 1)
        pen.text(margin + offset, y, draft.bank_account, size=size - 1, key="bank_account")
        y -= line_height
    for note in draft.notes:
        y -= 6
        for part in _wrap(note, layout.font, size - 1, right - margin):
            pen.text(margin, y, part, size=size - 1)
            y -= line_height
    return pen.finish()


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and stringWidth(candidate, font, size) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    return [*lines, current] if current else lines


def money(amount: Decimal, locale: str, symbol: str = "") -> str:
    whole, cents = f"{amount:,.2f}".split(".")
    if locale.startswith("en"):
        text = f"{whole}.{cents}"
    else:
        text = f"{whole.replace(',', '.')},{cents}"
    return f"{symbol}{text}"
