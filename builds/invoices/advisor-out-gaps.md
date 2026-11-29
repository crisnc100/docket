## 1. SCOPE VERDICT

**Under-scoped** in two places: gap 6 is the only gap that fails open and should lead, and a single blind layout gives a coin-flip headline. The rest of the direction is right.

## 2. ADVISORY

I ran the frozen reader in memory to check the claims below; no file was changed.

**Fix in PR 1**

- **Gap 6 first: it is the safety gap.** The other five fail closed, because no lines or wrong sums stop at arithmetic. Gap 6 fails open, because control 4 passes when no account is read.
  - libreoffice-6's sentence reads its account; the same sentence ending in a full stop reads `not_found`. So the only wild bank-change case is held by luck.
  - Cause: `_parse_account` must match the whole rest of the phrase (`reader.py:344-346`).
  - Change (a): take the account from the text after the label. Strip punctuation, allow spaced IBAN groups, and try the start of the next line (libreoffice-5).
  - Change (b): the reader reports "bank wording present" (account, acct, A/C, IBAN, routing, ACH, wire). Control 4 holds when wording is present and no account was read, and compares every account found, not the first (`reader.py:602-617`).
  - Only (b) removes the risk; (a) just lowers holds.
- **Gap 1.** Header phrases between the first and last known titles become unnamed columns: cut around them and ignore their cells. Leave phrases outside that span alone; libreoffice-2's "Pos." and "Article" sit outside it and that table reads today. This is safe: `checked` still needs quantity × price = amount.
- **Gap 2.** Skip a line with no letter or digit, and nothing broader, or the table runs into the totals.
- **Gap 4.** Two rules for the four amount fields, both fail closed:
  - the label must start its cell, which stops "Shipping label" and "Hazmat delivery fee" (`reader.py:376-388` matches mid-phrase);
  - take the last match, not the first, which stops the "Total" column title reading 456.00.
- **Gap 3.** Add "extension" only. "Price each" is already listed (`reader.py:124`), so libreoffice-3 missed on "Extension" alone.
  - Do not add bare "unit" as it stands. Patched in memory, "Qty | Unit | Unit Price | Amount" read 0 lines, because the first match takes the column (`reader.py:478`). That undoes the gap 1 fix for the commonest unit-of-measure heading.
  - Add it only with "the longest title in the row wins", then stop growing the list. Unknown titles are meant to end as `fields_missing` (`plan.md:386`) and be PR 7's material.

**Defer**

- **Gap 5, to PR 2.** It has no safety role: a wrong remit-to only withholds one vendor signal, and tax id reads 12/12. Its one consumer, control 3, needs "the record's address appears in the text read", and 6 of the 11 misses already contain it. Keep reporting 1/12.

**Missing**

- **A total reaches `checked` with no lines read.** libreoffice-3 reads 0 lines and its total is `checked` (`reader.py:936-943`). Controls 9 to 11 would pass on zero lines if written as "every line…". Write the PR 2 test now: no lines, lines not equal to the subtotal, or no subtotal read means hold. That rule is what makes gaps 1 to 4 safe.

**Honesty design: right in principle, with three changes**

1. **F becomes a dev set too.** `plan.md:436-440` lets "never seen" cover F and the wild set; after these fixes it covers only Sol's set. Report F and wild as before and after.
2. **Not a generator layout.** F reads remit-to 20/20 and bank 20/20 against 1/12 and 8/12 on the wild set. It shares the generator's habits (`layouts.py:44`) and reportlab's exact positions (`plan.md:58`). Sol should write wild-style: sources, `labels.json` and ERP records, rendered by the existing `make.sh`.
3. **Not one layout.** F's 0/165 is one failure counted 165 times, so one layout scores near 100% or near 0% on a single title. Ask for 8 templates of 3 invoices each, and report "lines fully read on k of 8 templates" beside the field rates. Zero wrong in 24 is a count, not a rate; its 95% upper bound is about 14%.

**Rules for Sol**

- Sol sees the label format, the ERP records and the field list only. Sol never sees `reader.py`, `layouts.py`, `measure.md`, the wild set, the reports or the gap list.
- Sol chooses the wording; do not ask for a unit-of-measure column.
- Mix: 16 postable and 8 held, with at least 2 bank changes.
- Record the frozen commit before Sol's files arrive, run once, and publish the result.

**Cut:** gap 5 work in PR 1, further synonyms, any guessing of column roles from arithmetic, and a second generator layout.

## 3. QUESTIONS

1. **Is 24 invoices in 8 templates from Sol worth the extra cost over one layout?** Recommended: yes; one layout cannot support a headline.
2. **Accept more holds so that bank wording with no account read is always held?** Recommended: yes.
3. **Should PR 7 be measured on Sol's set, now that the wild set and F are dev sets?** This changes your decision 2. Recommended: yes.
4. **If the blind result is poor, publish it as is?** Recommended: yes, with one logged fix round shown before and after, and no second blind set.
