# Invoice field eval: blind

24 invoices. Boxes judged by text inside the box, by pdftotext version 26.04.0.

## blind

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| All header fields | 262 | 312 | 83.97% | 79.5% to 87.6% |
| `vendor_name` | 24 | 24 | 100.00% | 86.2% to 100.0% |
| `remit_to` | 15 | 24 | 62.50% | 42.7% to 78.8% |
| `tax_id` | 18 | 24 | 75.00% | 55.1% to 88.0% |
| `invoice_number` | 18 | 24 | 75.00% | 55.1% to 88.0% |
| `invoice_date` | 22 | 24 | 91.67% | 74.2% to 97.7% |
| `due_date` | 18 | 24 | 75.00% | 55.1% to 88.0% |
| `po_number` | 24 | 24 | 100.00% | 86.2% to 100.0% |
| `currency` | 24 | 24 | 100.00% | 86.2% to 100.0% |
| `subtotal` | 15 | 24 | 62.50% | 42.7% to 78.8% |
| `tax` | 18 | 24 | 75.00% | 55.1% to 88.0% |
| `shipping` | 24 | 24 | 100.00% | 86.2% to 100.0% |
| `total` | 18 | 24 | 75.00% | 55.1% to 88.0% |
| `bank_account` | 24 | 24 | 100.00% | 86.2% to 100.0% |
| Line items, four columns | 27 | 54 | 50.00% | 37.1% to 62.9% |
| Line SKU | 27 | 34 | 79.41% | 63.2% to 89.6% |
| Boxes | 340 | 349 | 97.42% | 95.2% to 98.6% |

Lines read that are not on the invoice: 0.

Values wrong at `checked`: 0.

Pages held as `unreadable_text`: none.

Misses listed in the JSON report: 86.
