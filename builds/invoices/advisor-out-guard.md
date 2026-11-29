**Shape:** the polarity is right (any number blocks unless claimed), but the zone is not. "From the first totals row down" misses a true total printed above it, and still costs 177 of today's 188 checked totals, because `Terms: Net 30` sits below the totals.

**Recommended rule:** page-wide, outside the item table, every word containing a digit blocks `checked` on the total unless that word is claimed:
1. It lies inside the box of a value the reader read (totals, invoice number, dates, PO, tax id, bank accounts, vendor name, remit-to).
2. It equals the total.
3. A typed parse consumed it whole: a full date, an `N%` word, or a labelled terms, page, routing or phone value.
4. It sits in a run of two or more adjacent words from the matched vendor's ERP record or the buyer's own address.

Never claim by line, zone or shape.

**Cost** (prototype harness outside the repo; nothing committed):

| Claims | seed-23 | wild | blind | blind-2 | Lost |
|---|---|---|---|---|---|
| Checked today | 154 | 13 | 15 | 6 | – |
| 1–3 + vendor record | 0 | 0 | 0 | 0 | 188 |
| 1–4 | 128 | 6 | 9 | 2 | 43 |

- **Wrong at checked:** none in any row.
- **Buyer address:** it is on every invoice, so the rule needs a buyer address record. `config/erp` has none; I supplied each set's by hand.
- **The 43 left:** mostly `Customer ID` / `Document ref` (26), unlabelled phone numbers and unread address lines.
- **New forms:** on 11 I tried (bare `550`, `550AUD`, `CHF 550`, `550,-`, split cells), today's guard checks the wrong total on all 11; this rule on none.

**Page break:** no, it is not just routing. `_settle` given page 2's row compares baselines across pages and hands every pending line to the next row, including a genuine wrapped tail (reproduced). Carry pending lines across the break: if the table continues they join neither row, otherwise `_give` as now.
