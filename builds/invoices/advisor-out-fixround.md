Checks are done and the repo is untouched (the two probes ran in memory against scratch PDFs in the temp folder).

## 1. SCOPE VERDICT

**Right-sized** — one logged fix round plus a second blind set is the right move, but vocabulary is the wrong main lever, and the frozen reader has a fail-open that the round must close first.

## 2. ADVISORY

**Fix first: a wrong total reaches `checked` today.**
- I ran frozen `reader.py` on a scratch invoice with totals "Subtotal 500 / Total before tax 500 / GST 10% 50 / Balance payable 550". It returned total 500.00 at `checked`, where the real total is 550.
- Cause: `reader.py:1075-1081` passes "subtotal + tax + shipping = total" when tax and shipping are simply not found.
- PR 2's planned line-item hold (`plan.md:589-591`) does not catch it, because the lines do add up to the subtotal.
- Guard: raise the total only when every amount row in the totals block is claimed by a field. Report unclaimed rows on the `Reading`, as `bank_wording` already does, so PR 2 can hold on them.
- Every loosening below widens this path if the guard is missing.

**Use structure, not word lists.** By my count from the miss table (not run), only 3 of the 51 English header misses need a new word ("Pay by"). The rest fall to four general rules:

| Rule | Recovers on blind-1 | Guard |
| --- | --- | --- |
| A top phrase containing a document-title word is not the vendor | 12 header fields on f and h (name, then remit-to), plus the name on c and e | Fails to the next candidate or `not_found`, so it is safe |
| Invoice number from the title line ("Invoice CFS-10846") | f, g, h; chrome-a too if the sole-token-below case is allowed | Try it after every explicit label; take only an ID-shaped token on the same line, or a sole token directly below |
| Totals by position: first amount equals the line sum (subtotal), last equals the block sum (total) | 15 subtotals and 3 totals in English, plus c and e | The completeness guard above |
| Table columns by elimination: unknown titles fill at most two missing roles | a, d, h (20 lines) | Accept only if quantity × price = amount on every row; refuse when quantity and price are both unknown |

- **Invoice-number risk, verified:** adding a bare "invoice" label naively reads "91" on libreoffice-d and "16", "5", "24" on quartz-h, all at `read`. `read` is enough to post an invoice number (`plan.md:92-93`), and a wrong one is a wrong posting (`plan.md:450`).
- **Table fix replaces a wrong read:** the sku-to-description swap at `reader.py:549-550` is what read part numbers as descriptions on libreoffice-d.
- **Level change needed:** `_raise` only lifts `read` (`reader.py:1099`). Positional values need the PR 7 precedent, checked through arithmetic only (`plan.md:730`).

**Cut:**
- **The per-language vocabulary file.** Dutch and German labels are what PR 7 exists for, and "measured where it can matter" is the story for this audience. Any list written after seeing blind-1 is fitted, whatever its stated source. `reader.py:126-127` already says the list stops growing.
- **Remit-to sentence and centred vendor block.** Gap 5 is already deferred to PR 2's contains-check (`measure.md:230-231`). Keep one guard: a remit value with no digit is `not_found`, not a wrong `read`.
- **Monospace merged titles.** It fails closed today; report quartz-g as a known miss.

**Keep:** boxing suggested dates without their label word, using the existing `_span_box`.

**Second blind set: yes, with four conditions.**
- **Count by template.** Every blind-1 miss count is a multiple of 3, so the real sample is 8 and the Wilson interval on 312 fields (`blind.md:9`) is too narrow. Ask for 12 templates × 2 invoices and lead with "k of 12 templates".
- **Expect non-English again.** `blind-kit.md:184` names `de-DE` and `nl-NL`, and blind-1 came back with exactly one of each. Leave that line alone and pre-register an English / non-English split before the files arrive.
- **Keep blind-1's first run in the headline** (65.4% header, 24.1% lines). `plan.md:423` promises it is published whatever it shows.
- **Name the limit.** Same writer plus same kit correlates with blind-1; state it as `measure.md:200-201` does for the wild set.

## 3. QUESTIONS

1. **Do non-English invoices stay out of the rules, held as `fields_missing` and left to PR 7?** Recommended: yes. The structural rules still lift their names and totals with no Dutch or German words.
2. **Should PR 7 get its own never-seen number?** If blind-2 is spent now, the prompt is written after its misses are known. Recommended: commission 16 templates, run a random 8 now, and seal 8 (digests committed, files kept out of the repo) until the PR 7 freeze.
3. **Same writer for blind-2, or a different one?** Recommended: a different model family if it costs about the same; otherwise Sol, with the limit stated in the report.
