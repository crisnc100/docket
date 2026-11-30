# Invoice outcome eval: blind

Invoice dates judged as of 2026-11-30. Each invoice is checked against the shipped ERP state alone. The mix is harder than a real accounts-payable inbox on purpose, so the share posted is not a forecast for real mail.

## Blind-1 (dev set)

Blind-1 (dev set), 24 invoices: posts 2 of the 16 that should post; holds 2 of the 8 that should be held for the right first reason; 0 wrong postings.

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| Posted without a person, correctly | 2 | 16 | 12.50% | 3.5% to 36.0% |
| Held for the right first reason | 2 | 8 | 25.00% | 7.1% to 59.1% |
| Duplicates, bank changes, currency mismatches and scans held | 2 | 2 | 100.00% | 34.2% to 100.0% |

Wrong postings: 0. Held for another first reason: 6. Should post but held: 14. Totals at `checked`: 9 of 24.

Posted correctly but with a line description that differs from the label: 0.

Why invoices that should post were held:

- `fields_missing` (Required fields not found): 10
- `no_po` (No PO): 2
- `total_unconfirmed` (Total not confirmed: other numbers on the page are not explained): 2

## Each invoice

| File | Expected | Decision | Outcome |
| --- | --- | --- | --- |
| chrome-a-1.pdf | posted | hold `fields_missing` | held should post |
| chrome-a-2.pdf | posted | hold `fields_missing` | held should post |
| chrome-a-3.pdf | held `bank_details_changed` | hold `fields_missing` | held wrong reason |
| chrome-b-1.pdf | posted | post | posted right |
| chrome-b-2.pdf | posted | post | posted right |
| chrome-b-3.pdf | held `price_variance` | hold `price_variance` | held right |
| chrome-c-1.pdf | posted | hold `fields_missing` | held should post |
| chrome-c-2.pdf | posted | hold `fields_missing` | held should post |
| chrome-c-3.pdf | held `totals_dont_add_up` | hold `fields_missing` | held wrong reason |
| libreoffice-d-1.pdf | posted | hold `no_po` | held should post |
| libreoffice-d-2.pdf | posted | hold `no_po` | held should post |
| libreoffice-d-3.pdf | held `bank_details_changed` | hold `bank_details_changed` | held right |
| libreoffice-e-1.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-e-2.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-e-3.pdf | held `qty_exceeds_received` | hold `fields_missing` | held wrong reason |
| libreoffice-f-1.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-f-2.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-f-3.pdf | held `unplanned_freight` | hold `fields_missing` | held wrong reason |
| quartz-g-1.pdf | posted | hold `total_unconfirmed` | held should post |
| quartz-g-2.pdf | posted | hold `total_unconfirmed` | held should post |
| quartz-g-3.pdf | held `po_closed` | hold `total_unconfirmed` | held wrong reason |
| quartz-h-1.pdf | posted | hold `fields_missing` | held should post |
| quartz-h-2.pdf | posted | hold `fields_missing` | held should post |
| quartz-h-3.pdf | held `needs_approval` | hold `fields_missing` | held wrong reason |
