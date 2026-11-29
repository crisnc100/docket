import pytest

from docket.invoices.field_eval import _value_right
from docket.invoices.reader import Found, Level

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
