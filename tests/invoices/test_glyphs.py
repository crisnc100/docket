from pathlib import Path

import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth

from docket.corpus import pdf
from docket.invoices.glyphs import Line, Word, lines, read_glyphs

WILD = Path(__file__).resolve().parents[2] / "corpus" / "invoices" / "wild"


def _line(file: str, containing: str) -> Line:
    found = [line for line in lines(read_glyphs(WILD / file).glyphs) if containing in line.text]
    assert len(found) == 1, [line.text for line in found]
    return found[0]


def _word(line: Line, text: str) -> Word:
    matches = [word for word in line.words if word.text == text]
    assert len(matches) == 1, line.text
    return matches[0]


def test_quartz_whole_line_run_splits_into_table_columns():
    # cgtexttopdf draws each text line as one Tj, table columns and all.
    source = next(
        row for row in (WILD / "quartz-1.txt").read_text().splitlines() if "PIG-AR-300" in row
    )
    line = _line("quartz-1.pdf", "PIG-AR-300")
    assert [word.text for word in line.words] == source.split()
    # Monaco advances 600/1000 of the size, and the page adds Tc 0.0001: at 12 pt each
    # column is (0.6 + 0.0001) * 12 = 7.2012 pt.
    for text in ("PIG-AR-300", "12", "46.50", "558.00"):
        expected = 16.6 + source.index(text) * 7.2012
        assert _word(line, text).x0 == pytest.approx(expected, abs=0.001)


def test_quartz_offset_in_cm_and_size_in_matrix():
    # The page moves each line with `1 0 0 1 16.6 0 cm`, sets Tf to 1 and puts 12 in Tm.
    glyphs = read_glyphs(WILD / "quartz-1.pdf").glyphs
    assert min(glyph.x0 for glyph in glyphs) == pytest.approx(16.6, abs=0.001)
    assert {round(glyph.size, 3) for glyph in glyphs} == {12.0}


def test_appkit_right_tab_stop_lands_on_the_right_margin():
    # quartz-2.rtf sets a right tab stop at 10080 twips from a 54 pt margin: 54 + 504.
    line = _line("quartz-2.pdf", "QOI-3317")
    assert _word(line, "QOI-3317").x1 == pytest.approx(558.0, abs=0.05)
    sizes = {round(glyph.size, 3) for glyph in line.words[0].glyphs}
    assert sizes == {10.0}


def test_ligature_glyph_reads_as_its_letters():
    line = _line("quartz-2.pdf", "Interiors INVOICE")
    assert [word.text for word in line.words][:3] == ["Quillon", "Office", "Interiors"]


@pytest.mark.parametrize(
    "text,x0,x1",
    [
        # Boxes poppler 26.04 reports for chrome-1.pdf (pdftotext -bbox). Chrome places each
        # glyph with Td, so the right edge comes only from the subset font's /W widths.
        ("KRF-20817", 517.02, 569.25),
        ("PO-24017", 522.94, 569.25),
        ("$152.00", 527.11, 563.24),
    ],
)
def test_subset_font_widths_come_from_descendant_w(text, x0, x1):
    words = [
        word for line in lines(read_glyphs(WILD / "chrome-1.pdf").glyphs) for word in line.words
    ]
    word = next(word for word in words if word.text == text)
    assert (word.x0, word.x1) == (pytest.approx(x0, abs=0.05), pytest.approx(x1, abs=0.05))


def test_hex_string_codes_are_read_without_a_byte_order_mark():
    assert not [
        glyph for glyph in read_glyphs(WILD / "chrome-1.pdf").glyphs if "\ufeff" in glyph.text
    ]


def test_standard_14_widths_match_reportlab_metrics(tmp_path):
    # docket.corpus.pdf draws Helvetica 10 at x 40 without embedding it or writing /Widths.
    path = tmp_path / "standard.pdf"
    path.write_bytes(pdf(["Invoice total 1,234.50"]))
    line = lines(read_glyphs(path).glyphs)[0]
    amount = _word(line, "1,234.50")
    assert amount.x0 == pytest.approx(40 + stringWidth("Invoice total ", "Helvetica", 10), abs=0.01)
    assert amount.x1 == pytest.approx(
        40 + stringWidth("Invoice total 1,234.50", "Helvetica", 10), abs=0.01
    )


def test_page_without_text_has_no_glyphs(tmp_path):
    path = tmp_path / "empty.pdf"
    path.write_bytes(pdf([], empty=True))
    assert read_glyphs(path).glyphs == ()
