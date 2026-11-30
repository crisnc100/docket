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
  The currency has one exception, as AP practice has it: when the invoice prints no currency
  sign and no ISO 4217 code anywhere, the matched vendor's currency is used if the vendor's PO
  read on the invoice is in the same currency. Any sign or code printed keeps the record out,
  even one the reader does not read ("£", "All amounts in CHF"). The bill says so. A currency
  read is not enough either when another currency's sign or code is printed too ("CAD $550",
  "$" and "€", a "$" with letters before it such as "C$" or "HK$", though "US$" is the US
  dollar's own): the invoice holds as `fields_missing`. A code inside a run of words from the
  vendor's PO line descriptions ("12 AWG") is part of an item, not a currency. A code counts
  in any case, anywhere ("Currency code: chf"), except the sixteen that are also common
  English words or names ("all", "try", "top", "Bob"): not in capitals, one of those counts
  only touching or next to money as the reader reads it, a grouped amount ("Total try 1
  000,00") or a sign apart from its amount ("try $ 1000") included, or right after "currency"
  or "amounts in". So "Available in all sizes" and "All 3 boxes" name no currency. Known
  limit: such a code in a column header ("Unit price (try)"), or with its amount on another
  line, is not seen.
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
keeps the total from `checked` unless one of six claims explains it:
1. it is one of the words a value the reader read was parsed from: for a labelled invoice
   number, PO or date, only the words its parse took, not the rest of the phrase;
2. the whole amount it is part of equals the total, so neither "500 500.00" nor "500 500"
   restates 500.00;
3. a typed parse took it whole: a date, a percentage, or labelled terms, page, routing or
   phone values; a page number no higher than the page count;
4. it sits in a run of two or more words from the vendor's record (its phone and its PO lines'
   descriptions included) or the buyer's own name and addresses;
5. it equals one of the vendor's PO numbers or PO line SKUs, or, right after a customer or
   client label, the customer number on the vendor's record, and it does not read as an amount,
   so an all-digit SKU equal to a balance explains nothing;
6. it equals the invoice number read at a label, when that number has a letter, "-" or "/"
   between its first and last digit, so "550", "USD550" and "AR-48026" never qualify.

Beyond claim 3's typed values, nothing is claimed by its shape: "DEMO-0042" has the shape of
"USD-550", and "(550)" that of a phone area code. The item table ends at its last priced row:
description lines under it face the rule too, with the PO lines' descriptions as records, so a
balance set in the description column cannot hide there.

An invoice whose arithmetic adds up but whose total is not `checked` is held as
`total_unconfirmed`, with the unexplained words listed. The rule came from the advisor
(`builds/invoices/advisor-out-guard.md`). It replaces a guard that looked only for money, after
each review round found a money form that guard did not recognise.

## Measurement

The [outcome reports](../../evals/invoices/) give each figure. Each invoice is judged against
the shipped ERP state alone. A wrong posting is a held invoice that posts, or a posted bill with
a wrong vendor, PO, invoice number, currency, total, PO line, quantity, unit price or amount:

| Set | Posted correctly | Held for the right first reason | Wrong postings |
| --- | --- | --- | --- |
| Seed 23, layouts A to E, 140 invoices | 58 of 60 | 79 of 80 | 0 |
| Layout F, 20 invoices (dev set) | 18 of 20 | none to hold | 0 |
| Wild set, 13 invoices (dev set) | 8 of 9 | 3 of 4 | 0 |
| Blind-1, 24 invoices (dev set) | 3 of 16 | 3 of 8 | 0 |
| Blind-2, 16 invoices run now (dev set) | 0 of 10 | 2 of 6 | 0 |

On seed 23, every duplicate, bank change, currency mismatch and scan is held (22 of 22).

**What the number rule costs.** It keeps 21 of the 188 totals the reader checked on these sets
from `checked` (`builds/invoices/measure.md`):
- wrapped description lines under the last item that are on no PO line ("packed in cartons of
  12"): 2 postings on seed 23's layouts A to E and 2 on layout F, and one bank change held
  first for an unexplained number;
- reference numbers no record holds: the unread "Document ref" on seed 23, a customer account
  for another buyer and the position and register numbers around a German table on the wild
  set, a payment reference on blind-1, an unread "Invoice reference" on blind-2;
- two-digit-year dates on blind-2.

Eleven money forms the old guard missed ("550", "CHF 550", "550,-" and more) each keep a wrong
total from `checked`, and each has a test.

## Alternatives and limits

- **Holding every unchecked total costs postings.** That cost was accepted (Cristian,
  2026-11-29). Its first reason also hides a later one: on seed 23, one bank change is held
  first for an unexplained number.
- **Checking every wrapped description line, between rows too:** not done. It costs 6 postings
  on layouts A to E and 4 on layout F in the advisor's prototype, and only the lines under the
  last item can hold a balance below the table.
- **Claims by shape (any ID after a reference label, any phone-shaped number with no phone
  label):** not done. A balance can take either shape, so each claim must match a record.
- **A description that differs from the label.** The reader drops the tail of a description
  that wraps at a page break while the table goes on (`measure.md`, the tip review), and a
  monospace table with merged titles loses a description's first word. Two seed-23 bills and one
  blind-1 bill post with such a description; their vendor, PO, PO lines, quantities, prices and
  totals are right. Descriptions are not part of the wrong-posting count (Cristian's lead,
  2026-11-29); the reports count and list bills posted with one that differs.
- **A customer number counts only when the vendor's record holds it, and so does a phone
  with no phone label.** A phone after a phone label counts by its shape (claim 3). The demo ERP
  holds the generator buyer's customer number for every vendor, and the phones the wild set
  prints. A real ERP holds both on the vendor record.
- **The buyer's addresses are given, not learned.** `config/erp/buyer.json` holds the demo
  buyer's. Each hand-labelled set has its own, written from the bill-to and ship-to blocks it
  prints. The sealed blind-2 templates will need theirs when they run; without one, more totals
  stay unchecked, never fewer.
- **Zero wrong postings on these sets is not a guarantee on real mail.** The generated seeds
  are synthetic, and the hand-made sets were written by two builders.

## Evidence

- [Control tests](../../tests/invoices/test_controls.py): each control at its edge, for example a
  price exactly 2% and 50.00 over posts and one cent more holds.
- Number-rule tests: [claims 1 to 4 and the eleven money forms](../../tests/invoices/test_totals_guard.py),
  and [the claims by record and the table's end](../../tests/invoices/test_guard_claims.py), each at
  its edge.
- [Outcome eval tests](../../tests/invoices/test_outcome_eval.py): a report built with other
  tolerances fails, and `docket invoice check` runs with no services.
- `scripts/reproduce_invoice_eval.py` rebuilds every report and fails on any wrong posting.
