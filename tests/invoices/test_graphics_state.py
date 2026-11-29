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
        # Two clips intersect: what lies outside either is drawn nowhere.
        (b"60 690 200 30 re W n 0 0 10 10 re W n", "Shown"),
        # The clip is part of the graphics state, so Q ends it.
        (b"0 0 10 10 re W n Q q", "HiddenShown"),
    ],
    ids=["outside the clip", "inside the clip", "two clips", "restored by Q"],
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


def _held(pdf: bytes) -> tuple[Trigger, str]:
    layer = read_glyphs(pdf)
    assert layer.glyphs == ()
    [unreadable] = layer.unreadable
    return unreadable.trigger, unreadable.detail


@pytest.mark.parametrize(
    "clip",
    [
        b"60 690 50 30 re 150 690 50 30 re W n",
        b"60 690 200 30 re 100 695 50 10 re W* n",
        b"60 690 m 260 690 l 260 720 l 160 740 60 740 60 720 c h W n",
        b"60 690 m 260 690 l 260 720 l 160 740 60 740 60 720 c h W* n",
        b"60 690 m 260 690 l 160 740 l h W n",
        b"60 690 m 260 690 l 260 690 l 260 720 l h W n",
        b"W n",
        b"0.7071 0.7071 -0.7071 0.7071 300 400 cm 0 0 100 100 re W n",
    ],
    ids=[
        "two rectangles apart",
        "a rectangle with a hole, even-odd",
        "a curve",
        "a curve, even-odd",
        "a triangle",
        "a rectangle missing a corner",
        "an empty path",
        "a rectangle turned on the page",
    ],
)
def test_a_clip_that_is_not_one_rectangle_on_the_page_axes_holds_the_page(clip):
    content = b"q " + clip + b" BT /F1 12 Tf 72 700 Td (Hidden) Tj ET Q"
    assert _held(build([page(content)]))[0] == Trigger.CLIP_COMPLEX


def test_a_rectangle_turned_a_quarter_is_still_a_rectangle_on_the_page():
    # Turned by 90 degrees, the rectangle covers x 60 to 260 and y 690 to 720 on the page;
    # the second cm turns back, so the text is upright.
    clip = b"0 1 -1 0 0 0 cm 690 -260 30 200 re W n 0 -1 1 0 0 0 cm"
    content = b"q " + clip + b" BT /F1 12 Tf 72 700 Td (Hidden) Tj ET Q"
    content += b" BT /F1 12 Tf 72 600 Td (Shown) Tj ET"
    assert _text(build([page(content)])) == "HiddenShown"


@pytest.mark.parametrize("mode", [4, 5, 6, 7])
def test_text_shown_as_a_clip_holds_the_page(mode):
    content = f"q BT /F1 12 Tf {mode} Tr 72 700 Td (Clip) Tj ET Q".encode()
    content += b" BT /F1 12 Tf 72 600 Td (Shown) Tj ET"
    assert _held(build([page(content)]))[0] == Trigger.CLIP_COMPLEX


def test_a_form_box_turned_on_the_page_holds_the_page():
    form = stream(
        b"BT /F1 12 Tf 10 10 Td (Text) Tj ET",
        "/Type /XObject /Subtype /Form /BBox [0 0 100 100] "
        "/Matrix [0.7071 0.7071 -0.7071 0.7071 300 400] "
        f"/Resources << /Font << /F1 {HELVETICA} >> >>",
    )
    assert _held(build([page(b"/X1 Do", xobjects="/X1 5 0 R")], [form]))[0] == (
        Trigger.CLIP_COMPLEX
    )


def _amount_under(clip: bytes) -> bytes:
    # Helvetica at 12 pt: "1500.00" runs from x 72 to 115.37, its "1" from 72 to 78.67.
    content = b"q " + clip + b" BT /F1 12 Tf 72 700 Td (1500.00) Tj ET Q"
    return build([page(content)])


def test_a_glyph_cut_by_more_than_a_point_holds_the_page():
    trigger, detail = _held(_amount_under(b"75 690 200 30 re W n"))
    assert trigger == Trigger.CLIP_PARTIAL
    assert "3.00 pt" in detail


def test_the_last_glyph_cut_by_more_than_a_point_holds_the_page():
    assert _held(_amount_under(b"60 690 54.17 30 re W n"))[0] == Trigger.CLIP_PARTIAL


def test_a_glyph_cut_by_a_fraction_of_a_point_is_read_whole():
    # Chrome sets right-aligned amounts up to 0.70 pt past their clip.
    assert _text(_amount_under(b"60 690 54.87 30 re W n")) == "1500.00"


def test_a_glyph_wholly_outside_the_clip_is_not_read():
    assert _text(_amount_under(b"79 690 200 30 re W n")) == "500.00"


@pytest.mark.parametrize(
    ("x", "expected"),
    [(400, None), (100, "1500.00")],
    ids=["outside the crop box", "inside it"],
)
def test_the_crop_box_clips_the_page(x, expected):
    content = f"BT /F1 12 Tf {x} 700 Td (1500.00) Tj ET".encode()
    layer = read_glyphs(build([page(content, entries="/CropBox [0 0 300 792]")]))
    assert layer.unreadable == ()
    text = "".join(glyph.text for glyph in layer.glyphs)
    assert (text or None) == expected


def test_text_across_the_crop_box_edge_holds_the_page():
    content = b"BT /F1 12 Tf 283 700 Td (1500.00) Tj ET"
    pdf = build([page(content, entries="/CropBox [0 0 300 792]")])
    assert _held(pdf)[0] == Trigger.CLIP_PARTIAL
