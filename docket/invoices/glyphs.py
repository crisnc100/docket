"""Positioned glyphs, words and lines from a PDF's text layer, read with pypdf.

Each glyph is placed the way a viewer draws it, from the text matrix, the transformation
matrix and the font's widths. pypdf's own text visitor reports runs, and on files from
producers other than reportlab a run can be a whole line moved by `cm`, with `Tf 1` and the
real size in the matrix (builds/invoices/advisor-out.md, point A).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pypdf import PageObject, PdfReader
from pypdf.generic import ArrayObject, ByteStringObject, DictionaryObject, TextStringObject

# pypdf keeps its font parser private. It reads /Widths, /DescendantFonts /W and the
# standard-14 metrics, which is the width handling the plan asks for. A pypdf upgrade can
# move it, so tests/invoices/test_glyphs.py exercises each of the three paths.
from pypdf.generic._font import Font

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

# A gap wider than this share of the font size starts a new word. A space in common fonts
# is about 0.25 of the size; kerning moves letters by a few hundredths.
WORD_GAP = 0.15
# Glyphs whose baselines differ by less than this share of the size share a line.
LINE_TOLERANCE = 0.2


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
class _FontMetrics:
    two_byte: bool
    widths: dict[int, float]
    default_width: float
    descent: float
    encoding: dict[int, str] | None
    to_unicode: dict[str, str]

    def text(self, code: int) -> str:
        if self.two_byte:
            char = chr(code)
        elif self.encoding is not None and code in self.encoding:
            char = self.encoding[code]
        else:
            char = bytes((code,)).decode("latin-1")
        return self.to_unicode.get(char, char)


def _font_metrics(font_dict: DictionaryObject) -> _FontMetrics:
    font = Font.from_font_resource(font_dict)
    # Composite fonts are read as two-byte codes, which is Identity-H, the encoding Chrome and
    # most subsetting producers write. Other CMaps would need their code ranges parsed.
    two_byte = font_dict.get("/Subtype") == "/Type0"
    widths = {
        ord(key): float(value) for key, value in font.character_widths.items() if len(key) == 1
    }
    return _FontMetrics(
        two_byte=two_byte,
        widths=widths,
        default_width=float(font.character_widths.get("default", 0)),
        descent=float(font.font_descriptor.descent) / 1000,
        encoding=font.encoding if isinstance(font.encoding, dict) else None,
        to_unicode={
            key: value
            for key, value in font.character_map.items()
            if isinstance(key, str) and isinstance(value, str)
        },
    )


@dataclass
class _GraphicsState:
    ctm: Matrix = IDENTITY
    font: _FontMetrics | None = None
    size: float = 0.0
    char_spacing: float = 0.0
    word_spacing: float = 0.0
    scaling: float = 1.0
    leading: float = 0.0
    rise: float = 0.0

    def copy(self) -> _GraphicsState:
        return _GraphicsState(**self.__dict__)


@dataclass
class _PageReader:
    page: PageObject
    number: int
    glyphs: list[Glyph] = field(default_factory=list)
    fonts: dict[str, _FontMetrics] = field(default_factory=dict)

    def font(self, name: str) -> _FontMetrics | None:
        if name not in self.fonts:
            resources = self.page.get("/Resources")
            font_dicts = resources.get_object().get("/Font") if resources is not None else None
            font_dict = font_dicts.get_object().get(name) if font_dicts is not None else None
            if font_dict is None:
                return None
            self.fonts[name] = _font_metrics(font_dict.get_object())
        return self.fonts[name]

    def show(self, raw: bytes, state: _GraphicsState, tm: Matrix) -> Matrix:
        font = state.font
        if font is None:
            return tm
        step = 2 if font.two_byte else 1
        for start in range(0, len(raw) - step + 1, step):
            code = int.from_bytes(raw[start : start + step], "big")
            width = font.widths.get(code, font.default_width) / 1000
            to_user = multiply(tm, state.ctm)
            advance = width * state.size * state.scaling
            bottom = font.descent * state.size + state.rise
            corners = [
                _apply(to_user, x, y) for x in (0.0, advance) for y in (bottom, bottom + state.size)
            ]
            xs = [corner[0] for corner in corners]
            ys = [corner[1] for corner in corners]
            self.glyphs.append(
                Glyph(
                    text=font.text(code),
                    page=self.number,
                    x0=min(xs),
                    y0=min(ys),
                    x1=max(xs),
                    y1=max(ys),
                    baseline=_apply(to_user, 0.0, state.rise)[1],
                )
            )
            # Word spacing applies only to the single-byte code 32 (PDF 32000-1, 9.3.3).
            spacing = state.char_spacing + (state.word_spacing if step == 1 and code == 32 else 0)
            tm = multiply((1, 0, 0, 1, (width * state.size + spacing) * state.scaling, 0), tm)
        return tm

    def read(self) -> list[Glyph]:
        contents = self.page.get_contents()
        if contents is None:
            return []
        state = _GraphicsState()
        stack: list[_GraphicsState] = []
        tm = line_matrix = IDENTITY
        for operands, operator in contents.operations:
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
                case b"Tf":
                    state.font = self.font(str(operands[0]))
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
                case _:
                    pass
        return self.glyphs

    def show_array(self, items: ArrayObject, state: _GraphicsState, tm: Matrix) -> Matrix:
        for item in items:
            if isinstance(item, int | float):
                shift = -float(item) / 1000 * state.size * state.scaling
                tm = multiply((1, 0, 0, 1, shift, 0), tm)
            else:
                tm = self.show(_bytes(item), state, tm)
        return tm


def _matrix(operands: list[Any]) -> Matrix:
    a, b, c, d, e, f = (float(value) for value in operands)
    return (a, b, c, d, e, f)


def _bytes(value: object) -> bytes:
    # pypdf decodes a string such as <0032> to text as it parses. original_bytes gives the
    # codes back; get_original_bytes() would add a UTF-16 byte order mark to them.
    if isinstance(value, TextStringObject | ByteStringObject):
        return value.original_bytes
    return b""


def read_glyphs(source: str | Path | PdfReader) -> list[Glyph]:
    reader = source if isinstance(source, PdfReader) else PdfReader(source)
    glyphs: list[Glyph] = []
    for number, page in enumerate(reader.pages, start=1):
        glyphs.extend(_PageReader(page, number).read())
    return glyphs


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
