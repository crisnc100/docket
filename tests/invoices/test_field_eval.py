import json
from collections import Counter
from pathlib import Path

import pytest

from docket.invoices.field_eval import (
    HEADER_FIELDS,
    Cropper,
    _box_right,
    _score_fields,
    _score_lines,
    _score_scan,
    _Tally,
    _value_right,
)
from docket.invoices.reader import Found, Level, Reading
from scripts import reproduce_invoice_eval

UNLABELLED = {"printed": "Please pay $540.00", "value": "540.00", "labelled": False}
BY_ARITHMETIC = "placed by position; checked: subtotal + tax + shipping = total"


@pytest.mark.parametrize(
    ("found", "right"),
    [
        (Found.missing(), True),
        (Found("540.00", Level.CHECKED, BY_ARITHMETIC), True),
        (Found("500.00", Level.CHECKED, BY_ARITHMETIC), False),
        (Found("540.00", Level.READ, "label 'please pay'"), False),
        (
            Found("540.00", Level.CHECKED, "label; checked: the tax id on the vendor's record"),
            False,
        ),
    ],
    ids=[
        "not claimed",
        "right and checked by arithmetic",
        "wrong though checked",
        "right but only read",
        "checked by the ERP, not arithmetic",
    ],
)
def test_an_unlabelled_value_is_right_unclaimed_or_correct_and_checked_by_arithmetic(found, right):
    assert _value_right(UNLABELLED, found, "total") is right


BOXED = {"printed": "540.00", "value": "540.00", "boxes": [[1, 480, 500, 520, 512]]}
AT_GOLD = (480.0, 500.0, 520.0, 512.0)


@pytest.mark.parametrize(
    ("found", "right"),
    [
        (Found("540.00", Level.READ, "label", page=1, box=AT_GOLD), True),
        (Found("540.00", Level.READ, "label"), False),
        (Found("540.00", Level.READ, "label", page=2, box=AT_GOLD), False),
    ],
    ids=["the gold box", "no box", "a box on another page"],
)
def test_a_missing_box_or_one_on_the_wrong_page_is_a_miss(found, right):
    assert _box_right(BOXED, found, Path("x.pdf"), "0" * 64, None) is right


def test_a_missing_box_is_a_miss_when_crops_judge_the_box(tmp_path):
    cropper = Cropper("replay", tmp_path / "none.json")
    found = Found("540.00", Level.READ, "label")
    assert _box_right(BOXED, found, Path("x.pdf"), "0" * 64, cropper) is False


def test_nothing_printed_has_no_box_to_judge():
    nothing = {"printed": None, "value": None}
    assert _box_right(nothing, Found.missing(), Path("x.pdf"), "0" * 64, None) is None


def _wrong_at_checked(invoice: dict, reading: Reading) -> int:
    tally = _Tally()
    _score_fields(invoice, reading, tally, Counter(), [], Path("x.pdf"), "0" * 64, None)
    _score_lines(invoice, reading, tally, Counter(), [], Path("x.pdf"), "0" * 64, None)
    return tally.counts.get("wrong_at_checked", [0, 0])[1]


def _cell(value: str | None) -> dict:
    return {"printed": value, "value": value}


GOLD_LINE = {
    name: _cell(value)
    for name, value in zip(
        ("description", "quantity", "unit_price", "amount"),
        ("Bolt", "2", "5.00", "10.00"),
        strict=True,
    )
}


def _line(amount: Found) -> dict[str, Found]:
    return {
        "description": Found("Bolt", Level.READ, "table"),
        "quantity": Found("2", Level.CHECKED, "table"),
        "unit_price": Found("5.00", Level.CHECKED, "table"),
        "amount": amount,
        "sku": Found.missing(),
    }


@pytest.mark.parametrize(
    ("total", "lines", "count"),
    [
        (Found("540.00", Level.CHECKED, "label"), [_line(Found("10.00", Level.CHECKED, "t"))], 0),
        (Found("500.00", Level.CHECKED, "label"), [_line(Found("10.00", Level.CHECKED, "t"))], 1),
        (Found("500.00", Level.READ, "label"), [_line(Found("10.00", Level.CHECKED, "t"))], 0),
        (Found("540.00", Level.CHECKED, "label"), [_line(Found("12.00", Level.CHECKED, "t"))], 1),
        (
            Found("540.00", Level.CHECKED, "label"),
            [_line(Found("10.00", Level.CHECKED, "t")), _line(Found("10.00", Level.CHECKED, "t"))],
            3,
        ),
    ],
    ids=[
        "all right",
        "a wrong total at checked",
        "a wrong total only read",
        "a wrong line amount at checked",
        "a row not on the invoice",
    ],
)
def test_values_wrong_at_checked_are_counted(total, lines, count):
    invoice = {"file": "x.pdf", "fields": {"total": _cell("540.00")}, "lines": [GOLD_LINE]}
    fields = {name: Found.missing() for name in HEADER_FIELDS}
    reading = Reading([], None, {**fields, "total": total}, lines)
    assert _wrong_at_checked(invoice, reading) == count


def test_the_replay_fails_on_a_value_wrong_at_checked(tmp_path, monkeypatch):
    report = {"groups": {"wild": {"wrong_at_checked": 1}}}
    for name in ("seed-23", "wild", "blind", "blind-2"):
        (tmp_path / f"{name}.json").write_text(json.dumps(report))
    monkeypatch.setattr(reproduce_invoice_eval, "REPORTS", tmp_path)
    monkeypatch.setattr(reproduce_invoice_eval, "evaluate", lambda name, crops: report)
    with pytest.raises(SystemExit, match="wrong at checked on seed-23"):
        reproduce_invoice_eval.main()


def test_a_sku_not_read_is_not_also_a_box_miss():
    invoice = {
        "file": "x.pdf",
        "fields": {},
        "lines": [
            {
                **GOLD_LINE,
                "sku": {"printed": "OV-1", "value": "OV-1", "boxes": [[1, 50, 500, 90, 512]]},
            }
        ],
    }
    line = _line(Found("10.00", Level.CHECKED, "t"))
    reading = Reading([], None, {name: Found.missing() for name in HEADER_FIELDS}, [line])
    tally = _Tally()
    _score_lines(invoice, reading, tally, Counter(), [], Path("x.pdf"), "0" * 64, None)
    assert tally.counts["sku"] == [0, 1]
    assert "boxes" not in tally.counts


def test_a_value_checked_on_a_scan_is_wrong_at_checked():
    fields = {name: Found.missing() for name in HEADER_FIELDS}
    reading = Reading([], None, {**fields, "total": Found("540.00", Level.CHECKED, "label")})
    tally, scans = _Tally(), {"total": 0, "held_with_no_fields": 0}
    _score_scan(reading, tally, scans)
    assert tally.counts["wrong_at_checked"] == [0, 1]
    assert scans == {"total": 1, "held_with_no_fields": 0}
