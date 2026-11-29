import pytest

from docket.invoices.glyphs import Trigger, lines, read_glyphs
from tests.invoices.pdfs import HELVETICA, build, page, stream

SHOW = b"BT /F1 12 Tf 72 700 Td (Total 42.00) Tj ET"
WIDTHS = " ".join(["500"] * 95)
DESCRIPTOR = b"<< /Type /FontDescriptor /FontName /Mystery /Flags 32 /Ascent 700 /Descent -200 >>"


def _texts(pdf: bytes) -> list[str]:
    return [line.text for line in lines(read_glyphs(pdf).glyphs)]


def _trigger(pdf: bytes) -> Trigger:
    layer = read_glyphs(pdf)
    assert layer.glyphs == ()
    [unreadable] = layer.unreadable
    return unreadable.trigger


def test_measured_font_reads_with_no_trigger():
    pdf = build([page(SHOW)])
    assert _texts(pdf) == ["Total 42.00"]
    assert read_glyphs(pdf).unreadable == ()


@pytest.mark.parametrize(
    "fonts,objects,trigger",
    [
        ("/F9 " + HELVETICA, [], Trigger.MISSING_FONT),
        (
            "/F1 << /Type /Font /Subtype /Type3 /FontBBox [0 0 1000 1000] "
            "/FontMatrix [0.001 0 0 0.001 0 0] /CharProcs << >> /FirstChar 32 /LastChar 126 "
            f"/Widths [{WIDTHS}] /Encoding /WinAnsiEncoding >>",
            [],
            Trigger.TYPE3_FONT,
        ),
        (
            "/F1 << /Type /Font /Subtype /Type0 /BaseFont /Demo /Encoding /Identity-V "
            "/DescendantFonts [<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Demo "
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>] >>",
            [],
            Trigger.UNSUPPORTED_CMAP,
        ),
        (
            "/F1 << /Type /Font /Subtype /MMType1 /BaseFont /Demo /Encoding /WinAnsiEncoding >>",
            [],
            Trigger.UNSUPPORTED_FONT,
        ),
        (
            # No /Encoding and no ToUnicode: the codes are glyph ids with no known text.
            "/F1 << /Type /Font /Subtype /TrueType /BaseFont /Mystery /FirstChar 32 "
            f"/LastChar 126 /Widths [{WIDTHS}] /FontDescriptor 5 0 R >>",
            [DESCRIPTOR],
            Trigger.UNMAPPED_CODE,
        ),
        (
            # A named encoding, but no /Widths and not one of the standard 14.
            "/F1 << /Type /Font /Subtype /Type1 /BaseFont /Mystery /Encoding /WinAnsiEncoding "
            "/FontDescriptor 5 0 R >>",
            [DESCRIPTOR],
            Trigger.MISSING_WIDTH,
        ),
    ],
)
def test_fonts_outside_what_was_measured_hold_the_page(fonts, objects, trigger):
    assert _trigger(build([page(SHOW, fonts=fonts)], objects)) == trigger


def test_differences_codes_need_a_tounicode_entry():
    fonts = (
        "/F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << "
        "/BaseEncoding /WinAnsiEncoding /Differences [84 /bullet] >> >>"
    )
    # "T" (84) is redefined, so its text is unknown; "o" keeps WinAnsi's.
    assert _trigger(build([page(SHOW, fonts=fonts)])) == Trigger.UNMAPPED_CODE
    other = build([page(b"BT /F1 12 Tf 72 700 Td (oil 4.00) Tj ET", fonts=fonts)])
    assert _texts(other) == ["oil 4.00"]


@pytest.mark.parametrize(
    "matrix",
    [b"0 1 -1 0 300 400", b"1 0 0.3 1 72 700", b"-1 0 0 1 300 700", b"1 0 0 -1 72 700"],
    ids=["rotated", "skewed", "mirrored", "upside-down"],
)
def test_text_that_is_not_horizontal_holds_the_page(matrix):
    content = b"BT /F1 12 Tf " + matrix + b" Tm (Total 42.00) Tj ET"
    assert _trigger(build([page(content)])) == Trigger.ROTATED_TEXT


def test_flipped_page_with_flipped_text_reads_upright():
    # Chrome flips the page with cm and the text with Tm, so the two cancel out.
    content = b"1 0 0 -1 0 792 cm BT /F1 12 Tf 1 0 0 -1 72 92 Tm (Total 42.00) Tj ET"
    layer = read_glyphs(build([page(content)]))
    assert [line.text for line in lines(layer.glyphs)] == ["Total 42.00"]
    assert layer.glyphs[0].baseline == pytest.approx(700)


def test_text_inside_a_form_is_read_not_held():
    form = stream(
        b"BT /F1 12 Tf 72 72 Td (Account 9090117723346) Tj ET",
        f"/Type /XObject /Subtype /Form /BBox [0 0 612 792] /Resources << /Font << /F1 "
        f"{HELVETICA} >> >>",
    )
    pdf = build([page(SHOW + b" /X1 Do", xobjects="/X1 5 0 R")], [form])
    assert read_glyphs(pdf).unreadable == ()
    assert _texts(pdf) == ["Total 42.00", "Account 9090117723346"]


def test_an_image_is_passed_over():
    image = stream(
        b"\xff",
        "/Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray "
        "/BitsPerComponent 8",
    )
    content = b"q 40 0 0 40 72 720 cm /Im1 Do Q " + SHOW
    assert _texts(build([page(content, xobjects="/Im1 5 0 R")], [image])) == ["Total 42.00"]


def test_invisible_text_is_skipped():
    # The render mode is graphics state: it outlives ET, and Q restores it.
    # Mode 7 also makes its glyphs the clip at ET, so q and Q end that clip before the total.
    content = (
        b"q BT /F1 12 Tf 7 Tr 72 710 Td (Clip 88.88) Tj ET Q "
        b"BT /F1 12 Tf 3 Tr 72 720 Td (OCR 99.99) Tj 0 Tr ET "
        b"q 3 Tr Q " + SHOW
    )
    layer = read_glyphs(build([page(content)]))
    assert layer.unreadable == ()
    assert [line.text for line in lines(layer.glyphs)] == ["Total 42.00"]


def test_malformed_operator_holds_only_its_page():
    pdf = build([page(b"BT /F1 Tf ET"), page(SHOW)])
    layer = read_glyphs(pdf)
    assert layer.page_count == 2
    assert [(u.page, u.trigger) for u in layer.unreadable] == [(1, Trigger.PARSE_ERROR)]
    assert {glyph.page for glyph in layer.glyphs} == {2}


def test_a_file_that_will_not_open_has_no_pages():
    layer = read_glyphs(b"%PDF-1.7\nthis is not a PDF body")
    assert layer.page_count == 0
    assert [(u.page, u.trigger) for u in layer.unreadable] == [(None, Trigger.PARSE_ERROR)]
