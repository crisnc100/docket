import pytest

from docket.invoices.glyphs import Trigger, read_glyphs
from tests.invoices.pdfs import HELVETICA, build, page, stream

COURIER = "<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"
TYPE3 = (
    "<< /Type /Font /Subtype /Type3 /FontBBox [0 0 1000 1000] "
    "/FontMatrix [0.001 0 0 0.001 0 0] /CharProcs << >> /FirstChar 65 /LastChar 66 "
    "/Widths [500 500] /Encoding /WinAnsiEncoding >>"
)


def _text(pdf: bytes) -> str:
    layer = read_glyphs(pdf)
    assert layer.unreadable == ()
    return "".join(glyph.text for glyph in layer.glyphs)


@pytest.mark.parametrize(
    ("clip", "expected"),
    [
        (b"0 0 10 10 re W n", "Shown"),
        (b"60 690 200 30 re W n", "HiddenShown"),
        # A clip path with curves is kept as the box around its points.
        (b"60 690 m 260 690 l 260 720 l 160 740 60 740 60 720 c h W* n", "HiddenShown"),
        # Two clips intersect: what lies outside either is drawn nowhere.
        (b"60 690 200 30 re W n 0 0 10 10 re W n", "Shown"),
        # The clip is part of the graphics state, so Q ends it.
        (b"0 0 10 10 re W n Q q", "HiddenShown"),
    ],
    ids=["outside the clip", "inside the clip", "a curved clip", "two clips", "restored by Q"],
)
def test_text_a_clip_hides_is_not_read(clip, expected):
    content = b"q " + clip + b" BT /F1 12 Tf 72 700 Td (Hidden) Tj ET Q"
    content += b" BT /F1 12 Tf 72 600 Td (Shown) Tj ET"
    assert _text(build([page(content)])) == expected


@pytest.mark.parametrize(
    ("bbox", "expected"),
    [("0 0 50 50", "Shown"), ("0 0 612 792", "HiddenShown")],
    ids=["text outside the form's box", "text inside it"],
)
def test_a_forms_bounding_box_clips_its_text(bbox, expected):
    form = stream(
        b"BT /F1 12 Tf 72 700 Td (Hidden) Tj ET",
        f"/Type /XObject /Subtype /Form /BBox [{bbox}] "
        f"/Resources << /Font << /F1 {HELVETICA} >> >>",
    )
    content = b"/X1 Do BT /F1 12 Tf 72 600 Td (Shown) Tj ET"
    assert _text(build([page(content, xobjects="/X1 5 0 R")], [form])) == expected


def _with_graphics_state(content: bytes, font: str) -> bytes:
    resources = f"<< /Font << /F1 {HELVETICA} >> /ExtGState << /GS1 << /Font [5 0 R 24] >> >> >>"
    return build([(resources, content)], [font.encode()])


def test_a_font_set_through_an_extgstate_is_used():
    layer = read_glyphs(_with_graphics_state(b"BT /F1 12 Tf /GS1 gs 72 700 Td (AB) Tj ET", COURIER))
    assert layer.unreadable == ()
    first, second = layer.glyphs
    # Courier is 600/1000 wide at the 24 pt the ExtGState sets, not Helvetica at 12.
    assert first.x1 - first.x0 == pytest.approx(14.4)
    assert second.x0 == pytest.approx(72 + 14.4)
    assert first.size == pytest.approx(24)


def test_a_type3_font_set_through_an_extgstate_holds_the_page():
    layer = read_glyphs(_with_graphics_state(b"BT /F1 12 Tf /GS1 gs 72 700 Td (AB) Tj ET", TYPE3))
    assert layer.glyphs == ()
    [unreadable] = layer.unreadable
    assert unreadable.trigger == Trigger.TYPE3_FONT


@pytest.mark.parametrize(
    ("after", "expected"),
    [(b"72 600 Td (Hidden)", "Shown"), (b"72 700 Td (Inside)", "InsideShown")],
    ids=["outside the clip text", "on the clip text"],
)
def test_text_shown_in_a_clipping_mode_clips_what_follows(after, expected):
    # Mode 7 draws nothing and makes its glyphs the clip at ET, until Q.
    content = b"q BT /F1 12 Tf 7 Tr 72 700 Td (Clipping text) Tj ET BT 0 Tr /F1 12 Tf " + after
    content += b" Tj ET Q BT /F1 12 Tf 72 500 Td (Shown) Tj ET"
    assert _text(build([page(content)])) == expected
