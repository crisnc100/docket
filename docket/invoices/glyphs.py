"""Positioned glyphs, words and lines from a PDF's text layer, read with pypdf.

Each glyph is placed the way a viewer draws it, from the text matrix, the transformation
matrix and the font's widths. pypdf's own text visitor reports runs, and on files from
producers other than reportlab a run can be a whole line moved by `cm`, with `Tf 1` and the
real size in the matrix (builds/invoices/advisor-out.md, point A).

The reader places every shown glyph only from what was measured on the wild set
(builds/invoices/measure.md). Anything else makes the page unreadable, with the trigger
named, rather than read possibly wrong (builds/invoices/advisor-out-reader.md, point B).
"""

from __future__ import annotations

import io
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from pypdf import PageObject, PdfReader
from pypdf.generic import (
    ArrayObject,
    ByteStringObject,
    ContentStream,
    DictionaryObject,
    IndirectObject,
    NameObject,
    StreamObject,
    TextStringObject,
)

# pypdf keeps its font parser private. It reads /Widths, /DescendantFonts /W, ToUnicode and
# the standard-14 metrics. A pypdf upgrade can move it, so tests/invoices/test_glyphs.py
# exercises each path on a committed file.
from pypdf.generic._font import Font

Matrix = tuple[float, float, float, float, float, float]
Box = tuple[float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

# A gap wider than this share of the font size starts a new word. A space in common fonts
# is about 0.25 of the size; kerning moves letters by a few hundredths.
WORD_GAP = 0.15
# Glyphs whose baselines differ by less than this share of the size share a line.
LINE_TOLERANCE = 0.2

STANDARD_14 = {
    "Courier",
    "Courier-Bold",
    "Courier-BoldOblique",
    "Courier-Oblique",
    "Helvetica",
    "Helvetica-Bold",
    "Helvetica-BoldOblique",
    "Helvetica-Oblique",
    "Symbol",
    "Times-Bold",
    "Times-BoldItalic",
    "Times-Italic",
    "Times-Roman",
    "ZapfDingbats",
}
NAMED_ENCODINGS = {"/WinAnsiEncoding", "/MacRomanEncoding", "/StandardEncoding"}
# Render modes 3 and 7 draw nothing. A scan's OCR layer is drawn this way, and OCR text has no
# check behind it, so it is not read (advisor-out-reader.md, question 1).
INVISIBLE_MODES = {3, 7}
# Render modes 4 to 7 also add each glyph to the clip, which takes effect at ET.
CLIP_MODES = {4, 5, 6, 7}
# Forms nest, and a few forms wide and deep multiply into millions of draws, so a depth limit
# alone does not bound the work. pypdf's own text extractor stops at 5,000 form draws; past
# that the page is held (advisor-out-reader.md, D). The depth limit keeps a long chain of
# distinct forms from reaching Python's recursion limit.
# A glyph's centre may sit this far (pt) outside a clip box and still count as inside, for
# rounding in the producer's coordinates.
CLIP_TOLERANCE = 0.01
MAX_FORM_DRAWS = 5000
MAX_FORM_DEPTH = 50
TEXT_OPERATORS = {b"Tj", b"TJ", b"'", b'"'}
# A form field inherits its value through /Parent; a chain longer than this (a cycle) holds.
MAX_FIELD_DEPTH = 32
FIELD_KEYS = ("/V", "/FT", "/Ff", "/Opt")
COMBO_FLAG = 1 << 17


class Trigger(StrEnum):
    PARSE_ERROR = "parse_error"
    MISSING_FONT = "missing_font"
    TYPE3_FONT = "type3_font"
    UNSUPPORTED_FONT = "unsupported_font"
    UNSUPPORTED_CMAP = "unsupported_cmap"
    UNMAPPED_CODE = "unmapped_code"
    MISSING_WIDTH = "missing_width"
    ROTATED_TEXT = "rotated_text"
    FORM_CYCLE = "form_cycle"
    FORM_LIMIT = "form_limit"
    ANNOTATION_TEXT = "annotation_text"
    PATTERN_TEXT = "pattern_text"


@dataclass(frozen=True)
class Unreadable:
    """Why a page's text cannot be trusted. page is None when the file itself fails."""

    page: int | None
    trigger: Trigger
    detail: str


@dataclass(frozen=True)
class Glyph:
    """One shown character code. Coordinates are PDF user space, origin at bottom left."""

    text: str
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    baseline: float

    @property
    def size(self) -> float:
        return self.y1 - self.y0


@dataclass(frozen=True)
class TextLayer:
    """The glyphs of every readable page. An unreadable page contributes none."""

    page_count: int
    glyphs: tuple[Glyph, ...]
    unreadable: tuple[Unreadable, ...]


class _Hold(Exception):
    def __init__(self, trigger: Trigger, detail: str):
        super().__init__(detail)
        self.trigger = trigger
        self.detail = detail


def multiply(first: Matrix, then: Matrix) -> Matrix:
    a, b, c, d, e, f = first
    p, q, r, s, t, u = then
    return (
        a * p + b * r,
        a * q + b * s,
        c * p + d * r,
        c * q + d * s,
        e * p + f * r + t,
        e * q + f * s + u,
    )


def _apply(matrix: Matrix, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    return a * x + c * y + e, b * x + d * y + f


@dataclass(frozen=True)
class _FontMetrics:
    name: str
    two_byte: bool
    widths: dict[int, float]
    default_width: float | None
    descent: float
    named: dict[int, str]
    to_unicode: dict[int, str]
    problem: tuple[Trigger, str] | None = None

    def text(self, code: int) -> str:
        if code in self.to_unicode:
            text = self.to_unicode[code]
        elif code in self.named:
            text = self.named[code]
        else:
            raise _Hold(Trigger.UNMAPPED_CODE, f"code {code:#06x} in font {self.name}: no text")
        if not text or not all(char.isprintable() or char.isspace() for char in text):
            raise _Hold(Trigger.UNMAPPED_CODE, f"code {code:#06x} in font {self.name}: {text!r}")
        return text

    def width(self, code: int) -> float:
        if code in self.widths:
            return self.widths[code]
        if self.default_width is None:
            raise _Hold(Trigger.MISSING_WIDTH, f"code {code:#06x} in font {self.name}: no width")
        return self.default_width


def _unusable(name: str, trigger: Trigger, detail: str) -> _FontMetrics:
    return _FontMetrics(name, False, {}, None, 0.0, {}, {}, problem=(trigger, detail))


def _font_metrics(name: str, font_dict: DictionaryObject) -> _FontMetrics:
    subtype = font_dict.get("/Subtype")
    encoding = font_dict.get("/Encoding")
    if subtype == "/Type3":
        return _unusable(name, Trigger.TYPE3_FONT, f"font {name} is Type3")
    if subtype == "/Type0" and encoding != "/Identity-H":
        return _unusable(name, Trigger.UNSUPPORTED_CMAP, f"font {name} uses CMap {encoding}")
    if subtype not in ("/Type0", "/Type1", "/TrueType"):
        return _unusable(name, Trigger.UNSUPPORTED_FONT, f"font {name} is {subtype}")
    font = Font.from_font_resource(font_dict)
    to_unicode: dict[int, str] = {}
    # pypdf fills its character map from the embedded font program when there is no
    # ToUnicode. That guess was not measured, so only a real ToUnicode counts.
    if "/ToUnicode" in font_dict:
        for key, value in font.character_map.items():
            if isinstance(key, str) and len(key) == 1 and isinstance(value, str):
                to_unicode[ord(key)] = value
    descent = float(font.font_descriptor.descent) / 1000
    if subtype == "/Type0":
        widths = {
            ord(key): float(value) for key, value in font.character_widths.items() if len(key) == 1
        }
        descendants: Any = font_dict["/DescendantFonts"]
        descendant = descendants[0].get_object()
        # /DW defaults to 1000 (PDF 32000-1, 9.7.4.3); pypdf would guess from the space.
        default = float(descendant.get("/DW", 1000))
        return _FontMetrics(name, True, widths, default, descent, {}, to_unicode)
    return _FontMetrics(
        name,
        False,
        _simple_widths(font, font_dict),
        None,
        descent,
        _named_codes(font, encoding),
        to_unicode,
    )


def _simple_widths(font: Font, font_dict: DictionaryObject) -> dict[int, float]:
    if "/Widths" in font_dict:
        first = int(font_dict.get("/FirstChar", 0))
        widths: Any = font_dict["/Widths"].get_object()
        return {first + index: float(width) for index, width in enumerate(widths)}
    base = str(font_dict.get("/BaseFont", "")).removeprefix("/")
    if base in STANDARD_14 and "/FontDescriptor" not in font_dict:
        return {
            ord(key): float(value) for key, value in font.character_widths.items() if len(key) == 1
        }
    return {}


def _named_codes(font: Font, encoding: Any) -> dict[int, str]:
    """Codes whose text comes from a named encoding. /Differences entries are left out."""
    if not isinstance(font.encoding, dict) or encoding is None:
        return {}
    encoding = encoding.get_object()
    if isinstance(encoding, DictionaryObject):
        if encoding.get("/BaseEncoding") not in NAMED_ENCODINGS:
            return {}
        # A /Differences array gives a starting code, then glyph names for that code and the
        # ones after it.
        replaced: set[int] = set()
        code = 0
        for item in encoding.get("/Differences", ArrayObject()):
            if isinstance(item, int):
                code = item
            else:
                replaced.add(code)
                code += 1
        return {code: char for code, char in font.encoding.items() if code not in replaced}
    if encoding in NAMED_ENCODINGS:
        return dict(font.encoding)
    return {}


@dataclass
class _GraphicsState:
    ctm: Matrix = IDENTITY
    font: _FontMetrics | None = None
    font_name: str = ""
    size: float = 0.0
    char_spacing: float = 0.0
    word_spacing: float = 0.0
    scaling: float = 1.0
    leading: float = 0.0
    rise: float = 0.0
    render_mode: int = 0
    # The clip as a box on the page, or None for the whole page. A clip path is kept as the
    # box around its points, which holds the whole path, so no glyph a viewer draws is lost;
    # a glyph outside that box is drawn nowhere.
    clip: Box | None = None

    def copy(self) -> _GraphicsState:
        return _GraphicsState(**self.__dict__)


@dataclass
class _PageReader:
    page: PageObject
    number: int
    glyphs: list[Glyph] = field(default_factory=list)
    # Fonts and forms are keyed by the object, not the name: a form's /F1 can be another font
    # than the page's /F1.
    fonts: dict[Any, _FontMetrics | None] = field(default_factory=dict)
    form_operations: dict[Any, list[Any]] = field(default_factory=dict)
    open_forms: list[Any] = field(default_factory=list)
    form_draws: int = 0
    shows_text_cache: dict[Any, bool] = field(default_factory=dict)
    # Corners of the glyphs shown in a clipping render mode in the current text object.
    text_clip: list[tuple[float, float]] = field(default_factory=list)

    def page_resources(self) -> Any:
        resources = self.page.get("/Resources")
        return resources.get_object() if resources is not None else None

    @staticmethod
    def _entry(resources: Any, kind: str, name: str) -> tuple[Any, Any]:
        group = resources.get(kind) if resources is not None else None
        return _lookup(group.get_object() if group is not None else None, name)

    def font(self, name: str, resources: Any) -> _FontMetrics | None:
        key, font_dict = self._entry(resources, "/Font", name)
        if key is None:
            return None
        return self.font_object(key, font_dict, name)

    def font_object(self, key: Any, font_dict: Any, name: str) -> _FontMetrics | None:
        if font_dict is None:
            return None
        if key not in self.fonts:
            self.fonts[key] = _font_metrics(name, font_dict)
        return self.fonts[key]

    def graphics_state(self, name: str, resources: Any, state: _GraphicsState) -> None:
        """The parts of an /ExtGState that change text: its /Font, a font and a size, set as
        Tf would set them, so every font check applies."""
        _, entry = self._entry(resources, "/ExtGState", name)
        chosen = entry.get("/Font") if entry is not None else None
        if chosen is None:
            return
        reference, size = chosen[0], chosen[1]
        if isinstance(reference, IndirectObject):
            key: Any = ("object", reference.idnum, reference.generation)
        else:
            key = ("direct", id(entry), "/Font")
        state.font_name = f"{name} /Font"
        state.font = self.font_object(key, reference.get_object(), state.font_name)
        state.size = float(size)

    def show(self, raw: bytes, state: _GraphicsState, tm: Matrix) -> Matrix:
        font = state.font
        if font is None:
            raise _Hold(Trigger.MISSING_FONT, f"text shown in font {state.font_name or '(none)'}")
        if font.problem is not None:
            raise _Hold(*font.problem)
        step = 2 if font.two_byte else 1
        for start in range(0, len(raw) - step + 1, step):
            code = int.from_bytes(raw[start : start + step], "big")
            width = font.width(code) / 1000
            to_user = multiply(tm, state.ctm)
            a, b, c, d, _, _ = to_user
            tolerance = 1e-6 * max(abs(a), abs(d), 1e-9)
            if abs(b) > tolerance or abs(c) > tolerance or a <= 0 or d <= 0 or state.size <= 0:
                raise _Hold(
                    Trigger.ROTATED_TEXT,
                    f"text matrix {[round(v, 3) for v in (a, b, c, d)]} at size {state.size}",
                )
            advance = width * state.size * state.scaling
            bottom = font.descent * state.size + state.rise
            x0, y0 = _apply(to_user, 0.0, bottom)
            x1, y1 = _apply(to_user, advance, bottom + state.size)
            if state.render_mode in CLIP_MODES:
                self.text_clip += [(x0, y0), (x1, y1)]
            if state.render_mode not in INVISIBLE_MODES and _inside(
                state.clip, (x0 + x1) / 2, (y0 + y1) / 2
            ):
                baseline = _apply(to_user, 0.0, state.rise)[1]
                self.glyphs.append(Glyph(font.text(code), self.number, x0, y0, x1, y1, baseline))
            # Word spacing applies only to the single-byte code 32 (PDF 32000-1, 9.3.3).
            spacing = state.char_spacing + (state.word_spacing if step == 1 and code == 32 else 0)
            tm = multiply((1, 0, 0, 1, (width * state.size + spacing) * state.scaling, 0), tm)
        return tm

    def read(self) -> list[Glyph]:
        contents = self.page.get_contents()
        if contents is not None:
            self.run(contents.operations, self.page_resources(), _GraphicsState())
        self.check_annotations()
        return self.glyphs

    def check_annotations(self) -> None:
        """Annotations are drawn by viewers, not by the page's content, and are not read. One
        holds the page when its appearance shows text, or when a viewer may draw text from
        its entries with or without an appearance: a form field with a text value, its own or
        inherited, or a free-text note with contents. A link, or any annotation that draws no
        text, passes."""
        annotations = self.page.get("/Annots")
        for item in annotations.get_object() if annotations is not None else []:
            annotation = item.get_object()
            kind = str(annotation.get("/Subtype", "/Annot")).removeprefix("/")
            if _viewer_text(annotation, kind):
                raise _Hold(Trigger.ANNOTATION_TEXT, f"a {kind} annotation has text a viewer draws")
            appearance = annotation.get("/AP")
            appearance = appearance.get_object() if appearance is not None else None
            if appearance is None or "/N" not in appearance:
                continue
            key, normal = _lookup(appearance, "/N")
            # /N is one stream, or a dictionary of streams, one per state (a check box).
            streams = (
                [(key, normal)]
                if isinstance(normal, StreamObject)
                else [_lookup(normal, state) for state in normal]
            )
            for state_key, stream in streams:
                if not isinstance(stream, StreamObject):
                    continue
                resources = stream.get("/Resources")
                resources = (
                    resources.get_object() if resources is not None else self.page_resources()
                )
                if self.shows_text(state_key, stream, resources):
                    raise _Hold(Trigger.ANNOTATION_TEXT, f"a {kind} annotation shows text")

    def check_pattern(self, name: str, resources: Any) -> None:
        """A tiling pattern's cell is drawn by the viewer as fill and is not read; one that
        shows text holds the page."""
        key, pattern = self._entry(resources, "/Pattern", name)
        if pattern is None or pattern.get("/PatternType") != 1:
            return
        own = pattern.get("/Resources")
        own = own.get_object() if own is not None else self.page_resources()
        if self.shows_text(key, pattern, own):
            raise _Hold(Trigger.PATTERN_TEXT, f"tiling pattern {name} shows text")

    def shows_text(self, key: Any, stream: Any, resources: Any) -> bool:
        """Whether a content stream shows text, itself or through a form or tiling pattern
        it draws. Each object is looked at once, so cycles and fan-out cost nothing extra."""
        if key in self.shows_text_cache:
            return self.shows_text_cache[key]
        self.shows_text_cache[key] = False
        found = False
        for operands, operator in ContentStream(stream, self.page.pdf).operations:
            if operator in TEXT_OPERATORS:
                found = True
            elif operator == b"Do" and operands:
                inner_key, inner = self._entry(resources, "/XObject", str(operands[0]))
                if inner is not None and inner.get("/Subtype") == "/Form":
                    found = self.shows_text(inner_key, inner, _own_resources(inner, resources))
            elif operator in (b"scn", b"SCN") and operands and isinstance(operands[-1], NameObject):
                inner_key, inner = self._entry(resources, "/Pattern", str(operands[-1]))
                if inner is not None and inner.get("/PatternType") == 1:
                    found = self.shows_text(inner_key, inner, _own_resources(inner, resources))
            if found:
                break
        self.shows_text_cache[key] = found
        return found

    def run(self, operations: list[Any], resources: Any, state: _GraphicsState) -> None:
        stack: list[_GraphicsState] = []
        tm = line_matrix = IDENTITY
        # The points of the path being built, on the page, and whether W or W* will make it
        # the clip when it is painted.
        path: list[tuple[float, float]] = []
        clips = False
        for operands, operator in operations:
            match operator:
                case b"q":
                    stack.append(state.copy())
                case b"Q":
                    if stack:
                        state = stack.pop()
                case b"cm":
                    state.ctm = multiply(_matrix(operands), state.ctm)
                case b"BT":
                    tm = line_matrix = IDENTITY
                    self.text_clip = []
                case b"ET":
                    if self.text_clip:
                        state.clip = _intersect(state.clip, _bounds(self.text_clip))
                    self.text_clip = []
                case b"Tf":
                    state.font_name = str(operands[0])
                    state.font = self.font(state.font_name, resources)
                    state.size = float(operands[1])
                case b"Tc":
                    state.char_spacing = float(operands[0])
                case b"Tw":
                    state.word_spacing = float(operands[0])
                case b"Tz":
                    state.scaling = float(operands[0]) / 100
                case b"TL":
                    state.leading = float(operands[0])
                case b"Ts":
                    state.rise = float(operands[0])
                case b"Tr":
                    state.render_mode = int(operands[0])
                case b"Td" | b"TD":
                    if operator == b"TD":
                        state.leading = -float(operands[1])
                    move = (1.0, 0.0, 0.0, 1.0, float(operands[0]), float(operands[1]))
                    tm = line_matrix = multiply(move, line_matrix)
                case b"Tm":
                    tm = line_matrix = _matrix(operands)
                case b"T*":
                    tm = line_matrix = multiply((1, 0, 0, 1, 0, -state.leading), line_matrix)
                case b"Tj":
                    tm = self.show(_bytes(operands[0]), state, tm)
                case b"'" | b'"':
                    if operator == b'"':
                        state.word_spacing = float(operands[0])
                        state.char_spacing = float(operands[1])
                    tm = line_matrix = multiply((1, 0, 0, 1, 0, -state.leading), line_matrix)
                    tm = self.show(_bytes(operands[-1]), state, tm)
                case b"TJ":
                    tm = self.show_array(operands[0], state, tm)
                case b"scn" | b"SCN":
                    if operands and isinstance(operands[-1], NameObject):
                        self.check_pattern(str(operands[-1]), resources)
                case b"m" | b"l" | b"c" | b"v" | b"y":
                    numbers = [float(value) for value in operands]
                    for x, y in zip(numbers[0::2], numbers[1::2], strict=True):
                        path.append(_apply(state.ctm, x, y))
                case b"re":
                    x, y, width, height = (float(value) for value in operands)
                    for cx, cy in (
                        (x, y),
                        (x + width, y),
                        (x, y + height),
                        (x + width, y + height),
                    ):
                        path.append(_apply(state.ctm, cx, cy))
                case b"W" | b"W*":
                    clips = True
                case b"n" | b"S" | b"s" | b"f" | b"F" | b"f*" | b"B" | b"B*" | b"b" | b"b*":
                    if clips and path:
                        state.clip = _intersect(state.clip, _bounds(path))
                    path, clips = [], False
                case b"gs":
                    self.graphics_state(str(operands[0]), resources, state)
                case b"Do":
                    key, xobject = self._entry(resources, "/XObject", str(operands[0]))
                    # Images carry no text and are passed over.
                    if xobject is not None and xobject.get("/Subtype") == "/Form":
                        self.draw_form(str(operands[0]), key, xobject, state)
                case _:
                    pass

    def draw_form(self, name: str, key: Any, form: Any, state: _GraphicsState) -> None:
        """Runs a form as if wrapped in q and Q, with its /Matrix applied first. A form with
        no /Resources uses the page's."""
        if key in self.open_forms:
            raise _Hold(
                Trigger.FORM_CYCLE, f"form {name} draws itself, directly or through another"
            )
        self.form_draws += 1
        if self.form_draws > MAX_FORM_DRAWS:
            raise _Hold(Trigger.FORM_LIMIT, f"more than {MAX_FORM_DRAWS} form draws on the page")
        if len(self.open_forms) >= MAX_FORM_DEPTH:
            raise _Hold(Trigger.FORM_LIMIT, f"forms nested more than {MAX_FORM_DEPTH} deep")
        inner = state.copy()
        inner.ctm = multiply(_matrix(form.get("/Matrix", IDENTITY)), state.ctm)
        if "/BBox" in form:
            left, bottom, right, top = (float(value) for value in form["/BBox"])
            corners = [(left, bottom), (right, bottom), (left, top), (right, top)]
            box = _bounds([_apply(inner.ctm, x, y) for x, y in corners])
            inner.clip = _intersect(inner.clip, box)
        resources = form.get("/Resources")
        resources = resources.get_object() if resources is not None else self.page_resources()
        if key not in self.form_operations:
            self.form_operations[key] = ContentStream(form, self.page.pdf).operations
        self.open_forms.append(key)
        try:
            self.run(self.form_operations[key], resources, inner)
        finally:
            self.open_forms.pop()

    def show_array(self, items: ArrayObject, state: _GraphicsState, tm: Matrix) -> Matrix:
        for item in items:
            if isinstance(item, int | float):
                shift = -float(item) / 1000 * state.size * state.scaling
                tm = multiply((1, 0, 0, 1, shift, 0), tm)
            else:
                tm = self.show(_bytes(item), state, tm)
        return tm


def _bounds(points: list[tuple[float, float]]) -> Box:
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return min(xs), min(ys), max(xs), max(ys)


def _intersect(clip: Box | None, box: Box) -> Box:
    """The clip within the clip, which may be empty: a box with no area keeps nothing."""
    if clip is None:
        return box
    left, bottom = max(clip[0], box[0]), max(clip[1], box[1])
    return left, bottom, max(left, min(clip[2], box[2])), max(bottom, min(clip[3], box[3]))


def _inside(clip: Box | None, x: float, y: float) -> bool:
    if clip is None:
        return True
    return clip[0] - CLIP_TOLERANCE <= x <= clip[2] + CLIP_TOLERANCE and (
        clip[1] - CLIP_TOLERANCE <= y <= clip[3] + CLIP_TOLERANCE
    )


def _lookup(group: Any, name: str) -> tuple[Any, Any]:
    """The named entry and a key for it: its object number when it has one, else its place
    in this dictionary."""
    if group is None or name not in group:
        return None, None
    raw = group.raw_get(name)
    if isinstance(raw, IndirectObject):
        key: Any = ("object", raw.idnum, raw.generation)
    else:
        key = ("direct", id(group), name)
    return key, raw.get_object()


def _viewer_text(annotation: Any, kind: str) -> bool:
    if kind == "FreeText":
        # /RC, the rich-text form, is drawn by some viewers even when /Contents is empty.
        return _has_text(annotation.get("/Contents")) or _has_text(annotation.get("/RC"))
    if kind != "Widget":
        return False
    entries = _field_entries(annotation)
    if entries is None:
        return True
    value = entries.get("/V")
    if _has_text(value):
        return True
    if entries.get("/FT") != "/Ch":
        return False
    # A list box's selection may be an array of strings.
    if isinstance(value, ArrayObject) and any(_has_text(item) for item in value):
        return True
    # A list box draws its options as text whatever is chosen; a combo box shows nothing
    # until something is.
    options = entries.get("/Opt")
    return (
        not int(entries.get("/Ff") or 0) & COMBO_FLAG
        and isinstance(options, ArrayObject)
        and any(_option_text(option) for option in options)
    )


def _field_entries(annotation: Any) -> dict[str, Any] | None:
    """The field entries a viewer draws from, each its own or the nearest parent's; None when
    the /Parent chain runs past MAX_FIELD_DEPTH."""
    found: dict[str, Any] = {}
    node = annotation
    for _ in range(MAX_FIELD_DEPTH):
        for key in FIELD_KEYS:
            if key not in found and key in node:
                entry = node.get(key)
                found[key] = entry.get_object() if entry is not None else None
        parent = node.get("/Parent")
        if parent is None:
            return found
        node = parent.get_object()
    return None


def _option_text(option: Any) -> bool:
    """An option is its text, or a pair of export value and the text shown."""
    option = option.get_object()
    if isinstance(option, ArrayObject):
        return any(_has_text(part) for part in option)
    return _has_text(option)


def _has_text(value: Any) -> bool:
    """A non-empty text string or text stream; a check box's name value or a signature's
    dictionary is not."""
    value = value.get_object() if value is not None else None
    if isinstance(value, StreamObject):
        return bool(value.get_data().strip())
    return isinstance(value, (TextStringObject, ByteStringObject)) and bool(value.strip())


def _own_resources(item: Any, inherited: Any) -> Any:
    resources = item.get("/Resources")
    return resources.get_object() if resources is not None else inherited


def _matrix(operands: list[Any]) -> Matrix:
    a, b, c, d, e, f = (float(value) for value in operands)
    return (a, b, c, d, e, f)


def _bytes(value: object) -> bytes:
    # pypdf decodes a string such as <0032> to text as it parses. original_bytes gives the
    # codes back; get_original_bytes() would add a UTF-16 byte order mark to them.
    if isinstance(value, TextStringObject | ByteStringObject):
        return value.original_bytes
    return b""


def read_glyphs(source: str | Path | bytes) -> TextLayer:
    """Every failure inside is caught here, once, and becomes a page the reader holds."""
    try:
        reader = PdfReader(io.BytesIO(source) if isinstance(source, bytes) else source)
        pages = list(reader.pages)
    except Exception as error:
        return TextLayer(0, (), (Unreadable(None, Trigger.PARSE_ERROR, type(error).__name__),))
    glyphs: list[Glyph] = []
    unreadable: list[Unreadable] = []
    for number, page in enumerate(pages, start=1):
        try:
            glyphs.extend(_PageReader(page, number).read())
        except _Hold as hold:
            unreadable.append(Unreadable(number, hold.trigger, hold.detail))
        except Exception as error:
            unreadable.append(Unreadable(number, Trigger.PARSE_ERROR, type(error).__name__))
    return TextLayer(len(pages), tuple(glyphs), tuple(unreadable))


def normalize(text: str) -> str:
    """Ligature glyphs such as "ﬁ" read as their letters."""
    return unicodedata.normalize("NFKC", text)


@dataclass(frozen=True)
class Word:
    page: int
    glyphs: tuple[Glyph, ...]

    @property
    def text(self) -> str:
        return "".join(normalize(glyph.text) for glyph in self.glyphs)

    @property
    def x0(self) -> float:
        return min(glyph.x0 for glyph in self.glyphs)

    @property
    def x1(self) -> float:
        return max(glyph.x1 for glyph in self.glyphs)

    @property
    def y0(self) -> float:
        return min(glyph.y0 for glyph in self.glyphs)

    @property
    def y1(self) -> float:
        return max(glyph.y1 for glyph in self.glyphs)


@dataclass(frozen=True)
class Line:
    page: int
    baseline: float
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)


def lines(glyphs: Iterable[Glyph]) -> list[Line]:
    """Groups glyphs into lines by baseline, then into words at spaces and at gaps.

    Position decides, not the order glyphs were drawn in, so a whole-line run with table
    columns comes apart into the same words as one run per cell.
    """
    by_page: dict[int, list[Glyph]] = {}
    for glyph in glyphs:
        by_page.setdefault(glyph.page, []).append(glyph)
    result: list[Line] = []
    for page in sorted(by_page):
        clusters: list[list[Glyph]] = []
        for glyph in sorted(by_page[page], key=lambda g: (-g.baseline, g.x0)):
            anchor = clusters[-1][0] if clusters else None
            if anchor is not None and abs(anchor.baseline - glyph.baseline) <= LINE_TOLERANCE * max(
                anchor.size, glyph.size
            ):
                clusters[-1].append(glyph)
            else:
                clusters.append([glyph])
        for cluster in clusters:
            words = _words(page, sorted(cluster, key=lambda g: g.x0))
            if words:
                result.append(Line(page=page, baseline=cluster[0].baseline, words=tuple(words)))
    return result


def _words(page: int, glyphs: list[Glyph]) -> list[Word]:
    words: list[Word] = []
    current: list[Glyph] = []
    for glyph in glyphs:
        if not normalize(glyph.text).strip():
            if current:
                words.append(Word(page, tuple(current)))
            current = []
            continue
        if current and glyph.x0 - current[-1].x1 > WORD_GAP * glyph.size:
            words.append(Word(page, tuple(current)))
            current = []
        current.append(glyph)
    if current:
        words.append(Word(page, tuple(current)))
    return words
