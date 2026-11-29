"""Measures pypdf (docket/invoices/glyphs.py) against pdfminer.six on the wild invoices.

    uv run --with pdfminer.six==20260107 python builds/invoices/measure_libraries.py

pdfminer.six is not a project dependency, so it comes in only for this run. Poppler's
pdftotext must be on PATH: it is the judge, a third reader independent of both libraries.
A box passes when the text pdftotext finds inside it equals the expected text.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from docket.invoices.glyphs import Glyph, Line, lines, normalize, read_glyphs

ROOT = Path(__file__).resolve().parents[2]
WILD = ROOT / "corpus" / "invoices" / "wild"
CORPUS_SAMPLE = ROOT / "corpus" / "seed-11" / "doc-0001-clean.pdf"
# The crop is pulled in by this much on the left and right, so a box that ends exactly
# where the next character starts does not pick that character up.
INSET = 0.25
TRAILING = ".,;:)"


def pdfminer_glyphs(path: Path) -> list[Glyph]:
    from pdfminer.converter import PDFPageAggregator
    from pdfminer.layout import LTChar, LTContainer
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage

    manager = PDFResourceManager()
    # No layout analysis: the same line and word grouping runs on both libraries' glyphs.
    device = PDFPageAggregator(manager, laparams=None)
    interpreter = PDFPageInterpreter(manager, device)
    glyphs: list[Glyph] = []

    def walk(item: Any, number: int) -> None:
        if isinstance(item, LTChar):
            glyphs.append(
                Glyph(item.get_text(), number, item.x0, item.y0, item.x1, item.y1, item.matrix[5])
            )
        elif isinstance(item, LTContainer):
            for child in item:
                walk(child, number)

    with path.open("rb") as handle:
        for number, page in enumerate(PDFPage.get_pages(handle), start=1):
            interpreter.process_page(page)
            walk(device.get_result(), number)
    return glyphs


def visitor_glyphs(path: Path) -> list[Glyph]:
    """The control: pypdf's text visitor taken at its word, without the plan's handling.

    Each run starts at the text matrix's origin, uses the size given to Tf, and spreads its
    characters at half that size each. If the judge passes this, the judge is too lenient.
    """
    glyphs: list[Glyph] = []
    for number, page in enumerate(PdfReader(path).pages, start=1):

        def visit(
            text: str, cm: Any, tm: Any, font: Any, size: float, number: int = number
        ) -> None:
            x, y = float(tm[4]), float(tm[5])
            for index, char in enumerate(text.replace("\n", "")):
                left = x + index * size / 2
                glyphs.append(
                    Glyph(char, number, left, y - 0.2 * size, left + size / 2, y + 0.8 * size, y)
                )

        page.extract_text(visitor_text=visit)
    return glyphs


LIBRARIES: dict[str, Callable[[Path], list[Glyph]]] = {
    "pypdf": lambda pdf: list(read_glyphs(pdf).glyphs),
    "pdfminer.six": pdfminer_glyphs,
    "control": visitor_glyphs,
}


def crop(pdf: Path, page: int, height: float, box: tuple[float, float, float, float]) -> str:
    x0, y0, x1, y1 = box
    left, width = x0 + INSET, max(x1 - x0 - 2 * INSET, 0.1)
    # pdftotext takes whole pixels, so it runs at 720 dpi: one pixel is a tenth of a point.
    args = [
        "pdftotext", "-q", "-r", "720", "-f", str(page), "-l", str(page),
        "-x", str(round(left * 10)), "-y", str(round((height - y1) * 10)),
        "-W", str(max(round(width * 10), 1)), "-H", str(max(round((y1 - y0) * 10), 1)),
        str(pdf), "-",
    ]  # fmt: skip
    output = subprocess.run(args, capture_output=True, text=True, check=True).stdout
    return " ".join(normalize(output).split())


@dataclass(frozen=True)
class Hit:
    page: int
    box: tuple[float, float, float, float]


def find(line: Line, printed: str) -> list[Hit]:
    """Every place the printed text sits on the line, bounded by spaces or trailing punctuation."""
    chars: list[tuple[str, Glyph | None]] = []
    for index, word in enumerate(line.words):
        if index:
            chars.append((" ", None))
        for glyph in word.glyphs:
            chars.extend((char, glyph) for char in normalize(glyph.text))
    text = "".join(char for char, _ in chars)
    target = " ".join(normalize(printed).split())
    hits: list[Hit] = []
    start = text.find(target)
    while start >= 0:
        end = start + len(target)
        before = start == 0 or text[start - 1] == " "
        after = end == len(text) or text[end] == " " or text[end] in TRAILING
        if before and after:
            matched = [glyph for _, glyph in chars[start:end] if glyph is not None]
            box = (
                min(g.x0 for g in matched),
                min(g.y0 for g in matched),
                max(g.x1 for g in matched),
                max(g.y1 for g in matched),
            )
            hits.append(Hit(line.page, box))
        start = text.find(target, start + 1)
    return hits


def parts(printed: str | list[str] | None) -> list[str]:
    if printed is None:
        return []
    return printed if isinstance(printed, list) else [printed]


@dataclass
class ValueResult:
    name: str
    part: str
    hits: int
    passed: int
    crops: list[str]

    @property
    def ok(self) -> bool:
        return self.hits > 0 and self.passed == self.hits


def measure_values(
    pdf: Path, heights: dict[int, float], all_lines: list[Line], label: dict[str, Any]
) -> list[ValueResult]:
    jobs: list[tuple[str, str, list[Hit]]] = []
    for name, field in label["fields"].items():
        for part in parts(field["printed"]):
            hits = [hit for line in all_lines for hit in find(line, part)]
            jobs.append((name, part, hits))
    for number, item in enumerate(label["lines"], start=1):
        first = parts(item["description"]["printed"])[0]
        rows = [line for line in all_lines if find(line, first)]
        for name in ("sku", "description", "quantity", "unit_price", "amount"):
            for index, part in enumerate(parts(item[name]["printed"])):
                # A wrapped description's later lines sit below the row, not on it.
                scope = all_lines if index else rows
                hits = [hit for line in scope for hit in find(line, part)]
                jobs.append((f"line {number} {name}", part, hits))
    results: list[ValueResult] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name, part, hits in jobs:
            crops = list(pool.map(lambda h: crop(pdf, h.page, heights[h.page], h.box), hits))
            expected = " ".join(normalize(part).split())
            passed = sum(1 for text in crops if text == expected)
            results.append(ValueResult(name, part, len(hits), passed, crops))
    return results


def measure_words(pdf: Path, heights: dict[int, float], all_lines: list[Line]) -> tuple[int, int]:
    words = [(line.page, word) for line in all_lines for word in line.words]

    def check(item: tuple[int, Any]) -> bool:
        page, word = item
        box = (word.x0, min(g.y0 for g in word.glyphs), word.x1, max(g.y1 for g in word.glyphs))
        return crop(pdf, page, heights[page], box) == word.text

    with ThreadPoolExecutor(max_workers=8) as pool:
        passed = sum(pool.map(check, words))
    return passed, len(words)


def agreement(first: list[Glyph], second: list[Glyph]) -> tuple[int, int, int]:
    """Glyphs both libraries place within 0.1 pt on each edge and the baseline, same text."""
    pool: dict[tuple[int, str], list[Glyph]] = {}
    for glyph in second:
        if normalize(glyph.text).strip():
            pool.setdefault((glyph.page, normalize(glyph.text)), []).append(glyph)
    visible = [g for g in first if normalize(g.text).strip()]
    matched = 0
    for glyph in visible:
        candidates = pool.get((glyph.page, normalize(glyph.text)), [])
        for index, other in enumerate(candidates):
            if (
                abs(other.x0 - glyph.x0) <= 0.1
                and abs(other.x1 - glyph.x1) <= 0.1
                and abs(other.baseline - glyph.baseline) <= 0.1
            ):
                del candidates[index]
                matched += 1
                break
    return matched, len(visible), sum(1 for g in second if normalize(g.text).strip())


def timed(reader: Callable[[Path], list[Glyph]], pdf: Path) -> tuple[list[Glyph], float]:
    best = float("inf")
    glyphs: list[Glyph] = []
    for _ in range(3):
        started = time.perf_counter()
        glyphs = reader(pdf)
        best = min(best, time.perf_counter() - started)
    return glyphs, best * 1000


def describe(pdf: Path) -> dict[str, Any]:
    """What the producer wrote, read straight from the content stream."""
    reader = PdfReader(pdf)
    shows = 0
    longest = 0
    sizes: set[float] = set()
    moved_by_cm = 0
    forms = 0
    render_modes = 0
    font_kinds: set[str] = set()
    for page in reader.pages:
        resources: Any = page["/Resources"].get_object()
        fonts = resources.get("/Font", {})
        two_byte = {}
        for name, ref in fonts.items():
            font = ref.get_object()
            two_byte[name] = font.get("/Subtype") == "/Type0"
            if font.get("/Subtype") == "/Type3":
                font_kinds.add("Type3")
            elif font.get("/Subtype") == "/Type0":
                font_kinds.add("composite, /W widths")
            elif "/Widths" in font:
                font_kinds.add("simple, /Widths")
            else:
                font_kinds.add("standard 14, no widths")
        contents = page.get_contents()
        if contents is None:
            continue
        current = ""
        for operands, operator in contents.operations:
            if operator == b"cm" and (float(operands[4]) or float(operands[5])):
                moved_by_cm += 1
            elif operator == b"Do":
                xobject = resources.get("/XObject", {}).get(operands[0])
                forms += int(
                    xobject is not None and xobject.get_object().get("/Subtype") == "/Form"
                )
            elif operator == b"Tr":
                render_modes += 1
            elif operator == b"Tf":
                current = str(operands[0])
                sizes.add(round(float(operands[1]), 2))
            elif operator in (b"Tj", b"TJ", b"'", b'"'):
                shows += 1
                step = 2 if two_byte.get(current) else 1
                items = operands[0] if operator == b"TJ" else [operands[-1]]
                codes = sum(len(i.original_bytes) for i in items if hasattr(i, "original_bytes"))
                longest = max(longest, codes // step)
    return {
        "pages": len(reader.pages),
        "shows": shows,
        "longest": longest,
        "tf_sizes": sorted(sizes),
        "moved_by_cm": moved_by_cm,
        "forms_drawn": forms,
        "tr_operators": render_modes,
        "fonts": sorted(font_kinds),
        "unreadable": [f"{u.page}:{u.trigger}" for u in read_glyphs(pdf).unreadable],
    }


def main() -> None:
    labels = json.loads((WILD / "labels.json").read_text())["invoices"]
    summary: list[dict[str, Any]] = []
    failures: list[str] = []
    for label in labels:
        pdf = WILD / label["file"]
        heights = {
            number: float(page.mediabox.height)
            for number, page in enumerate(PdfReader(pdf).pages, start=1)
        }
        read: dict[str, list[Glyph]] = {}
        for library, reader in LIBRARIES.items():
            glyphs, millis = timed(reader, pdf)
            read[library] = glyphs
            all_lines = lines(glyphs)
            values = measure_values(pdf, heights, all_lines, label)
            words_ok, words = measure_words(pdf, heights, all_lines)
            summary.append(
                {
                    "file": label["file"],
                    "producer": label["producer"],
                    "library": library,
                    "values": len(values),
                    "found": sum(1 for v in values if v.hits),
                    "boxes_ok": sum(1 for v in values if v.ok),
                    "words": words,
                    "words_ok": words_ok,
                    "millis": millis,
                }
            )
            for value in values:
                if not value.ok and library != "control":
                    failures.append(
                        f"{label['file']} {library} {value.name}: {value.part!r} "
                        f"hits={value.hits} crops={value.crops}"
                    )
        matched, ours, theirs = agreement(read["pypdf"], read["pdfminer.six"])
        summary.append(
            {"file": label["file"], "agreement": (matched, ours, theirs), **describe(pdf)}
        )
    # One reportlab file from the property corpus covers the standard-14 width path.
    heights = {1: float(PdfReader(CORPUS_SAMPLE).pages[0].mediabox.height)}
    sample: dict[str, list[Glyph]] = {}
    for library, reader in LIBRARIES.items():
        glyphs, millis = timed(reader, CORPUS_SAMPLE)
        sample[library] = glyphs
        words_ok, words = measure_words(CORPUS_SAMPLE, heights, lines(glyphs))
        summary.append(
            {
                "file": "seed-11/doc-0001-clean.pdf",
                "producer": "reportlab",
                "library": library,
                "values": 0,
                "found": 0,
                "boxes_ok": 0,
                "words": words,
                "words_ok": words_ok,
                "millis": millis,
            }
        )
    summary.append(
        {
            "file": "seed-11/doc-0001-clean.pdf",
            "agreement": agreement(sample["pypdf"], sample["pdfminer.six"]),
            **describe(CORPUS_SAMPLE),
        }
    )
    json.dump({"summary": summary, "failures": failures}, sys.stdout, indent=2, default=str)
    print()


if __name__ == "__main__":
    main()
