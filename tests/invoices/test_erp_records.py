import json
from pathlib import Path

import pytest

from docket.invoices.corpus import generate
from docket.invoices.erp_data import load_erp
from docket.invoices.field_eval import with_records


def _records(vendor_ids=("V-2001",), po_numbers=("PO-26001",)) -> dict:
    vendor = {
        "legal_name": "Larkspur Hydraulic Supply LLC",
        "tax_id": "00-5550123",
        "remit_to": "410 Millrace Road, Fenwick Hollow, PA 19099",
        "currency": "USD",
        "locale": "en-US",
        "terms": "Net 30",
        "bank_account": "5520018840193",
    }
    order = {
        "vendor_id": vendor_ids[0],
        "currency": "USD",
        "status": "open",
        "freight": "20.00",
        "lines": [
            {
                "line": 1,
                "sku": "LH-HF-0812",
                "description": "Hose fitting, 1/2 in NPT, steel",
                "ordered": 200,
                "unit_price": "15.50",
                "received": 150,
            }
        ],
    }
    return {
        "vendors": [{"id": vendor_id, **vendor} for vendor_id in vendor_ids],
        "purchase_orders": [{"number": number, **order} for number in po_numbers],
    }


def _write(tmp_path: Path, records: dict) -> Path:
    path = tmp_path / "erp_records.json"
    path.write_text(json.dumps(records))
    return path


def test_a_sets_own_records_add_to_the_erp_and_change_nothing_else(tmp_path):
    base = load_erp()
    merged = with_records(base, _write(tmp_path, _records()))
    assert merged.vendor("V-2001").legal_name == "Larkspur Hydraulic Supply LLC"
    assert merged.order("PO-26001").lines[0].quantity == 200
    assert merged.open_to_bill("PO-26001", 1) == 150
    assert len(merged.vendors) == len(base.vendors) + 1
    assert merged.vendor("V-1001") == base.vendor("V-1001")
    assert load_erp().model_dump() == base.model_dump()
    for seed in (21, 23):
        output = tmp_path / f"seed-{seed}"
        generate(seed, output, base)
        committed = Path(f"corpus/invoices/seed-{seed}/digests.json")
        assert json.loads((output / "digests.json").read_text()) == json.loads(
            committed.read_text()
        )


@pytest.mark.parametrize(
    ("records", "clash"),
    [
        (_records(vendor_ids=("V-1001",)), "V-1001"),
        (_records(po_numbers=("PO-24017",)), "PO-24017"),
        (_records(vendor_ids=("V-2001", "V-2001")), "V-2001"),
    ],
    ids=["vendor already in the ERP", "PO already in the ERP", "vendor repeated in the file"],
)
def test_an_id_clash_fails_loudly(tmp_path, records, clash):
    with pytest.raises(ValueError, match=clash):
        with_records(load_erp(), _write(tmp_path, records))
