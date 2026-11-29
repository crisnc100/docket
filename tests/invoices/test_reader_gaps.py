from docket.invoices.erp_data import load_erp
from docket.invoices.reader import Level, read_invoice
from tests.invoices.pdfs import build, page

ERP = load_erp()


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _invoice(*cells: tuple[float, float, str], size: float = 10) -> bytes:
    """One page with each (x, y, text) drawn in Helvetica at the given size."""
    content = " ".join(
        f"BT /F1 {size} Tf {x} {y} Td ({_escape(text)}) Tj ET" for x, y, text in cells
    ).encode("latin-1")
    return build([page(content)])


def _bank(*cells: tuple[float, float, str]):
    reading = read_invoice(_invoice((72, 740, "Orrin & Vale Electrical Supply"), *cells), ERP)
    return reading.fields["bank_account"], [found.value for found in reading.bank_accounts], reading


def test_an_account_ending_its_sentence_is_read():
    # libreoffice-6's sentence, with a full stop after the account.
    found, accounts, _ = _bank(
        (72, 300, "Pay by ACH to Second Demo Savings, routing 000000115, account 9090117723346.")
    )
    assert (found.value, found.level) == ("9090117723346", Level.READ)
    assert found.text == "9090117723346"
    assert accounts == ["9090117723346"]


def test_a_spaced_iban_is_read_and_what_follows_is_left_behind():
    found, _, _ = _bank(
        (72, 300, "Pay to Demo Hansabank, IBAN DE00 5001 0000 0099 1230 44, BIC DEMODEFFXXX.")
    )
    assert found.value == "DE00500100000099123044"
    assert found.text == "DE00 5001 0000 0099 1230 44"


def test_an_account_wrapped_to_the_next_line_is_read():
    found, _, _ = _bank(
        (72, 300, "ACH: First Demo Bank, routing 000000107, account"),
        (72, 288, "1407733008816"),
    )
    assert found.value == "1407733008816"


def test_something_else_after_an_account_label_is_not_an_account():
    found, accounts, reading = _bank((72, 300, "Customer account"), (72, 288, "DDC-0042"))
    assert found.level == Level.NOT_FOUND
    assert accounts == []
    assert reading.bank_wording == ["account"]


def test_every_account_is_reported_not_only_the_first():
    found, accounts, _ = _bank(
        (72, 300, "Account 330100474821"),
        (72, 200, "New bank details from 1 December: account 9090117723346"),
    )
    assert found.value == "330100474821"
    assert accounts == ["330100474821", "9090117723346"]


def test_bank_wording_with_no_account_read_is_reported():
    found, accounts, reading = _bank((72, 300, "Please pay by wire to the account on file."))
    assert found.level == Level.NOT_FOUND
    assert accounts == []
    assert reading.bank_wording == ["account", "wire"]
    assert reading.to_json()["bank"] == {"wording": ["account", "wire"], "accounts": []}


def test_an_invoice_with_no_bank_wording_reports_none():
    _, _, reading = _bank((72, 300, "Thank you for your business."))
    assert reading.bank_wording == []
