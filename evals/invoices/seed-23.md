# Invoice field eval: seed-23

160 invoices. Boxes judged by overlap with the gold box of at least 0.5.

## A-E

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| All header fields | 1768 | 1768 | 100.00% | 99.8% to 100.0% |
| `vendor_name` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `remit_to` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `tax_id` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `invoice_number` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `invoice_date` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `due_date` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `po_number` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `currency` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `subtotal` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `tax` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `shipping` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `total` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| `bank_account` | 136 | 136 | 100.00% | 97.2% to 100.0% |
| Line items, four columns | 558 | 558 | 100.00% | 99.3% to 100.0% |
| Line SKU | 558 | 558 | 100.00% | 99.3% to 100.0% |
| Boxes | 4059 | 4059 | 100.00% | 99.9% to 100.0% |

Lines read that are not on the invoice: 0.

Values wrong at `checked`: 0.

## F

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| All header fields | 260 | 260 | 100.00% | 98.5% to 100.0% |
| `vendor_name` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `remit_to` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `tax_id` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `invoice_number` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `invoice_date` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `due_date` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `po_number` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `currency` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `subtotal` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `tax` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `shipping` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `total` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| `bank_account` | 20 | 20 | 100.00% | 83.9% to 100.0% |
| Line items, four columns | 165 | 165 | 100.00% | 97.7% to 100.0% |
| Line SKU | 165 | 165 | 100.00% | 97.7% to 100.0% |
| Boxes | 1011 | 1011 | 100.00% | 99.6% to 100.0% |

Lines read that are not on the invoice: 0.

Values wrong at `checked`: 0.

## Floors (seed 23, layouts A to E)

- header_fields_each_at_least_98: PASS
- line_items_at_least_97: PASS
- boxes_at_least_95: PASS

Scans: 4 of 4 read as `no_text_layer` with no fields.

Pages held as `unreadable_text`: none.

Misses listed in the JSON report: 0.
