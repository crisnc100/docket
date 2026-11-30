# Invoice outcome eval: wild

Invoice dates judged as of 2026-11-30. Each invoice is checked against the shipped ERP state alone. The mix is harder than a real accounts-payable inbox on purpose, so the share posted is not a forecast for real mail.

## Wild set (dev set)

Wild set (dev set), 13 invoices: posts 8 of the 9 that should post; holds 3 of the 4 that should be held for the right first reason; 0 wrong postings.

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| Posted without a person, correctly | 8 | 9 | 88.89% | 56.5% to 98.0% |
| Held for the right first reason | 3 | 4 | 75.00% | 30.1% to 95.4% |
| Duplicates, bank changes, currency mismatches and scans held | 1 | 1 | 100.00% | 20.6% to 100.0% |

Wrong postings: 0. Held for another first reason: 1. Should post but held: 1. Totals at `checked`: 11 of 13.

Posted correctly but with a line description that differs from the label: 0.

Why invoices that should post were held:

- `total_unconfirmed` (Total not confirmed: other numbers on the page are not explained): 1

## Each invoice

| File | Expected | Decision | Outcome |
| --- | --- | --- | --- |
| chrome-1.pdf | posted | post | posted right |
| chrome-2.pdf | posted | post | posted right |
| chrome-3.pdf | held `price_variance` | hold `total_unconfirmed` | held wrong reason |
| chrome-4.pdf | posted | post | posted right |
| chrome-5.pdf | posted | post | posted right |
| quartz-1.pdf | posted | post | posted right |
| quartz-2.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| libreoffice-1.pdf | posted | post | posted right |
| libreoffice-2.pdf | posted | hold `total_unconfirmed` | held should post |
| libreoffice-3.pdf | held `no_po` | hold `no_po` | held right |
| libreoffice-4.pdf | posted | post | posted right |
| libreoffice-5.pdf | posted | post | posted right |
| libreoffice-6.pdf | held `bank_details_changed` | hold `bank_details_changed` | held right |
