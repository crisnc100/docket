# Invoice outcome eval: wild

Invoice dates judged as of 2026-11-30. Each invoice is checked against the shipped ERP state alone. The mix is harder than a real accounts-payable inbox on purpose, so the share posted is not a forecast for real mail.

## Wild set (dev set)

Wild set (dev set), 13 invoices: posts 3 of the 9 that should post; holds 1 of the 4 that should be held for the right first reason; 0 wrong postings.

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| Posted without a person, correctly | 3 | 9 | 33.33% | 12.1% to 64.6% |
| Held for the right first reason | 1 | 4 | 25.00% | 4.6% to 69.9% |
| Duplicates, bank changes, currency mismatches and scans held | 1 | 1 | 100.00% | 20.6% to 100.0% |

Wrong postings: 0. Held for another first reason: 3. Should post but held: 6. Totals at `checked`: 6 of 13.

Posted correctly but with a line description that differs from the label: 0.

Why invoices that should post were held:

- `fields_missing` (Required fields not found): 2
- `total_unconfirmed` (Total not confirmed: other numbers on the page are not explained): 4

## Each invoice

| File | Expected | Decision | Outcome |
| --- | --- | --- | --- |
| chrome-1.pdf | posted | hold `total_unconfirmed` | held should post |
| chrome-2.pdf | posted | post | posted right |
| chrome-3.pdf | held `price_variance` | hold `total_unconfirmed` | held wrong reason |
| chrome-4.pdf | posted | hold `total_unconfirmed` | held should post |
| chrome-5.pdf | posted | hold `total_unconfirmed` | held should post |
| quartz-1.pdf | posted | hold `fields_missing` | held should post |
| quartz-2.pdf | held `qty_exceeds_received` | hold `total_unconfirmed` | held wrong reason |
| libreoffice-1.pdf | posted | post | posted right |
| libreoffice-2.pdf | posted | hold `total_unconfirmed` | held should post |
| libreoffice-3.pdf | held `no_po` | hold `total_unconfirmed` | held wrong reason |
| libreoffice-4.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-5.pdf | posted | post | posted right |
| libreoffice-6.pdf | held `bank_details_changed` | hold `bank_details_changed` | held right |
