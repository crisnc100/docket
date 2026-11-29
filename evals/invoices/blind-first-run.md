# Invoice field eval: blind

24 invoices. Boxes judged by text inside the box, by pdftotext version 26.04.0.

## blind

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| All header fields | 204 | 312 | 65.38% | 60.0% to 70.5% |
| `vendor_name` | 12 | 24 | 50.00% | 31.4% to 68.6% |
| `remit_to` | 6 | 24 | 25.00% | 12.0% to 44.9% |
| `tax_id` | 18 | 24 | 75.00% | 55.1% to 88.0% |
| `invoice_number` | 6 | 24 | 25.00% | 12.0% to 44.9% |
| `invoice_date` | 21 | 24 | 87.50% | 69.0% to 95.7% |
| `due_date` | 15 | 24 | 62.50% | 42.7% to 78.8% |
| `po_number` | 18 | 24 | 75.00% | 55.1% to 88.0% |
| `currency` | 24 | 24 | 100.00% | 86.2% to 100.0% |
| `subtotal` | 3 | 24 | 12.50% | 4.3% to 31.0% |
| `tax` | 18 | 24 | 75.00% | 55.1% to 88.0% |
| `shipping` | 24 | 24 | 100.00% | 86.2% to 100.0% |
| `total` | 15 | 24 | 62.50% | 42.7% to 78.8% |
| `bank_account` | 24 | 24 | 100.00% | 86.2% to 100.0% |
| Line items, four columns | 13 | 54 | 24.07% | 14.6% to 37.0% |
| Line SKU | 13 | 27 | 48.15% | 30.7% to 66.0% |
| Boxes | 207 | 212 | 97.64% | 94.6% to 99.0% |

Lines read that are not on the invoice: 0.

Pages held as `unreadable_text`: none.

Misses listed in the JSON report: 154.
