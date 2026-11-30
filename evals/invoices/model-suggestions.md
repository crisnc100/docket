# Invoice model suggestions

| Set | Held | Invoices with missing fields | Fields found (rules → model) | All missing fields correct (rules → model) | Wrong suggestions (rules → model) | Wrong postings (rules → model) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| wild | 5 | 0 | 0 → 0 | 0/5 → 0/5 (0.0%) | 0 → 0 | 0 → 0 |
| layout F | 2 | 0 | 0 → 0 | 0/2 → 0/2 (0.0%) | 0 → 0 | 0 → 0 |
| seed-23 A–E | 82 | 6 | 0 → 7 | 0/82 → 3/82 (3.7%) | 0 → 0 | 0 → 0 |
| seed-21 | 88 | 7 | 0 → 6 | 0/88 → 3/88 (3.4%) | 0 → 0 | 0 → 0 |
| blind | 21 | 15 | 0 → 34 | 0/21 → 12/21 (57.1%) | 0 → 0 | 0 → 0 |
| blind-2 | 16 | 14 | 0 → 31 | 0/16 → 6/16 (37.5%) | 0 → 0 | 0 → 0 |

The share uses all rules-held invoices as its denominator. Its numerator requires a
correct suggestion for every missing required field. It measures how much missing
data a reviewer could confirm together. Other control failures still need review.
A line-item suggestion counts as one required field and must match all printed rows
and required cells in order. Wrong suggestions count grounded values differing from
the labels. Unreadable answers and quotes dropped at grounding leave fields empty.

Wild and layout F are dev sets. No invoice on either set triggered the model.

Anthropic claude-haiku-5-5 returned 42 answers on 2026-11-30.
Total cost was $0.018659100 and the highest answer cost was $0.000578600.

`uv run python scripts/reproduce_invoice_suggestions.py` reproduces the tables and per-invoice JSON from saved answers.
