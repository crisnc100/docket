import time
from pathlib import Path

import pytest

from docket.invoices.glyphs import MAX_FORM_DEPTH, Trigger, lines, read_glyphs
from tests.invoices.pdfs import HELVETICA, build, page, stream

WILD = Path("corpus/invoices/wild")
COURIER = "<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"


def _form(
    content: bytes,
    resources: str | None = None,
    matrix: str | None = None,
    bbox: str = "0 0 612 792",
) -> bytes:
    entries = f"/Type /XObject /Subtype /Form /BBox [{bbox}]"
    if matrix:
        entries += f" /Matrix [{matrix}]"
    if resources is not None:
        entries += f" /Resources {resources}"
    return stream(content, entries)


def _held(pdf: bytes) -> tuple[Trigger, float]:
    started = time.perf_counter()
    layer = read_glyphs(pdf)
    elapsed = time.perf_counter() - started
    assert layer.glyphs == ()
    [unreadable] = layer.unreadable
    return unreadable.trigger, elapsed


def test_text_in_a_form_is_placed_with_its_matrix_and_the_page_state_comes_back():
    # The form moves its text by its /Matrix and sets character spacing; after Do the page
    # draws again with its own state, as if the form had been wrapped in q and Q.
    # The text sits on the form's origin, so its box reaches 5 pt below it for the glyphs'
    # descent and still clips everything else.
    form = _form(
        b"BT /F1 10 Tf 5 Tc 0 0 Td (AB) Tj ET",
        resources=f"<< /Font << /F1 {HELVETICA} >> >>",
        matrix="1 0 0 1 100 300",
        bbox="0 -5 612 792",
    )
    content = b"q 1 0 0 1 20 0 cm /X1 Do Q BT /F1 10 Tf 72 700 Td (AB) Tj ET"
    layer = read_glyphs(build([page(content, xobjects="/X1 5 0 R")], [form]))
    assert layer.unreadable == ()
    inside, outside = sorted(lines(layer.glyphs), key=lambda line: line.baseline)
    placed = [glyph for word in inside.words for glyph in word.glyphs]
    after = [glyph for word in outside.words for glyph in word.glyphs]
    assert inside.baseline == pytest.approx(300)
    assert placed[0].x0 == pytest.approx(120)
    # Helvetica "A" is 667/1000 wide; the form's 5 pt spacing follows it.
    assert placed[1].x0 == pytest.approx(120 + 6.67 + 5)
    assert after[1].x0 == pytest.approx(72 + 6.67)


def test_a_forms_own_font_is_not_confused_with_the_pages_font_of_the_same_name():
    form = _form(b"BT /F1 10 Tf 72 300 Td (AB) Tj ET", resources=f"<< /Font << /F1 {COURIER} >> >>")
    content = b"/X1 Do BT /F1 10 Tf 72 700 Td (AB) Tj ET"
    layer = read_glyphs(build([page(content, xobjects="/X1 5 0 R")], [form]))
    in_form = [glyph for glyph in layer.glyphs if glyph.baseline < 400]
    on_page = [glyph for glyph in layer.glyphs if glyph.baseline > 400]
    assert in_form[0].x1 - in_form[0].x0 == pytest.approx(6.0)  # Courier, 600/1000
    assert on_page[0].x1 - on_page[0].x0 == pytest.approx(6.67)  # Helvetica "A"


def test_a_form_with_no_resources_uses_the_pages():
    form = _form(b"BT /F1 12 Tf 72 300 Td (Account 330100474821) Tj ET")
    layer = read_glyphs(build([page(b"/X1 Do", xobjects="/X1 5 0 R")], [form]))
    assert layer.unreadable == ()
    assert [line.text for line in lines(layer.glyphs)] == ["Account 330100474821"]


def test_nested_forms_compose_their_matrices():
    inner = _form(
        b"BT /F1 12 Tf 0 0 Td (Total 42.00) Tj ET",
        resources=f"<< /Font << /F1 {HELVETICA} >> >>",
        matrix="1 0 0 1 0 50",
        bbox="0 -5 612 792",
    )
    outer = _form(b"/X2 Do", resources="<< /XObject << /X2 6 0 R >> >>", matrix="1 0 0 1 72 600")
    layer = read_glyphs(build([page(b"/X1 Do", xobjects="/X1 5 0 R")], [outer, inner]))
    [line] = lines(layer.glyphs)
    assert (line.text, line.baseline, line.words[0].x0) == ("Total 42.00", 650, 72)


def test_a_glyph_a_forms_box_cuts_holds_the_page():
    # The box starts 3 pt into the "1" of "1500.00", which is 6.67 pt wide at 12 pt.
    form = _form(
        b"BT /F1 12 Tf 0 0 Td (1500.00) Tj ET",
        resources=f"<< /Font << /F1 {HELVETICA} >> >>",
        matrix="1 0 0 1 72 300",
        bbox="3 -5 612 792",
    )
    trigger, _ = _held(build([page(b"/X1 Do", xobjects="/X1 5 0 R")], [form]))
    assert trigger == Trigger.CLIP_PARTIAL


def test_type3_inside_a_form_still_holds_the_page():
    type3 = (
        "<< /Type /Font /Subtype /Type3 /FontBBox [0 0 1000 1000] "
        "/FontMatrix [0.001 0 0 0.001 0 0] /CharProcs << >> /FirstChar 32 /LastChar 32 "
        "/Widths [500] /Encoding /WinAnsiEncoding >>"
    )
    form = _form(b"BT /F1 12 Tf 72 300 Td ( ) Tj ET", resources=f"<< /Font << /F1 {type3} >> >>")
    trigger, _ = _held(build([page(b"/X1 Do", xobjects="/X1 5 0 R")], [form]))
    assert trigger == Trigger.TYPE3_FONT


@pytest.mark.parametrize(
    "objects",
    [
        # A form that draws itself.
        [_form(b"/X1 Do", resources="<< /XObject << /X1 5 0 R >> >>")],
        # Two forms that draw each other.
        [
            _form(b"/X2 Do", resources="<< /XObject << /X2 6 0 R >> >>"),
            _form(b"/X1 Do", resources="<< /XObject << /X1 5 0 R >> >>"),
        ],
    ],
    ids=["self", "pair"],
)
def test_a_cycle_of_forms_holds_the_page_quickly(objects):
    trigger, elapsed = _held(build([page(b"/X1 Do", xobjects="/X1 5 0 R")], objects))
    assert trigger == Trigger.FORM_CYCLE
    assert elapsed < 2


def test_forms_ten_wide_and_six_deep_hold_the_page_quickly():
    # A million leaf draws if read in full; the draw cap stops it at 5,000.
    levels = 6
    objects = []
    for level in range(levels - 1):
        child = 5 + level + 1
        objects.append(_form(b"/X1 Do " * 10, resources=f"<< /XObject << /X1 {child} 0 R >> >>"))
    objects.append(_form(b"BT /F1 12 Tf 72 300 Td (leaf) Tj ET"))
    trigger, elapsed = _held(build([page(b"/X1 Do", xobjects="/X1 5 0 R")], objects))
    assert trigger == Trigger.FORM_LIMIT
    assert elapsed < 5


def test_a_chain_of_distinct_forms_deeper_than_the_limit_holds_the_page():
    count = MAX_FORM_DEPTH + 5
    objects = [
        _form(b"/X1 Do", resources=f"<< /XObject << /X1 {5 + index + 1} 0 R >> >>")
        for index in range(count - 1)
    ]
    objects.append(_form(b"BT /F1 12 Tf 72 300 Td (leaf) Tj ET"))
    trigger, _ = _held(build([page(b"/X1 Do", xobjects="/X1 5 0 R")], objects))
    assert trigger == Trigger.FORM_LIMIT


def _ordered(glyphs):
    return sorted(glyphs, key=lambda g: (g.page, round(-g.baseline, 2), round(g.x0, 2)))


def test_chrome_opacity_text_reads_the_same_as_without_it():
    # chrome-5 is chrome-1 with CSS opacity on its remit and ACH footer, which Chrome draws
    # inside a form XObject.
    plain = read_glyphs(WILD / "chrome-1.pdf")
    faded = read_glyphs(WILD / "chrome-5.pdf")
    assert faded.unreadable == ()
    assert [line.text for line in lines(faded.glyphs)] == [
        line.text for line in lines(plain.glyphs)
    ]
    assert "Account 330100474821" in [line.text for line in lines(faded.glyphs)][-1]
    for ours, theirs in zip(_ordered(faded.glyphs), _ordered(plain.glyphs), strict=True):
        assert (ours.text, ours.x0, ours.y0, ours.x1, ours.y1) == (
            theirs.text,
            pytest.approx(theirs.x0, abs=1e-6),
            pytest.approx(theirs.y0, abs=1e-6),
            pytest.approx(theirs.x1, abs=1e-6),
            pytest.approx(theirs.y1, abs=1e-6),
        )


def _annotation(subtype: str, appearance: str = "") -> str:
    ap = f" /AP << /N {appearance} >>" if appearance else ""
    return f"/Annots [<< /Type /Annot /Subtype /{subtype} /Rect [72 100 300 120]{ap} >>]"


def test_an_annotation_that_shows_text_holds_the_page():
    # A filled form field: its value is drawn by its appearance stream, not by the page.
    field = _form(
        b"BT /F1 10 Tf 2 4 Td (330100474821) Tj ET",
        resources=f"<< /Font << /F1 {HELVETICA} >> >>",
    )
    pdf = build(
        [
            page(
                b"BT /F1 12 Tf 72 700 Td (Total 42.00) Tj ET",
                entries=_annotation("Widget", "5 0 R"),
            )
        ],
        [field],
    )
    trigger, _ = _held(pdf)
    assert trigger == Trigger.ANNOTATION_TEXT


@pytest.mark.parametrize("appearance", ["", "5 0 R"], ids=["no appearance", "drawn box"])
def test_a_link_annotation_with_no_text_passes(appearance):
    box = _form(b"0 0 1 rg 0 0 228 20 re S")
    pdf = build(
        [
            page(
                b"BT /F1 12 Tf 72 700 Td (Total 42.00) Tj ET",
                entries=_annotation("Link", appearance),
            )
        ],
        [box],
    )
    layer = read_glyphs(pdf)
    assert layer.unreadable == ()
    assert [line.text for line in lines(layer.glyphs)] == ["Total 42.00"]


def _tiling(content: bytes) -> bytes:
    return stream(
        content,
        "/Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 20 20] "
        f"/XStep 20 /YStep 20 /Resources << /Font << /F1 {HELVETICA} >> >>",
    )


def test_a_tiling_pattern_that_shows_text_holds_the_page():
    pattern = _tiling(b"BT /F1 6 Tf 0 0 Td (PAID) Tj ET")
    content = b"/Pattern cs /P1 scn 0 0 612 792 re f BT /F1 12 Tf 72 700 Td (Total 42.00) Tj ET"
    trigger, _ = _held(build([page(content, patterns="/P1 5 0 R")], [pattern]))
    assert trigger == Trigger.PATTERN_TEXT


def test_a_tiling_pattern_without_text_passes():
    pattern = _tiling(b"0.9 g 0 0 10 10 re f")
    content = b"/Pattern cs /P1 scn 0 0 612 792 re f BT /F1 12 Tf 72 700 Td (Total 42.00) Tj ET"
    layer = read_glyphs(build([page(content, patterns="/P1 5 0 R")], [pattern]))
    assert layer.unreadable == ()
    assert [line.text for line in lines(layer.glyphs)] == ["Total 42.00"]


def _annotations(*entries: str) -> str:
    return (
        "/Annots ["
        + " ".join(f"<< /Type /Annot /Rect [72 100 300 120] {entry} >>" for entry in entries)
        + "]"
    )


TOTAL = b"BT /F1 12 Tf 72 700 Td (Total 42.00) Tj ET"


@pytest.mark.parametrize(
    ("annotation", "objects"),
    [
        ("/Subtype /Widget /FT /Tx /T (amount) /V (9,999.00)", []),
        ("/Subtype /Widget /Parent 5 0 R", [b"<< /FT /Tx /T (amount) /V (9,999.00) >>"]),
        ("/Subtype /Widget /Parent 5 0 R", [b"<< /T (loop) /Parent 5 0 R >>"]),
    ],
    ids=["own value", "inherited value", "parent cycle"],
)
def test_a_form_field_value_with_no_appearance_holds_the_page(annotation, objects):
    # A viewer draws the value itself when the field has no appearance stream.
    trigger, _ = _held(build([page(TOTAL, entries=_annotations(annotation))], objects))
    assert trigger == Trigger.ANNOTATION_TEXT


def test_a_free_text_note_with_no_appearance_holds_the_page():
    note = "/Subtype /FreeText /DA (/Helv 10 Tf 0 g) /Contents (New bank account 9090117723346)"
    trigger, _ = _held(build([page(TOTAL, entries=_annotations(note))]))
    assert trigger == Trigger.ANNOTATION_TEXT


@pytest.mark.parametrize(
    ("annotation", "objects"),
    [
        ("/Subtype /Widget /FT /Btn /T (paid) /V /Off", []),
        ("/Subtype /Widget /FT /Tx /T (memo) /V ()", []),
        ("/Subtype /Widget /Parent 5 0 R", [b"<< /FT /Tx /T (memo) >>"]),
        ("/Subtype /FreeText /DA (/Helv 10 Tf 0 g) /Contents ()", []),
        ("/Subtype /Text /Contents (Checked against the PO)", []),
    ],
    ids=["check box", "empty value", "no value anywhere", "empty note", "sticky note"],
)
def test_annotations_with_no_viewer_drawn_text_pass(annotation, objects):
    layer = read_glyphs(build([page(TOTAL, entries=_annotations(annotation))], objects))
    assert layer.unreadable == ()
    assert [line.text for line in lines(layer.glyphs)] == ["Total 42.00"]


@pytest.mark.parametrize(
    ("annotation", "objects", "held"),
    [
        ("/Subtype /Widget /FT /Ch /T (terms) /Opt [(Net 30) (Net 60)] /V [(Net 30)]", [], True),
        (
            "/Subtype /Widget /Parent 5 0 R /Opt [(Net 30) (Net 60)]",
            [b"<< /FT /Ch /T (terms) /V [(Net 30) (Net 60)] >>"],
            True,
        ),
        (
            "/Subtype /Widget /FT /Ch /Ff 131072 /T (terms) /Opt [(Net 30) (Net 60)] /V []",
            [],
            False,
        ),
    ],
    ids=["own selection", "inherited selection", "nothing selected in a combo box"],
)
def test_a_list_box_selection_holds_the_page(annotation, objects, held):
    layer = read_glyphs(build([page(TOTAL, entries=_annotations(annotation))], objects))
    if held:
        assert [item.trigger for item in layer.unreadable] == [Trigger.ANNOTATION_TEXT]
    else:
        assert layer.unreadable == ()


@pytest.mark.parametrize(
    ("rich_text", "held"),
    [("(<body><p>New bank account 9090117723346</p></body>)", True), ("()", False)],
    ids=["rich text", "empty rich text"],
)
def test_a_free_text_note_with_only_rich_text_holds_the_page(rich_text, held):
    note = f"/Subtype /FreeText /DA (/Helv 10 Tf 0 g) /Contents () /RC {rich_text}"
    layer = read_glyphs(build([page(TOTAL, entries=_annotations(note))]))
    if held:
        assert [item.trigger for item in layer.unreadable] == [Trigger.ANNOTATION_TEXT]
    else:
        assert layer.unreadable == ()


def test_a_list_box_with_options_and_nothing_selected_holds_the_page():
    # The options sit on the parent field, as they do for a field with widget kids.
    field = b"<< /FT /Ch /T (terms) /Opt [[(30) (Net 30)] [(60) (Net 60)]] >>"
    widget = "/Subtype /Widget /Parent 5 0 R"
    trigger, _ = _held(build([page(TOTAL, entries=_annotations(widget))], [field]))
    assert trigger == Trigger.ANNOTATION_TEXT


def test_a_combo_box_with_options_and_nothing_selected_passes():
    combo = "/Subtype /Widget /FT /Ch /Ff 131072 /T (terms) /Opt [(Net 30) (Net 60)]"
    layer = read_glyphs(build([page(TOTAL, entries=_annotations(combo))]))
    assert layer.unreadable == ()
    assert [line.text for line in lines(layer.glyphs)] == ["Total 42.00"]
