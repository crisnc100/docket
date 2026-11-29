## 1. SCOPE VERDICT

**Under-scoped** — both proposals point the right way, but rule 2 names three cases of a wider problem (the reader drops or alters text without saying so), and form text has no hold between PR 1 and PR 8.

## 2. ADVISORY

I changed no repo file; the test PDFs and scripts are in `$TMPDIR/adv`. Measured on pypdf 7.0.0 with the committed `glyphs.py`, poppler as the second reader.

**A. Decision 1: no, "hold when unsure" is not already the outcome.**

| Test PDF | What the reader returned |
| --- | --- |
| Bank-details footer inside a form XObject | The five body lines read cleanly; the footer is missing, with no signal. Poppler reads it. |
| One font name missing from resources | That line is dropped silently (`glyphs.py:145-146`). |
| Type3 font, glyph space 1/2048 | "12.50" and "50.00" in two columns read as one word, `12.5500.00`. |
| chrome-1 with `/ToUnicode` removed | 800 glyphs of plausible text (`05=60*,` for "INVOICE"): glyph ids returned as characters (`glyphs.py:80-86`). |
| Vertical CMap | Right text, laid out horizontally, so boxes are wrong. |
| Text rotated 90° | One glyph per line, at negative x. |
| Invisible text (render mode 3) | Read as ordinary text. |
| Three malformed operand streams | `ValueError`, `IndexError`, pypdf `LimitReachedError`. |

- **Dropped text fails open.** Control 4 fires only when a bank account is read (`plan.md:237`), so the first row passes it.
- **Altered text reaches unchecked fields.** Invoice number and dates are Read with nothing independent (`plan.md:92-93`), and a wrong invoice number counts as a wrong posting (`plan.md:424`).

**B. Replace rule 2's list with one rule: the reader places every shown glyph, or the page is unreadable.**
- **Allow only what was measured:**
  - simple Type1 or TrueType fonts with a named encoding or a ToUnicode map;
  - Type0 fonts with Identity-H and a ToUnicode entry for every code shown;
  - horizontal text.
- **Everything else is `unreadable_text`.** That covers Type3, other CMaps and vertical writing, plus the rows above: missing font, unmapped code, rotated text, any exception.
- **The reader needs a way to say it.** `read_glyphs` returns only glyphs today; it should return a per-page reason that names the trigger.
- **Where it sits.** It goes first in control 1 (`plan.md:234`), and one unreadable page holds the whole invoice.
- **Wild set unaffected.** All six files are inside the allowlist: 0 unmapped codes of 10,979, no Type3, no forms, no render-mode operators.

**C. Decision 2: put the form hold in PR 1 phase 2; read forms at PR 8 as proposed.**
- **Hold now.** `Do` falls through `case _: pass` (`glyphs.py:225-226`). Until forms are read, any `Do` on a `/Form` makes the page unreadable. That is about three lines, with no walk.
- **Why not wait.** `docket invoice read <pdf>` is public from PR 1 (`plan.md:113`), and PR 2 applies the zero-wrong-postings floor.
- **Pull reading forward only on evidence.** If a LibreOffice or Word invoice trips the hold, build it then and log it (`plan.md:412-414`).
- **When built:**
  - Key the font cache by resource scope, not name (`glyphs.py:131-141`); a form's `/F1` can be a different font from the page's.
  - A form with no `/Resources` uses the page's.
  - Wrap the form in save and restore, with `/Matrix` applied first.

**D. Decision 3: a depth limit does not bound cost.**
- **Fan-out.** A 2.3 KB file with forms 10 wide and 6 deep makes a million leaf draws. pypdf's own extractor returns in 0.5 s only because it caps at 5,000 form invocations and detects cycles.
- **Use the same pair:** a set of forms on the stack, plus a total invocation cap; past the cap the page is unreadable.
- **One catch at the reader boundary** turns exceptions into the hold. The upload child already bounds memory and CPU (sandbox `plan.md:248-250`).
- **Output size, for PR 8.** Raw glyph JSON is 36 to 306 KB per page on the wild set. Twenty pages at chrome-2's rate is about 2.6 MB against the child's 1 MiB limit (`plan.md:735`), so the child should return words.

**E. Cut.**
- Type3 widths, CMap parsing and vertical layout: the hold is right, since no wild file can test them.
- Corpus cases for these: build each trigger PDF inside its test instead (`plan.md:557-558`).
- Per-operator hardening, and detecting white or clipped text.
- Reopening pdfminer.six: with rule B, pypdf's gaps cost coverage, not correctness.

**F. Not verified.** Chrome would not start in my sandbox. I believe it puts text under CSS `opacity` into a form XObject and draws emoji with Type3 fonts. If so, the page-level hold catches ordinary Chrome invoices, which argues for reading forms in phase 2. Check by printing a copy of `chrome-1.html` with `opacity:.7` on one block and one emoji, then counting `Do` operators and Type3 fonts.

## 3. QUESTIONS

1. **A scan with an OCR text layer: trust that text or not?** The plan covers only scans with no text layer (`plan.md:130`, `:223`); today the reader would read the OCR layer as normal text. Recommended: do not trust it. Skip invisible glyphs so the page falls to `no_text_layer`, since an OCR misread in an invoice number has no check behind it.
2. **At PR 8, is "held: unreadable, because of X" with nothing boxed acceptable on a visitor's own invoice?** Recommended: yes for the first release. Publish how often each trigger fires, and narrow the hold only where F's check or real uploads show it biting.
