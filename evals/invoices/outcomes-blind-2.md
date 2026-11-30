# Invoice outcome eval: blind-2

Invoice dates judged as of 2026-11-30. Each invoice is checked against the shipped ERP state alone. The mix is harder than a real accounts-payable inbox on purpose, so the share posted is not a forecast for real mail.

## Blind-2, the 8 templates run now (dev set)

Blind-2, the 8 templates run now (dev set), 16 invoices: posts none of the 10 that should post; holds 2 of the 6 that should be held for the right first reason; 0 wrong postings.

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| Posted without a person, correctly | 0 | 10 | 0.00% | 0.0% to 27.8% |
| Held for the right first reason | 2 | 6 | 33.33% | 9.7% to 70.0% |
| Duplicates, bank changes, currency mismatches and scans held | 1 | 1 | 100.00% | 20.6% to 100.0% |

Wrong postings: 0. Held for another first reason: 4. Should post but held: 10. Totals at `checked`: 2 of 16.

Posted correctly but with a line description that differs from the label: 0.

Why invoices that should post were held:

- `fields_missing` (Required fields not found): 9
- `totals_dont_add_up` (Totals don't add up): 1

## Each invoice

| File | Expected | Decision | Outcome |
| --- | --- | --- | --- |
| chrome-e-1.pdf | held `fields_missing` | hold `fields_missing` | held right |
| chrome-e-2.pdf | held `fields_missing` | hold `fields_missing` | held right |
| chrome-f-1.pdf | posted | hold `fields_missing` | held should post |
| chrome-f-2.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-g-1.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-g-2.pdf | held `price_variance` | hold `fields_missing` | held wrong reason |
| libreoffice-h-1.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-h-2.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-k-1.pdf | posted | hold `fields_missing` | held should post |
| libreoffice-k-2.pdf | held `line_not_on_po` | hold `fields_missing` | held wrong reason |
| quartz-l-1.pdf | posted | hold `totals_dont_add_up` | held should post |
| quartz-l-2.pdf | held `unplanned_freight` | hold `totals_dont_add_up` | held wrong reason |
| quartz-m-1.pdf | posted | hold `fields_missing` | held should post |
| quartz-m-2.pdf | posted | hold `fields_missing` | held should post |
| quartz-p-1.pdf | held `bank_details_changed` | hold `fields_missing` | held wrong reason |
| quartz-p-2.pdf | posted | hold `fields_missing` | held should post |
