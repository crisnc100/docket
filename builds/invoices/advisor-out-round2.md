## 1. SCOPE VERDICT

**Right-sized** — three small calls, each a few lines; make all three now, because the blind set does not exist yet (`plan.md:435`), so freezing again costs nothing.

## 2. ADVISORY

I ran the frozen reader and in-memory patches on all 333 corpus files; no file was changed.

**1. "unit": take the builder's rule, do not drop it.**
- **The brief understates the regression.** "Fails closed" holds only when the Unit cells are letters. With a numeric cell (a pack size of 100) in "Description | Qty | Unit | Price | Amount", the frozen reader reads the unit price as 100.00 at level `read`. Control 2 would still hold it (`plan.md:235`), but for the wrong reason and with a wrong value shown.
- **The change is one line.** Rank bare "unit" below every other unit-price title at `reader.py:532` (length 0 instead of 1). The loop at `reader.py:543-550` then makes it an unnamed column whichever side of "Price" it sits on.
- **Checked.** Both failing headers read their line as `checked`, and so does the numeric case. "Unit | Unit Price" and "Unit | Extension" are unchanged, and 0 of 333 corpus files differ.
- **What stays held.** "Qty | Unit | Amount" with a unit of measure and no price column still reads 0 lines. Leave it.
- **Also fix the comment** at `reader.py:124-126`; "safe only because the longest title wins" is not true for ties.

**2. Viewer-drawn text with no appearance: hold both, as `annotation_text`.**
- **Confirmed fail-open.** A widget with `/V (9,999.00)` and a FreeText with `/Contents (New bank account …)`, neither with `/AP`, both read `status text` with no trace. `check_annotations` skips anything without `/AP /N` (`glyphs.py:356-357`).
- **Why it matters.** The person sees text Docket never read. That is the same hole the `/AP` hold closed, on a sibling path.
- **Rule:**
  - Hold a Widget whose own or inherited `/V` is a non-empty text string. Walk `/Parent` with a depth limit.
  - Hold a FreeText with non-empty `/Contents`.
- **Do not key on NeedAppearances.** Some viewers draw `/V` without it, and it adds a catalog lookup for nothing.
- **Cost.** No new trigger and three tests built in-test. None of the 13 wild files has such an annotation, so no new holds there.
- **Cut:** a general "any annotation except Link holds" allowlist. It would hold highlights and empty form fields for no stated need.

**3. Bank wording: change "wire" in item rows, accept "A/C".**
- **"wire" costs real posts.** On the frozen reader, 10 seed invoices have wording `["wire"]` with no account read (3 in seed 21, 7 in seed 23). Two of the seed 23 ones are expected to post (inv-018, inv-131). That is 2.5 points against the 90% floor from one false positive, which was my word list from last round.
- **Fix.** At `reader.py:989-991`, leave out words that sit in a parsed item row's cells. All 10 go to 0, and nothing else changes in any of the 333 files.
- **Do not scan only the lines outside the table.** I tested that too. A note glued under the last row as a description continuation ("Wire payment to 9090117723346") then reports no wording and no account, which fails open. Skipping only row cells keeps that note caught.
- **Accept "A/C 33010047" holding.** Wording was seen and no account was read, which is exactly "unsure means hold". Adding "a/c" as a label grows the list for wording no set contains yet; let the blind set say whether it is needed.
- **Accept the remaining holds.** A vendor named "… Wire & Cable", or "A/C condenser" outside a read table, still holds. Both are rare and fail closed.

**Then:** freeze again, log the three rows in `measure.md` with before and after, and update the digests.

## 3. QUESTIONS

No real questions — the scope is determined.
