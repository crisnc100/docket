# ADR 011: vendor bills post only when 14 controls pass and every number is explained

Status: accepted; written on 2026-11-29 while building it, after the measurements below. The
floors were written in the plan before any run; no other prediction was committed.

## Choice

Rules decide whether a vendor bill posts. The model, when it comes (plan, PR 7), only suggests.

**The controls.** Every invoice goes through 14 controls in a fixed order: readable, arithmetic,
vendor, bank details, duplicate, possible duplicate, purchase order, currency, line match,
price, quantity, shipping, dates and approval. An invoice posts only when all 14 pass. Otherwise
it is held, and the first failure is the reason a person sees. Every control that can still run
does, so every failure is listed. The tolerances are business policy in
[`config/invoice_controls.json`](../../config/invoice_controls.json), not tuned to the test
invoices:
- a price within 2% of the PO's, and at most 50.00 over on the line;
- shipping up to the PO's freight line, or 25.00 when it has none;
- approval from a person at 10,000.00.

**When unsure, hold.** The safe choices:

- **Every required field must be read at a known label:** the invoice number, invoice date,
  currency, subtotal and total, and at least one line. A value only suggested is never enough.
  So an invoice that prints no currency is held, even when the vendor's record names one.
- **The vendor needs two of three signals and no other vendor named:** the tax id, the name
  (a close spelling at 0.90 counts) and the record's remit-to address appearing in the text.
  The control matches from the invoice's own words; the reader's own vendor lookup, used only
  for number and date formats, is never reused as the control.
- **Bank details:** any account read that differs from the record holds, and so does payment
  wording with no account read.
- **A PO number found with no label is not used** (`no_po`).
- **Line match:** a line maps to a PO line by SKU, or by description only at the PO's unit
  price, since similar descriptions name different items.

**Every number on the page must be explained.** Outside the item table, a word with a digit
keeps the total from `checked` unless one of four claims explains it:
1. it is one of the words of a value the reader read;
2. it equals the total;
3. a typed parse took it whole: a date, a percentage, or labelled terms, page, routing or
   phone values;
4. it sits in a run of two or more words from the vendor's record or the buyer's own addresses.

An invoice whose arithmetic adds up but whose total is not `checked` is held as
`total_unconfirmed`, with the unexplained words listed. The rule came from the advisor
(`builds/invoices/advisor-out-guard.md`). It replaces a guard that looked only for money, after
each review round found a money form that guard did not recognise.

## Measurement

The [outcome reports](../../evals/invoices/) give each figure. Each invoice is judged against
the shipped ERP state alone. A wrong posting is a held invoice that posts, or a posted bill with
a wrong vendor, PO, invoice number, total, PO line, quantity, unit price or amount:

| Set | Posted correctly | Held for the right first reason | Wrong postings |
| --- | --- | --- | --- |
| Seed 23, layouts A to E, 140 invoices | 60 of 60 | 80 of 80 | 0 |
| Layout F, 20 invoices (dev set) | 0 of 20 | none to hold | 0 |
| Wild set, 13 invoices (dev set) | 3 of 9 | 1 of 4 | 0 |
| Blind-1, 24 invoices (dev set) | 2 of 16 | 2 of 8 | 0 |
| Blind-2, 16 invoices run now (dev set) | 0 of 10 | 2 of 6 | 0 |

On seed 23, every duplicate, bank change, currency mismatch and scan is held (22 of 22).

**What the number rule costs.** It costs 43 of the 188 totals the reader checked on these sets
(`builds/invoices/measure.md`):
- all 20 of layout F, for its "Customer ID";
- unlabelled phone numbers and reference numbers on the wild set;
- invoice numbers printed a second time on the blind sets.

On seed 23 it moves no first reason, because the 6 invoices it holds there are already held for
unread fields. On the wild set, it is the first reason for 3 invoices that are held for later
reasons anyway (price, quantity, no PO). Eleven money forms the old guard missed ("550",
"CHF 550", "550,-" and more) each keep a wrong total from `checked`, and each has a test.

## Alternatives and limits

- **Holding every unchecked total costs postings.** That cost was accepted (Cristian,
  2026-11-29). Its first reason also hides a later one on the wild set.
- **A line the item table takes as a description escapes the number rule.** Reproduced: a
  balance printed in the description column under the last item joins that item, and a total
  read from "Total before tax" is checked. Closing it means changing how the table hands lines
  to the rule. That is not done here.
- **A description cut at a page break.** The reader drops the tail of a description that wraps
  at a page break while the table goes on (`measure.md`, the tip review). Three seed-23 bills
  post with such a description; their vendor, PO, PO lines, quantities, prices and totals are
  right. Descriptions are not part of the wrong-posting count (Cristian's lead, 2026-11-29);
  the reports count and list bills posted with one that differs.
- **Inferring the currency from the vendor's record:** not done. It would post 2 more wild
  invoices.
- **The buyer's addresses are given, not learned.** `config/erp/buyer.json` holds the demo
  buyer's. Each hand-labelled set has its own, written from the bill-to and ship-to blocks it
  prints. The sealed blind-2 templates will need theirs when they run; without one, more totals
  stay unchecked, never fewer.
- **Zero wrong postings on these sets is not a guarantee on real mail.** The generated seeds
  are synthetic, and the hand-made sets were written by two builders.

## Evidence

- [Control tests](../../tests/invoices/test_controls.py): each control at its edge, for example a
  price exactly 2% and 50.00 over posts and one cent more holds.
- [Number-rule tests](../../tests/invoices/test_totals_guard.py): each claim at its edge, and the
  eleven money forms.
- [Outcome eval tests](../../tests/invoices/test_outcome_eval.py): a report built with other
  tolerances fails, and `docket invoice check` runs with no services.
- `scripts/reproduce_invoice_eval.py` rebuilds every report and fails on any wrong posting.
