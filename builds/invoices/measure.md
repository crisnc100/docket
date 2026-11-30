# Invoices PR 1: pypdf against pdfminer.six on the wild set

Measured 2026-11-28 on this Mac: macOS 27.0.1, Python 3.12, pypdf 7.0.0, pdfminer.six
20260107, poppler 26.04.0. Cristian chose pypdf on 2026-11-28, after the first six invoices;
the six LibreOffice invoices were measured after that and did not change the result. A
thirteenth, chrome-5, came with form reading (see "Before and after").

## Result

**pypdf, with the plan's handling** (`docket/invoices/glyphs.py`). The two libraries read
the thirteen wild invoices identically:

- **Every glyph matches.** Each library places all 11,937 visible glyphs within 0.1 pt of the
  other, with the same text. The reportlab corpus sample matches too, 178 of 178.
- **Value boxes:** 718 of 719 pass for each library.
- **Word boxes:** 2,373 of 2,374 pass for each library.
- **The one miss is the same for both,** and the judge causes it (below).

Since accuracy is a tie, the choice rests on three things:

- **No second parser for untrusted files.** pypdf is already a dependency and Docket's only
  PDF parser (`docket/core/extraction.py:5`). Uploads (sandbox PR 2, then invoices PR 8) will
  parse visitors' files. pdfminer.six would put a second parser on that path, plus
  `cryptography`, which is not in `uv.lock`.
- **Speed.** pypdf was faster on every file: 3.7 to 24 ms per invoice, against 6.2 to 42 ms.
  Both are fast enough.
- **The cost of the pypdf route:**
  - Docket owns a small content-stream interpreter.
  - It imports `pypdf.generic._font.Font`, a private module that a pypdf upgrade can move.
    `tests/invoices/test_glyphs.py` covers each width path (`/W`, `/Widths`, standard 14), so
    an upgrade that breaks one fails a test.
  - It reads form XObjects only since phase 2 (chrome-5 needs them), and still lacks three
    things pdfminer.six handles. None appears in the wild set. A page that needs one is held
    instead of read (see "What the reader holds").

## How it was measured

`builds/invoices/measure_libraries.py` runs every reader through the same steps:

1. **Glyphs.** pypdf through `docket/invoices/glyphs.py`. pdfminer.six through its per-character
   boxes (`LTChar`), with layout analysis off.
2. **Lines and words.** The same grouping code runs on both libraries' glyphs
   (`glyphs.lines`), so the comparison isolates the glyphs.
3. **Value boxes.** Each labelled value is searched for on the page by its printed text. For
   line items, the search covers only the row that holds the line's description. The value's
   box is the union of its glyphs. Every place the value appears is checked, not just the
   first.
4. **The judge.** A box passes when the text poppler's `pdftotext` finds inside it equals the
   labelled value. Poppler is a third reader, independent of both libraries. The crop is pulled
   in 0.25 pt on each side, so a box that ends where the next character starts does not catch
   it.
5. **Word boxes.** Every word on every page is checked the same way, labelled or not.
6. **The control.** pypdf's text visitor is used as reported, with none of the handling: each
   run starts at the text matrix's origin, uses the size given to `Tf`, and its characters are
   spread at half that size. If the judge passed the control, the judge would be too lenient.
   It does not.

Times are the best of three runs.

## The wild set

The PDFs, sources, labels, digests and producer scripts are in `corpus/invoices/wild/`.

| File | Producer and route | Layout | Expected |
| --- | --- | --- | --- |
| chrome-1.pdf | Chrome 158 headless print (Skia/PDF) | two-column header, right-aligned totals | posted |
| chrome-2.pdf | Chrome 158 | 36-line table over two pages, header row repeated, labels above values, two wrapped descriptions | posted |
| chrome-3.pdf | Chrome 158 | header in a side column; "Bill No.", "Your order", "Payment due"; quantity column first | held: `price_variance` (breaker at 13.00 against PO 12.50, 4%) |
| chrome-4.pdf | Chrome 158 | monospace; forced page break, with totals and bank details on page 2 | posted |
| chrome-5.pdf | Chrome 158 | chrome-1 with CSS `opacity: .7` on the remit and ACH footer, which Chrome draws inside a form XObject | posted |
| quartz-1.pdf | cupsfilter, plain text through cgtexttopdf (Quartz) | plain text, columns made of spaces, two-column header | posted |
| quartz-2.pdf | AppKit text print, the path TextEdit uses (Quartz) | header and table on tab stops, right-aligned numbers | held: `qty_exceeds_received` (20 chairs billed, 16 received) |
| libreoffice-1.pdf | LibreOffice 25.8.7.3, from flat ODF text (`.fodt`) | two-column header in a borderless table, bordered line table, right-aligned totals | posted |
| libreoffice-2.pdf | LibreOffice, `.fodt` | centred letterhead, address window, details on tab stops; euros, "1.234,56" and "12.11.2026" | posted |
| libreoffice-3.pdf | LibreOffice, `.fodt` | header on tab stops, quantity column first, fully bordered table, a customer reference but no PO | held: `no_po` |
| libreoffice-4.pdf | LibreOffice, `.fodt` | 30-line table over two pages, header row repeated, labels and values on tab stops | posted |
| libreoffice-5.pdf | LibreOffice, from a `.docx` LibreOffice saved | labels right-aligned beside values, no SKU column, no shipping line | posted |
| libreoffice-6.pdf | LibreOffice, `.docx` | details in a bordered grid, labels above values, a notice of new bank details | held: `bank_details_changed` (account differs from the vendor record) |

**Quartz routes.** cupsfilter on this Mac has no RTF filter; it converts only plain text. So
quartz-2 goes through `rtf2pdf.swift`, which prints the RTF with AppKit's text system, as
TextEdit does.

**LibreOffice route.** LibreOffice is not installed on the Mac. The six files were converted
in a container from `linuxserver/libreoffice@sha256:2c7371433a759d1e76e785e57c7aa4b8230fa9b6b46e42e9318b158cd81a93d1`
(LibreOffice 25.8.7.3 on Alpine, arm64, image build 25.8.7.3-r0-ls12). `make.sh` runs one
container per file with `--rm`, so none is left behind; the image stays on the Mac for a
rerun. Word is not installed, so the plan's two Word slots are LibreOffice `.docx` exports.

**chrome-5** is the copy of chrome-1 from the advisor's check F, without the emoji. Its
source differs from chrome-1's by one `style` attribute, so its labels are chrome-1's. It makes
the mix 9 to post and 4 to hold.

**Labels.** The 110 line items and every header field were written by hand from the sources.
`tests/invoices/test_wild_set.py` checks:
- every printed value is in its source;
- the amounts add up;
- each invoice agrees with the demo-ERP records it names (`erp_records.json`), and a held
  invoice breaks exactly the rule its reason names (`price_variance`, `qty_exceeds_received`,
  `no_po` or `bank_details_changed`);
- the PDFs match their pinned digests.

## What each producer writes

These figures were read straight from each content stream.

| File | Show operators | Most glyphs in one | `Tf` sizes | Text moved by `cm` | Fonts |
| --- | --- | --- | --- | --- | --- |
| chrome-1 | 790 | 2 | 10.66 to 29.33 | 2 (page flip and margin) | composite, `/W` widths |
| chrome-2 | 2,598 | 23 | 10 to 24 | 4 | composite, `/W` widths |
| chrome-3 | 597 | 17 | 10 to 34.66 | 2 | composite, `/W` widths |
| chrome-4 | 1,034 | 1 | 13.33, 17.33 | 4 | composite, `/W` widths |
| chrome-5 | 642 | 2 | 10.66 to 29.33 | 3 | composite, `/W` widths; the footer's 148 shows are inside one form |
| quartz-1 | 62 | 80 (a whole line) | 1 only | 62 (every line) | simple, `/Widths`, MacRoman, no ToUnicode |
| quartz-2 | 51 | 85 | 1 only | 84 | simple, `/Widths`, MacRoman, no ToUnicode |
| libreoffice-1 | 61 | 62 | 8 to 20 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-2 | 59 | 92 | 8 to 17 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-3 | 49 | 80 | 8.5 to 14 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-4 | 187 | 81 | 8 to 15 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-5 | 42 | 127 | 8.5 to 22 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-6 | 46 | 76 | 8 to 17 | 0 | simple subsets, `/Widths`, ToUnicode |
| corpus sample (reportlab) | 7 | 62 | 10, 12 | 0 | standard 14, no widths |

Only chrome-5 draws a form XObject (one). No file uses a Type3 font or sets a text render mode
(`Tr`).

Each item the advisor's spike found shows up here:
- quartz-1 draws each line as one run, table columns included, and moves it with `cm`.
- Both Quartz files set `Tf` to 1 and put the real size in the matrix.
- Chrome writes subset composite fonts whose widths are only in `/DescendantFonts` `/W`.

Chrome also flips the page with `.24 0 0 -.24 0 792 cm` and writes each glyph's text matrix
upside down, so a position read from `Tm` alone is wrong.

LibreOffice writes TrueType and Type1 subsets as simple fonts with no `/Encoding`, a
`/Widths` array and a ToUnicode map, and draws whole lines in one run with `TJ` kerning. It
sets no `cm` offset, so the control reader gets about a third of its boxes right; the
handling still decides the rest (spacing inside runs and the font's real widths).

## Results

Boxes are value boxes that pass. Words are word boxes that pass. Agreement counts glyphs
placed within 0.1 pt by both libraries.

| File | pypdf boxes | pdfminer.six boxes | control boxes | pypdf words | pdfminer.six words | control words | Agreement | pypdf ms | pdfminer.six ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| chrome-1 | 28/28 | 28/28 | 0/28 | 136/136 | 136/136 | 0/121 | 725/725 | 8.1 | 14.7 |
| chrome-2 | 196/196 | 196/196 | 1/196 | 549/549 | 549/549 | 2/549 | 2,325/2,325 | 23.7 | 41.7 |
| chrome-3 | 33/33 | 33/33 | 0/33 | 130/130 | 130/130 | 0/130 | 656/656 | 7.1 | 12.7 |
| chrome-4 | 54/54 | 54/54 | 0/54 | 185/185 | 185/185 | 0/185 | 929/929 | 13.5 | 26.3 |
| chrome-5 | 28/28 | 28/28 | 0/28 | 136/136 | 136/136 | 0/121 | 725/725 | 8.7 | 15.4 |
| quartz-1 | 33/33 | 33/33 | 0/33 | 134/134 | 134/134 | 0/134 | 949/949 | 8.1 | 11.4 |
| quartz-2 | 28/29 | 28/29 | 0/29 | 116/117 | 116/117 | 1/98 | 638/638 | 4.4 | 6.5 |
| libreoffice-1 | 38/38 | 38/38 | 32/38 | 132/132 | 132/132 | 78/132 | 674/674 | 4.8 | 7.1 |
| libreoffice-2 | 34/34 | 34/34 | 27/34 | 135/135 | 135/135 | 62/137 | 723/723 | 4.1 | 6.4 |
| libreoffice-3 | 27/27 | 27/27 | 16/27 | 109/109 | 109/109 | 53/110 | 594/594 | 3.8 | 6.2 |
| libreoffice-4 | 163/163 | 163/163 | 97/163 | 399/399 | 399/399 | 188/407 | 1,882/1,882 | 12.3 | 18.1 |
| libreoffice-5 | 28/28 | 28/28 | 21/28 | 98/98 | 98/98 | 44/98 | 552/552 | 3.7 | 6.3 |
| libreoffice-6 | 28/28 | 28/28 | 21/28 | 114/114 | 114/114 | 48/114 | 565/565 | 3.9 | 7.1 |
| **Wild set** | **718/719** | **718/719** | **215/719** | **2,373/2,374** | **2,373/2,374** | **476/2,336** | **11,937/11,937** | | |
| corpus sample | | | | 29/29 | 29/29 | 8/29 | 178/178 | 0.6 | 0.9 |

The raw output is in `builds/invoices/measure-results.json`.

**By producer:**

| Producer | pypdf | pdfminer.six |
| --- | --- | --- |
| Chrome | 339/339 value boxes, 1,136/1,136 words | 339/339, 1,136/1,136 |
| Quartz | 61/62 value boxes, 250/251 words | 61/62, 250/251 |
| LibreOffice | 318/318 value boxes, 987/987 words | 318/318, 987/987 |

**The one failure, the same for both.** quartz-2's header prints "Quillon Office Interiors"
with an "fi" ligature glyph. Both libraries read it as U+FB01 at the same place, and Docket
normalizes that to "fi". Poppler drops the glyph: its plain `pdftotext` of the page also
prints "Quillon Of ce Interiors". So the judge reads the box as "Quillon Of ce Interiors". The
same name in the remit line, with no ligature, passes. It stays counted as a failure for both
libraries.

## Before and after

Every change to the reader made after the wild set was first read. "Reader" here covers
`glyphs.py` (glyphs, lines and words) and, from phase 2, `reader.py` (fields and line items).

| Change | Why | Wild set before | Wild set after |
| --- | --- | --- | --- |
| Read string operands with pypdf's `original_bytes` instead of `get_original_bytes()` | pypdf decodes `<0032>` as UTF-16 while parsing, and `get_original_bytes()` adds a byte order mark when it gives the codes back. So every Chrome glyph came with a phantom U+FEFF glyph that pushed it right. Any two-byte hex string that starts with a zero byte hits this. | pypdf: Chrome 0/311 value boxes, 4 of 994 word boxes; Quartz unchanged | Chrome 311/311, 1,000/1,000 |
| The allowlist (advisor B and C, adopted 2026-11-28): a page whose text the reader has not measured is held as `unreadable_text` with its trigger, and invisible text (render modes 3 and 7) is skipped | Written from the advisor's verdict, not from a wild-set result. | 690/691 value boxes, 2,237/2,238 words, 12 files | the same; no page of the twelve is held |
| Read form XObjects (the lead's decision of 2026-11-28, built to advisor C and D): a form runs as if wrapped in `q` and `Q` with its `/Matrix` applied first; a form with no `/Resources` uses the page's; fonts and forms are cached by object, not by name; a cycle holds the page as `form_cycle`; more than 5,000 form draws, or forms nested more than 50 deep, hold it as `form_limit`. Images are still passed over and Type3 still holds. | Check F showed that Chrome draws text under CSS `opacity` inside a form, so the hold caught ordinary Chrome invoices. chrome-5 was added to the wild set for this change. | 12 files: 690/691 value boxes, 2,237/2,238 words. chrome-5: held as `form_xobject`, no glyphs | 12 files: the same. chrome-5: 28/28 value boxes, 136/136 words, its 800 glyphs where chrome-1's are (largest difference 1e-13 pt) |
| Hold a page whose annotation appearance (`/AP /N`) or tiling-pattern cell shows text, as `annotation_text` or `pattern_text`; neither is read. Links and annotations that draw no text pass (rule B on a sibling path, the lead's decision) | Viewers draw these, not the page's content, so their text would otherwise be lost without a word. | 13 files, no page held | the same: none of the 13 has an annotation or a text pattern |

### The field reader (phase 2)

The field reader (`reader.py`) was first frozen at commit 9a9e8a4, before it read the wild set,
and layout F was written only after that. The gap fixes below were made after reading both,
so **the wild set and layout F are dev sets** from then on: they are reported with each
change's before and after, and "never seen" belongs only to the blind set (plan, "The blind
set"). Reports: `evals/invoices/seed-23.md` and `evals/invoices/wild.md`.

**One more limit on the wild set:** the reader's author also wrote the wild set's sources and
label wording. It tests other producers, not wording the reader has never met.

| Change | Why | Wild set before | Wild set after |
| --- | --- | --- | --- |
| First run of the frozen reader | baseline | (none) | header fields 132/156, line items 70/107, boxes 459/461 |
| Eval scoring, not the reader: a value the page does not print (no shipping line) is right when the reader reads nothing; the vendor name and remit-to are compared with the printed text | The wild labels write an unprinted shipping charge as 0.00 and the vendor name in its record's case; matching the printed name to the record is control 3's job (PR 2). Made after seeing the first run. | header fields 132/156, boxes 459/461 | header fields 136/156, boxes 461/463; seed 21 unchanged |
| Form reading (the glyph change above), after the freeze | The lead's decision; not made from an eval result. | 13 files: header fields 137/169, line items 70/110, boxes 461/463, one page held (`form_xobject`, chrome-5) | 13 files: header fields 148/169, line items 73/110, boxes 487/489, no page held. The first 12 files are unchanged (136/156, 70/107, 461/463); chrome-5 now reads as chrome-1 does (12/13, 3/3, 26/26). Seed 21 (2,026/2,028 header fields, 780/780 lines, 5,326/5,326 boxes), seed 23 A to E (1,768/1,768, 558/558, 4,053/4,053) and layout F (254/260, 0/165, 185/185) are unchanged. |
| Gap 6: the bank account is taken from the start of the text after its label (punctuation left behind, IBAN groups spaced or not, the next line's start when the label ends its line), boxed by its own glyphs; the reading reports bank wording and every account read | The advisor's review of the six gaps (2026-11-29), adopted by the lead. Fails open otherwise: an account before a full stop read `not_found`. | bank account 9/13, header fields 148/169, boxes 487/489 | bank account 13/13, header fields 152/169, boxes 491/493. Seeds and F unchanged. |
| Gap 1: a header phrase the reader does not know, between the first and last known titles, becomes an unnamed column whose cells are ignored | Same verdict | F: header 254/260, lines 0/165, boxes 185/185. Wild: 152/169, 73/110, 491/493 | F: 260/260, 165/165, 1,011/1,011. Wild unchanged. Seeds unchanged. |
| Gap 3: "extension" and "unit" are column titles, with the longest title in a row winning its column; the list stops growing here | Same verdict | wild: header 152/169, lines 73/110, boxes 491/493 | wild: 154/169, 106/110, 658/660. Seeds and F unchanged. |
| Gap 2: inside an open table, a line with no letter or digit is passed over | Same verdict | wild: lines 106/110, boxes 658/660 | wild: 110/110, 678/680. Seeds and F unchanged. |
| Gap 4: for subtotal, tax, shipping and total, the label must start its cell and the last label wins | Same verdict | every eval as after gap 2 | unchanged: gaps 1 to 3 already read the tables whose rows leaked. Its built test fails without it. |
| A bare "unit" ranks below every other unit-price title, so beside "Price" or "Rate" it is a column of its own | The advisor's round-2 verdict (2026-11-29), adopted by the lead. A "Unit" column before "Price" took the unit-price column: 0 lines with a unit of measure, and a pack size of 100 read as the unit price | every eval as after gap 4 | unchanged on every set. Both header orders and the pack-size case read `checked` in built tests. |
| A form field whose own or inherited value is a non-empty text string, or a free-text note with contents, holds the page as `annotation_text`, appearance stream or not | Same verdict. A viewer may draw that text itself, and such a page read as `text` with no trace | no page held on any set | no page held on any set; none has such an annotation |
| A choice field (list or combo box) whose own or inherited value is an array holding a non-empty text string, or a free-text note with non-empty rich text (`/RC`) and empty contents, holds the page as `annotation_text` | The lead's decision: siblings of the row above that still failed open | no page held on any set | no page held on any set; none has such an annotation |
| A list box (a choice field without the combo flag) whose options hold text holds the page as `annotation_text`, whatever is selected; a combo box with nothing selected passes | The lead's decision: a viewer draws a list box's options as text, the sibling of the row above | no page held on any set | no page held on any set; none has such an annotation |
| Bank wording leaves out words in a read item row's cells; a note joined to the last row's description still counts | Same verdict. "wire" in product rows made control 4 (PR 2) hold invoices that should post | invoices with bank wording and no account read: seed 21 3, seed 23 7 (two expected to post), wild 0 | seed 21 0, seed 23 0, wild 0. Evals unchanged. |

Where the six gaps stand:

1. **An unknown table column** (F's `UOM`): fixed by gap 1.
2. **A rule made of characters** (quartz-1): fixed by gap 2.
3. **Column titles outside the list** ("Extension", "Unit"): fixed by gap 3. "Price Each" was
   already listed.
4. **An unread table leaking into the totals:** gap 4 stops a label in the middle of a phrase
   and a column title above the totals. A description that starts with a label word
   ("Shipping label, ...") in a table the reader cannot find is still taken when no later
   label follows. It reaches `checked` only if subtotal, tax and shipping still add up to the
   total with it, and PR 2's line-item rule holds an invoice with no lines read.
5. **Remit-to by its label:** deferred to PR 2 (control 3 needs only "the record's address
   appears in the text read"). Wild: right on 1 of 13.
6. **A bank account in a sentence:** fixed; bank account 13 of 13. PR 2's control 4 holds bank
   wording with no account read.

### The reader as frozen for the blind set

Frozen at commit 77e67a4 (2026-11-29). This is the final freeze for the blind set. Earlier
freezes, at a695670, bb2aa41 and fbcc0c3, each came before a later annotation or reader
change logged above. File digests (SHA-256):

| File | SHA-256 |
| --- | --- |
| `docket/invoices/glyphs.py` | `d43693da46265c1e29227f668073ca5ae84aca8b118c14178f1d87f00d8cc9f4` |
| `docket/invoices/reader.py` | `217cb607a57b68c05e1c1e6aac3bc2a619ed28e36fc024e57c8854bf20ba8b39` |
| `docket/invoices/erp_data.py` | `a7bbb6d7572654f0bf491933419275058905db2674fe32b169f51fd0603f1e27` |

Results at that commit:

| Set | Header fields | Line items | Boxes |
| --- | --- | --- | --- |
| Seed 21, A to E | 2,026/2,028 | 780/780 | 5,326/5,326 |
| Seed 23, A to E | 1,768/1,768 | 558/558 | 4,053/4,053 |
| Layout F (dev set) | 260/260 | 165/165 | 1,011/1,011 |
| Wild set, 13 files (dev set) | 154/169 | 110/110 | 678/680 |

Any change after this commit is logged here with its before and after.

### The blind set, run once

A builder from another vendor wrote 24 invoices in 8 templates from `blind-kit.md` alone
(its commit 3b002d2). They were copied unchanged into `corpus/invoices/blind/`, printed
with the kit's `make.sh` (Chrome 158.0.8127.38, LibreOffice 25.8.7.3 from the pinned image,
macOS 27.0.1 Quartz) and pinned in `digests.json`.

**Labels checked before scoring, with poppler, not the reader.** Every `printed` part was
looked for on one line of `pdftotext` and `pdftotext -layout` output: 0 disagreements. A
second check, for multi-line labels printed on one line, flagged chrome-c-1 to 3's remit-to;
each part is on its own line, and the flag came from "Nederland" also appearing in the
buyer's name beside it. Fields labelled as not printed (currency shown only as `$`, no
shipping or tax line) were confirmed absent; quartz-g's "Tax ID" is not a tax amount.

Label corrections: none.

**The run:** `docket invoice eval --set blind --crops poppler`, once, at 6dd1fdf, with the
reader files identical to the frozen commit 77e67a4. Report:
`evals/invoices/blind-first-run.md`, kept as published (`blind.md` is now the dev-set rerun
below).

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| Header fields | 204 | 312 | 65.4% | 60.0% to 70.5% |
| Line items, four columns | 13 | 54 | 24.1% | 14.6% to 37.0% |
| Boxes | 207 | 212 | 97.6% | 94.6% to 99.0% |
| Line SKU | 13 | 27 | 48.1% | 30.7% to 66.0% |

**Lines fully read on 2 of 8 templates** (chrome-b and libreoffice-f). No line was read that
is not on an invoice, and no page was held. Per field, of 24: vendor name 12, remit-to 6,
tax id 18, invoice number 6, invoice date 21, due date 15, PO 18, currency 24, subtotal 3,
tax 18, shipping 24, total 15, bank account 24.

No wrong value reached `checked`. Wrong values were read for the vendor name (12, at `read`),
remit-to (9, at `read`) and the invoice date (2, at `suggested`); the rest of the misses are
values not found. Wrong postings are counted by PR 2's outcome eval.

**Each miss and its cause**, by template (header misses out of 39 per template, then lines):

| Template | Misses | Cause |
| --- | --- | --- |
| chrome-a | 9 header; lines 0/7 | The invoice number sits under a bare "Invoice" title; the due date is labelled "Pay by" and the subtotal "Merchandise", neither in the label lists. The quantity column is titled "Shipped", so the table is not found. |
| chrome-b | 6 header; lines 7/7 | The vendor's name is centred and its address lines right-aligned, so no address line starts under the name (remit-to). The total is labelled "Invoice balance". |
| chrome-c | 29 header; lines 0/7 | Dutch labels and column titles, none in the lists: Btw-id, Factuurnummer, Vervaldatum, Uw inkooporder, Excl. btw, Btw 21%, Totaal te betalen, Artikel/Omschrijving/Aantal/Stukprijs/Bedrag. The title "Factuur" is the largest heading, so it is read as the vendor name; remit-to then finds no address and no vendor is matched. With no labelled date, the invoice date is suggested from the first unlabelled date, the due date: wrong on 2 of 3. |
| libreoffice-d | 6 header; lines 0/7 | "Remit to" is followed by a sentence pointing at the top of the page, read as the address. The subtotal is labelled "Goods total". The description column is titled "Material", not in the list, so the part-number column is taken as the description and "Material" becomes an ignored column: every description is read as the part number. |
| libreoffice-e | 28 header, 2 boxes; lines 0/7 | German labels and column titles, none in the lists: USt-IdNr., Rechnungsnummer, Bestellnummer, Zahlbar bis, Nettobetrag, Umsatzsteuer, Rechnungsbetrag, Pos./Bezeichnung/Art.-Nr./Menge/Einzelpreis/Betrag. "Rechnung" is read as the vendor name, so no vendor and no locale: 02.11.2026 stays ambiguous (e-2). The suggested dates on e-1 and e-3 are right but boxed with their label word "Rechnungsdatum". |
| libreoffice-f | 12 header; lines 6/6 | The top line "Invoice CFS-10846" is the largest heading, read as the vendor name; remit-to then takes the real name with the address. The invoice number is in that heading. The subtotal is labelled "Product total". |
| quartz-g | 6 header; lines 0/7 | The invoice number is in the heading "PARTS INVOICE TR-9642". The subtotal label "Parts subtotal" does not start its cell (gap 4's rule). In the monospaced text the titles "Stock no." and "Part description" print as one phrase, so the description column starts at the word "description" and each description's first word falls outside the table. |
| quartz-h | 12 header, 3 boxes; lines 0/6 | "Service Invoice" is read as the vendor name, so remit-to takes the lines under it. The invoice number follows a bare "Invoice". "Service subtotal" does not start its cell. The amount column is titled "Charge", not in the list, so the table is not found. The suggested invoice dates are right but boxed with "Issued". |

Grouped: labels or titles outside the lists (English, Dutch, German) account for most misses;
a document title taken as the vendor name for 4 templates; the gap-4 start-of-cell rule
costs 6 subtotals; suggested dates are boxed with their label word (5 boxes). The fix round
below follows from this run.

### The fix round on blind-1

The lead chose one logged round of reader fixes after the blind run. The advisor designed it
(`advisor-out-fixround.md`, briefed by `advisor-brief-fixround.md`): structural rules rather
than new words. From here **blind-1 is a dev set.** Its first-run numbers above (header fields
65.4%, line items 24.1%) stay as the first run, and that run's report is kept as
`evals/invoices/blind-first-run.md`. "Never seen" now belongs to blind-2. Dutch and German
labels stay out of the rules (PR 7); the structural rules may still lift those invoices'
names and totals. Each change has a test that builds its PDF inside the test and fails
without it. Seed 21 moves with seed 23 throughout.

| Change | Why | Before -> after |
| --- | --- | --- |
| **Totals guard.** The total, tax and shipping are checked only when every money amount outside the item table (a word with cents) was taken by a totals field or equals the total; the rest are reported on `Reading.unclaimed_amounts` for PR 2 to hold on. An amount equal to the total restates it (an "Amount due" box, a remittance stub): if the wrong total was read, the restated true amount differs and still holds it. | The frozen reader passed subtotal + tax + shipping = total when tax and shipping were simply not found: "Subtotal 500 / Total before tax 500 / GST 10% 50 / Balance payable 550" read a total of 500.00 at `checked`. Built first on the amount rows next to the totals; that still let the wrong total through with the balance a note line away, in a box further down, in an "Amount due" box at the top, or in a sentence (each built as a test), so it covers every amount, by the lead's decision. | Unchanged on every set, both times: header fields, lines, boxes and checked totals (seed 23 148, wild 12, blind-1 0 at the first version; 148, 13, 12 at the second). |
| **Vendor name:** a phrase holding a document-title word (invoice, factuur, rechnung, bill, statement) is passed over, so the next candidate is taken, or none. | f ("Invoice CFS-10846"), h ("Service Invoice"), c ("Factuur") and e ("Rechnung") read their title as the vendor. | Blind-1: header 204 -> 232 (vendor name 12 -> 24, remit-to 6 -> 15, PO 18 -> 24, invoice date 21 -> 22 once e's vendor and locale are known), boxes 207/212 -> 234/240. Seed 23, F and wild unchanged. |
| **Invoice number on the title line,** tried after every label: an ID-shaped token (four or more characters with a digit, not a date or an amount) after the title on its line, or the one token under it. A title is at most three words with nothing after its title word but that token, so "Bill to" and sentences are not titles. | a, f, g and h print the number with the title. A plain "invoice" label would read "91" (a street number) and "16/5/24" at `read`; tests keep both not found. | Blind-1: header 232 -> 244 (invoice number 6 -> 18), boxes -> 246/252. Wild: header 154 -> 155 (libreoffice-3, the number under the title), boxes 678/680 -> 679/681. Seed 23 and F unchanged. No invoice number is read wrong on any set. |
| **Subtotal by position:** with no subtotal label and every line's amount read, the first amount in the totals block equal to the lines' sum. It starts at `suggested`, and `_raise` lifts it only through arithmetic (PR 7's precedent). | "Merchandise", "Goods total", "Product total", and "Parts subtotal" not starting its cell. | Blind-1: header 244 -> 253 (subtotal 3 -> 12), boxes -> 255/261, checked totals 0 -> 9. Wild: header 155 -> 156 (chrome-3's "Merchandise"), boxes -> 680/682, checked totals 12 -> 13. Seed 23 and F unchanged. |
| **Table columns by elimination,** replacing the part-number-to-description swap: a header missing one or two of the four columns gives them to its unknown titles, kept only when quantity x unit price = amount on every row and exactly one assignment does; never with both quantity and unit price unknown. | a's quantity is "Shipped"; d's description is "Material", and the swap read d's part numbers as descriptions. No seed or wild table used the swap. | Blind-1: lines 13 -> 27 of 54, all lines read on 2 -> 4 of 8 templates, header 253 -> 256 (a's subtotal is now placed), boxes -> 328/334. Seed 23, F and wild unchanged. One existing test changed in its own commit (c58cfc4): its unreadable table became readable, so one title changed to keep it unreadable; its assertions are unchanged. |
| **"Pay by"** labels the due date. | a. | Blind-1: header 256 -> 259 (due date 15 -> 18), boxes -> 331/337. Others unchanged. |
| **Remit-to text with no digit is not found.** | d's "Send payment to the address at the top of this invoice"; wild's "ACH details" and repeated vendor names. | Right reads unchanged. Wrong remit-to reads turned to not found: wild 5, blind-1 3. |
| **Suggested dates are boxed without their label word.** | e's "Rechnungsdatum", h's "Issued". | Blind-1: boxes 331/337 -> 337/337. Others unchanged. |
| **Total by position:** with no total label, the last amount in the totals block equal to subtotal + tax + shipping, at `suggested` until arithmetic checks it. | b's "Invoice balance"; on each seed, the six unknown-labels invoices' "Please pay". | Blind-1: total 15 -> 18, header 259 -> 262, boxes -> 340/340, checked totals 12 -> 15. Each seed: checked totals 148 -> 154, and under the old scoring header fields fall (seed 21 2,026 -> 2,020, seed 23 1,768 -> 1,762), restored by the next row. Wild and F unchanged. |
| **Eval scoring, not the reader:** a field whose label is outside the lists (`labelled: false`) also counts right when the reader's value equals the labelled one and reached `checked` through arithmetic. | The lead's decision: the value is right and confirmed the way PR 7's model values will be; scoring it wrong would understate the reader. The gold labels are unchanged, and those invoices still end held as `fields_missing`: their invoice number stays unread (tested). | Seed 21: header 2,020 -> 2,026 of 2,028, boxes 5,326 -> 5,332. Seed 23: 1,762 -> 1,768 of 1,768, boxes 4,053 -> 4,059. F, wild and blind-1 have no such field. One existing test changed in its own commit (01308b3). |
| **A label's value must start its candidate, and a label below ends the search:** a labelled date is taken only when it starts the candidate; the invoice number and PO take the candidate's first token only, when it holds a digit; under a label, a phrase starting another label stops the search below instead of being skipped. | The "Pay by" probes, the advisor's fixes (the lead's decision): "Pay by \| ACH or wire" above "Order date 2026-11-02" read a due date of 2026-11-02 at `read`, as did "Due upon receipt" above it, "Due" above "Shipped 2026-11-02 via UPS", and "Pay by" above "Invoice date" above "2026-11-02"; "Invoice # \| Ref. order 4500012345" read that order number as the invoice number. Each is a test. | No change on any set: every field value, level and box, every line and every unclaimed amount is the same (5,355 values compared). |

Results after the round:

| Set | Header fields | Line items | Boxes |
| --- | --- | --- | --- |
| Seed 21, A to E | 2,026/2,028 | 780/780 | 5,332/5,332 |
| Seed 23, A to E | 1,768/1,768 | 558/558 | 4,059/4,059 |
| Layout F (dev set) | 260/260 | 165/165 | 1,011/1,011 |
| Wild set, 13 files (dev set) | 156/169 | 110/110 | 680/682 |
| Blind-1, 24 files (dev set) | 262/312 (84.0%) | 27/54 (50.0%) | 340/340 |

Blind-1 per field, of 24: vendor name 24, remit-to 15, tax id 18, invoice number 18, invoice
date 22, due date 18, PO 24, currency 24, subtotal 15, tax 18, shipping 24, total 18, bank
account 24. All lines are read on 4 of 8 templates (chrome-a, chrome-b, libreoffice-d,
libreoffice-f). No wrong value reaches `checked` on any set. Report: `evals/invoices/blind.md`.

What blind-1 still misses:

- **chrome-b and libreoffice-d, remit-to (6):** the centred vendor block and the remit-to
  sentence (gap 5, deferred to PR 2's contains-check). d's is now not found instead of a
  wrong read.
- **chrome-c and libreoffice-e, Dutch and German (41 header fields, 14 lines):** labels and
  column titles outside the lists, left to PR 7. c's invoice date is still suggested from the
  due date, wrong on 2 of 3.
- **quartz-g, lines (7):** the monospaced titles "Stock no." and "Part description" print as
  one phrase, so each description loses its first word. A known miss, not fixed.
- **quartz-h, subtotal (3) and lines (6):** the title "Service rate" reads as two titles,
  description ("service") and unit price ("rate"), so the real description column, "Work
  performed", stays unknown and no assignment reads the rows. With no lines, the positional
  subtotal has no sum to match, and "Service subtotal" does not start its cell. The advisor
  expected elimination to read h; it does not.

Known limits the round leaves:

- A label word in the middle of a phrase is still a label: "Order date 2026-11-02" reads as
  the invoice date through its "date".
- The tax id takes the whole text after its label when it holds a digit: "Tax ID | see our
  VAT no. DE918560652 on file" reads "DE918560652 on file" at `read`. It fails closed, since
  `checked` needs an exact match with the vendor's tax id in the ERP.
- Only amounts with cents counted toward the totals guard, so "$550" without cents was not
  seen. The review round below counts every money form.
- Any money the reader cannot place keeps the total unchecked: a late fee in a sentence, a
  stub with another amount, the rows of a table it did not read (blind-1's c, e and h).

### The reader as frozen for blind-2

Frozen at commit 16ff225 (2026-11-29), for blind-2: 16 templates by blind-1's writer, 8 run
against this freeze and 8 sealed until the PR 7 freeze. An earlier
freeze at 29785e0 came before the anchor fixes logged above, which changed no result. The
results above are the results at 16ff225, and the reports rerun there are unchanged. File
digests (SHA-256); `field_eval.py` is included because the scoring changed in this round:

| File | SHA-256 |
| --- | --- |
| `docket/invoices/glyphs.py` | `d43693da46265c1e29227f668073ca5ae84aca8b118c14178f1d87f00d8cc9f4` |
| `docket/invoices/reader.py` | `35bbc0356469f80386749dac0265e213916430f9dd37d56402584f755eae6bac` |
| `docket/invoices/erp_data.py` | `a7bbb6d7572654f0bf491933419275058905db2674fe32b169f51fd0603f1e27` |
| `docket/invoices/field_eval.py` | `e136bf2754bb9e069448833bcc1b297bf615903137a0c471f4c7ab66a702de4e` |

Any change after this commit is logged here with its before and after.

### Blind-2, run once

The builder that wrote blind-1 wrote 16 new templates, two invoices each, from
`blind-kit.md` alone (its commit cdbaf80). Eight, picked at random before any was rendered,
run now; the other eight stay sealed until the PR 7 freeze, their source digests in
`corpus/invoices/blind-2/sealed.json`. Before the run, two of the eight were registered as
Dutch (chrome-e, libreoffice-k) and six as English. They were printed with the kit's
`make.sh` on the same renderers as blind-1 and pinned in `digests.json`.

**Not independent of blind-1.** The same writer and the same kit made both sets, and the
fix round was fitted to blind-1, so blind-2 measures how the reader does on more of that
writer's invoices, not on invoices in general.

**Labels checked before scoring,** with poppler, as for blind-1: 14 disagreements, each
corrected before the run.

- chrome-e-1 and chrome-e-2: Chrome prints the subtotal, tax and total without their cents
  ("€ 1.927,"), so those fields' printed text is now null, with the values kept. Reading
  nothing is right there, and so is the true value. e-1's subtotal was corrected too: its
  own row is cut the same way, but the check passed it because its one line's amount prints
  the same digits in full. Both invoices are now expected to hold as `fields_missing` (they
  were labelled posted, and held as `po_closed`).
- Nine descriptions that LibreOffice wraps onto two lines (libreoffice-g, -h and -k) are now
  two printed parts. The eval joins parts with a space, so their scoring is unchanged.

Fields labelled as not printed were confirmed absent; quartz-m's "Federal tax no." is a tax
id, not a tax amount.

**The run:** `docket invoice eval --set blind-2 --crops poppler`, once, at 93375fd, with
`glyphs.py`, `reader.py` and `erp_data.py` identical to 16ff225. `field_eval.py` differs from
the frozen file only by registering the set. Report: `evals/invoices/blind-2-first-run.md`,
kept as published (`blind-2.md` is now the rerun after the review round below).

**All lines are read on 3 of 8 templates:** 3 of the 6 English (chrome-f, libreoffice-g,
quartz-l) and 0 of the 2 Dutch.

| Group | Header fields | Line items | Boxes |
| --- | --- | --- | --- |
| English, 6 templates | 101/156 (64.7%, 57.0% to 71.8%) | 8/19 (42.1%, 23.1% to 63.7%) | 119/121 |
| Dutch, 2 templates | 28/52 (53.8%, 40.5% to 66.7%) | 0/7 (0.0% to 35.4%) | 14/14 |
| All 16 invoices | 129/208 (62.0%, 55.3% to 68.3%) | 8/26 (30.8%, 16.5% to 50.0%) | 133/135 |

Intervals are 95% Wilson; the real sample is 8 templates. Per field, of 12 English and 4
Dutch invoices: vendor name 10 and 2, remit-to 2 and 0, tax id 6 and 0, invoice number 4
and 2, invoice date 8 and 4, due date 4 and 0, PO 12 and 2, currency 12 and 4, subtotal 9
and 2, tax 12 and 2, shipping 6 and 4, total 6 and 2, bank account 10 and 4. The Dutch
subtotal, tax and total are chrome-e's, right because nothing can be read.

**No wrong value reached `checked`,** in header fields or line cells. Wrong values at `read`:
14 header fields, remit-to 10 and vendor name 4, and 6 line descriptions whose numbers are
right and checked. No line was read that is not on an invoice, and no page was held.

**Each miss and its cause**, by template (header misses of 26 per template, then lines):

| Template | Misses | Cause |
| --- | --- | --- |
| chrome-e (Dutch) | 8 header; lines 0/3 | Dutch labels and column titles, outside the lists (PR 7). Remit-to takes "Btw-identificatienummer …", the line under the vendor name. |
| chrome-f | 6 header, 2 boxes; lines 3/3 | The oversized invoice number "WM-17023" is the largest heading, so it is read as the vendor name. It sits two lines under "Invoice", past "Reference", so the title rule does not take it as the number either. "Remittance address" is not a remit-to label, and no address sits under the name. The total's box holds "1,384.00 USD", the currency code with it. |
| libreoffice-g | 10 header; lines 2/2 | "VAT registration", "Invoice reference", "Carriage" and "Remittance address" are outside the lists. In "Due for payment: 5 Nov 2026" the date does not start the text after the label "Due", so the anchor rule (16ff225) passes it over; the invoice date, in "Date of invoice: 6 Oct 2026", is suggested instead, and right. |
| libreoffice-h | 17 header; lines 0/4 | Two-digit years ("Sent: 10/19/26", "Due: 11/18/26") are not dates to the reader. "Invoice ID", "Employer ID", "Transportation", "Net due" and "A/C for deposits" are outside the lists, and remit-to takes "Employer ID: 00-7814308". The title "Item detail" matches "item", a SKU title, so the real description column is taken as the SKU, and elimination gives the description to "Order lineMaterial" (line number and material code run together): the arithmetic proves the numbers, not the description. 3 lines are read with that wrong description; h-2's second row is not read, after the first row's wrapped description. |
| libreoffice-k (Dutch) | 16 header; lines 0/4 | Dutch labels and column titles. The heading "Verkoopfactuur" ("sales invoice") is read as the vendor name, because title words are matched as whole words. Remit-to takes the reference line under it. |
| quartz-l | 4 header; lines 3/3 | "Ship charge" is not a shipping label, so the total is read but not checked. Remit-to takes only "47 Platen Street", the first line after "Remit to:". |
| quartz-m | 10 header; lines 0/3 | Two-digit years. "Federal tax no." and "Mail remittance to" are outside the lists, and remit-to takes the tax-number line under the name. In "Amount payable 816.00 USD" the currency code after the amount keeps it out of the totals block, so no total is placed by position. Each line's detail row ("Workshop job card: …") joins its description. |
| quartz-p | 8 header; lines 0/4 | "Invoice reference", "Net value" and "Invoice value" are outside the lists. "Due for payment: 28 Nov 2026" is passed over by the anchor rule, as on g. Each description sits on its own row above its numbers, and the header has no description title and an unknown amount title ("Line value"), so no table is read. |

Grouped: labels outside the lists, in English and Dutch, cause most misses; remit-to taken
from the wrong lines gives 10 of the 14 wrong values at `read`; two-digit years cost 8
dates; and three table shapes (descriptions on their own rows, a detail row under each
line, a SKU title matched inside "Item detail") cost 11 lines.

**What the anchor fixes cost here, a diagnostic, not a result.** After the run, the reader
as frozen at 29785e0, before the anchor fixes, was run on the same 16 invoices for
comparison. It differs on 6 fields: the due dates of libreoffice-g and quartz-p, right
there and not found at 16ff225 (4), and g's invoice dates, read there and suggested at
16ff225 (right both times). With it the header fields would be 133/208. None of the values
29785e0 read wrong is right at 16ff225. The reader is not changed.

One test expectation changed in phase 1: the quartz-1 column positions include the page's
`0.0001 Tc`, which adds 0.0012 pt per glyph at 12 pt.

### The review round, after blind-2

The PR 1 code review (slice 2510f2 on `reader.py`, slice 2ef187 on `glyphs.py`, the eval and
the replay) found six MEDIUM defects, and four test changes it judged weakened. Each defect
is fixed with a test that fails without it; each repaired test is its own tests-only commit.
The reader changed after blind-2, so from here **blind-2 is a dev set too.** Its first run
above stays as published (`evals/invoices/blind-2-first-run.md`: header fields 62.0%, line
items 30.8%, all lines read on 3 of 8 templates), and `evals/invoices/blind-2.md` is the
rerun after this round. The 8 sealed templates stay unseen.

| Change | Finding | Before -> after |
| --- | --- | --- |
| **Every money form counts against the total** (2510f2 f1, dea36d2). Money is any amount `parse_amount` reads that has cents or a currency sign or code, with or without a space ("50.00USD", "550.00 USD", "USD 550", "$550"). A bare number counts with a sign or code beside it, and a sign between two numbers belongs to the one after it ("18 € 88,50"). An amount placed by position is boxed without its code. | "Balance payable 550.00USD" under "Total before tax 500.00" let 500.00 reach `checked`, since only words ending in cents counted. | Seeds, F, wild and blind-1 unchanged (every value compared). Blind-2: quartz-m's "Amount payable 816.00 USD" totals are now placed by position and checked, right; header 129 -> 131, boxes 133/135 -> 135/137. chrome-e's cut totals ("€ 1.927,") are now listed as unclaimed. |
| **A wrapped description goes to the row it sits with** (2510f2 f2, 5573ed2). Lines with only a description are held until the next row is read, then split between the two rows at the widest gap from the previous row's numbers to the next row's, since rows are set further apart than the lines inside one. Even gaps follow the table's first row: if its description began above its numbers, later ones do too; if not, they stay with the row above, as before. A held line may sit up to 3.2 sizes below the line above it; only lines within 2.2 sizes join the row above. | A description printed from one line above its numbers went to the item above, and on the first item the table closed before its numbers. | Seeds, F, wild and blind-1 unchanged (every value compared). Blind-2: quartz-p's table is now read by elimination. Its numbers, subtotal and total are checked and right; its descriptions carry the stock code ("Stainless bow shackle, 16 mm SQ-815"), wrong at `read`. Header 131 -> 135, boxes 135/137 -> 139/141, line SKU 8/11 -> 8/15 (its four rows now count; the code is not read as a SKU). |
| **Clipped text is not read** (2ef187 f1, 4a5c5a4, 65517a5). A clip path is kept as the box around its points, intersected with the clip before it; a form's `/BBox`, and the glyphs of a text object shown in render modes 4 to 7 (at its ET), clip the same way. A glyph whose centre is outside the clip is not read. | Text that a clip or a form's box hides was read and could reach `checked`. | All 373 corpus PDFs (seeds 21 and 23, wild, blind-1, blind-2) give the same glyphs at the same places, and the same held pages: no new hold. |
| **`gs` sets the font** (2ef187 f2, 4a5c5a4). An `/ExtGState` `/Font` sets the font and size as `Tf` does, through the same checks, so a Type3 font set there holds the page. | It was ignored: wrong widths and boxes, and a Type3 font there was read. | As above. |
| **Values wrong at `checked` are counted, and the replay fails on any** (2ef187 f3, eaf6bdb, c784ea4): a header field or line cell at `checked` that is not right, any cell at `checked` in a row not on the invoice, and any value at `checked` on a scan, for seed 23, wild, blind-1 and blind-2. | The replay checked only that each report reproduced and seed 23's floors. | 0 on every set. |
| **A missing box, or one on the wrong page, is a miss** (2ef187 f4, eaf6bdb). A SKU's box is judged only when the SKU is right, as for header fields. | Both left the box count instead. | Seeds and F unchanged. Wild 680/682 -> 680/686, blind-1 340/340 -> 340/349, blind-2 139/141 -> 139/149. Each new miss is a currency read from a sign or code printed anywhere on the page, which the reader gives no box (wild 4, blind-1 9, blind-2 8). |

Tests repaired, each in its own commit: an invoice with no PO also has no PO number value
(2d6181e); printed values are checked against poppler's text of the pinned PDF, recorded with
each PDF's digest in `corpus/invoices/wild/pdftotext.json`, instead of the source with its tags
stripped, which joined separate elements and kept the style sheet (187198c); a SKU may be
missing only where the PDF does not print it (4e2f759); an unknown label's total must come by
position and be checked by arithmetic (ab575f1), and three placement tests in
`test_reader_gaps.py` must carry the positional rule too (014fa28). One test's PDF changed so
that its last line stays visible once text clipping applies, its assertions unchanged
(d048f93).

The clip here was the box around its path or its clipping glyphs, which still read text
inside that box but outside a curved or rotated path. The fix check below replaces it: a
clip that is not one rectangle now holds the page.

Results after the round:

| Set | Header fields | Line items | Boxes |
| --- | --- | --- | --- |
| Seed 21, A to E | 2,026/2,028 | 780/780 | 5,332/5,332 |
| Seed 23, A to E | 1,768/1,768 | 558/558 | 4,059/4,059 |
| Layout F (dev set) | 260/260 | 165/165 | 1,011/1,011 |
| Wild set, 13 files (dev set) | 156/169 | 110/110 | 680/686 |
| Blind-1, 24 files (dev set) | 262/312 | 27/54 | 340/349 |
| Blind-2, 16 files (dev set) | 135/208 | 8/26 | 139/149 |

Blind-2, first run -> after the round, a post-review change:

| Group | Header fields | Line items | Boxes |
| --- | --- | --- | --- |
| English, 6 templates | 101/156 -> 107/156 (68.6%, 60.9% to 75.4%) | 8/19 -> 8/19 | 119/121 -> 125/133 |
| Dutch, 2 templates | 28/52 -> 28/52 | 0/7 -> 0/7 | 14/14 -> 14/16 |
| All 16 invoices | 129/208 -> 135/208 (64.9%, 58.2% to 71.1%) | 8/26 -> 8/26 | 133/135 -> 139/149 |

English subtotal 9 -> 11 and total 6 -> 10 of 12; every other field unchanged. All lines are
still read on 3 of 8 templates. No value is wrong at `checked`. Wrong values at `read`: header
fields unchanged (14), line descriptions 6 -> 10 (quartz-p's four).

Digests at this round's tip:

| File | SHA-256 |
| --- | --- |
| `docket/invoices/glyphs.py` | `777b764b7d7e3513c5d8cdf9c59636c1af66291c1123a3fab685efb74ba262cf` |
| `docket/invoices/reader.py` | `f3c488deff3185acefd1f41e74a1162a764eec38b81c7c53e6c5e15de3825099` |
| `docket/invoices/erp_data.py` | `a7bbb6d7572654f0bf491933419275058905db2674fe32b169f51fd0603f1e27` |
| `docket/invoices/field_eval.py` | `b72ace0fd02e984549eef80d9a64507b60d3c0e67a016fe5fc352b57317c27d3` |

### The fix check on the review round

One check of the review fixes found five MEDIUM gaps; each is fixed once, with a test that
fails without it.

| Change | Finding | Before -> after |
| --- | --- | --- |
| **An amount grouped with spaces is money whole** (2510f2 item 1, d7b6db0). Money is found per phrase: numbers next to each other join into one amount when `parse_amount` reads them together ("1 500.00 USD"), at most six numbers, the longest first. An amount counts as taken only when all its digits sit inside a totals field's box. | "Balance payable 1 500.00USD" counted 500.00, so the wrong total read from "Total before tax 500.00" reached `checked`; "Please remit 1 500.00 USD" placed 500.00 or nothing. | Every value on every set unchanged. |
| **A description line the spacing cannot place joins neither row** (2510f2 item 2, 809bc80). Between two rows, a held line joins one only when a gap in the run from the previous row's numbers to this row's is wider than every other by more than 5% of the font size; otherwise, and under a repeated header, it joins neither and stays part of the table. The first-row habit is gone (the lead's decision: no guessing rule). The old 1.2x ratio would have called the seeds' 14.5 pt and 16 pt gaps even, which with this rule cuts every wrapped seed description (seed 23 lines 558 -> 519, under its floor). | With the first item one line long, a later item's first line, printed above its numbers, joined the item before; evenly spaced, that table and one wrapping below are the same on the page. | Seeds, F, wild and blind-1 unchanged. Blind-2: quartz-m-2's first line drops its "Workshop job card" detail row, now right; lines 8 -> 9 of 26, boxes 139/149 -> 143/153. quartz-p's second rows lose "Mooring thimble, 24 mm", the line above their numbers; wrong before and after. |
| **A currency code on an amount gives the currency** (2510f2 item 3, df6691c), found through the same money forms as the guard, beside the sign and word checks. | "500.00EUR" and "EUR500.00" were missed by `\bEUR\b`. | Every value on every set unchanged. |
| **A clip is applied exactly, as one rectangle along the page's axes** (2ef187, the advisor's rule; 9b60ce1). The form's `/BBox` and the page's crop box clip the same way. Any other clip holds the page as `clip_complex`; a glyph a clip cuts by more than 1 pt or 20% of its width (or height) holds it as `clip_partial`; a glyph wholly outside is not read. | The box around a clip read text a curved or holed clip hides, and the centre test read a glyph cut in half: "1500.00" with its 1 half hidden. The advisor counted all 119 clips in the 53 committed PDFs: every one a single rectangle along the axes. | All 373 corpus PDFs: the same glyphs at the same places, and no held page. |

Tests changed in their own commits: three glyph tests the clip rule overturns (ce0c73c: the
form test boxes grow so text at a form's origin keeps its descent, the mode 7 object leaves
the invisible-text test, and the box-approximation clip cases go); the first-row habit test
(4732136); and the wild label test, which now matches each printed part within one of
poppler's lines, so a value cannot run across a line break (9382533).

Results after the fix check:

| Set | Header fields | Line items | Boxes |
| --- | --- | --- | --- |
| Seed 21, A to E | 2,026/2,028 | 780/780 | 5,332/5,332 |
| Seed 23, A to E | 1,768/1,768 | 558/558 | 4,059/4,059 |
| Layout F (dev set) | 260/260 | 165/165 | 1,011/1,011 |
| Wild set, 13 files (dev set) | 156/169 | 110/110 | 680/686 |
| Blind-1, 24 files (dev set) | 262/312 | 27/54 | 340/349 |
| Blind-2, 16 files (dev set) | 135/208 | 9/26 | 143/153 |

Blind-2 by language after the fix check: English 107/156 header fields, 9/19 lines, 129/137
boxes; Dutch 28/52, 0/7, 14/16. All lines are read on 3 of 8 templates. No value is wrong at
`checked` on any set. Wrong line descriptions at `read` on blind-2: 10 -> 9.

Digests at the fix check's tip:

| File | SHA-256 |
| --- | --- |
| `docket/invoices/glyphs.py` | `bf049c06a9dc98fdf775dbefe43a4d0b0ce91d3b075c25581a9651e1ed2839c2` |
| `docket/invoices/reader.py` | `126f2021d6f7f321b742c4c917e4eaabac606f74b95f263841f8cb09da248b6f` |
| `docket/invoices/erp_data.py` | `a7bbb6d7572654f0bf491933419275058905db2674fe32b169f51fd0603f1e27` |
| `docket/invoices/field_eval.py` | `b72ace0fd02e984549eef80d9a64507b60d3c0e67a016fe5fc352b57317c27d3` |

### The tip review

A review of the fixes at the tip found two MEDIUM gaps. The advisor checked the first
(`advisor-out-guard.md`, briefed by `advisor-brief-guard.md`).

| Change | Finding | Before -> after |
| --- | --- | --- |
| **A sign or code in its own cell makes the number beside it money** (e69d79 f1, 34695d3). Money is found per line: a sign or code joins the number in the next cell, while numbers join into one amount only inside one cell. The unclaimed scan, the totals block and the currency check read it this way. | "Balance payable \| USD \| 550" under "Total before tax 500.00" put 500.00 at `checked`: per phrase, the 550 had no sign. | Every value on every set unchanged. |
| **A line held at a page break joins neither row when the table goes on** (e69d79 f2, 284f810). The lines held when a page ends are carried to the next page: if the table reads a row there, they join neither row; if not, they continue the last row, as before. | Page 1 ending with the next item's first line gave it to the item before, around the neither rule. | Seed 21 lines 780 -> 775, seed 23 558 -> 555 (99.5%; boxes 4,059 -> 4,044, judged on right lines only): a description that wraps below its numbers at a page break, in a multi-page invoice, loses its tail when the table goes on. F, wild, blind-1 and blind-2 unchanged. |

One test changed in its own commit (07ebec3, made exact in 233d220): the multi-page seed test
pins the row the page break cuts to page 1's text ("Kraft paper roll, 30 in x 1200 ft, 50",
without "lb"), with every other description exact.

**Known limit, deferred:** a footer printed under the held lines on the same page, such as
"Page 1 of 2", ends the table there, and the held lines go to the last row before they can be
carried. Page 1 ending with "Plain washer" and the next item's "Stainless hex bolt,", then
the footer, reads "Plain washer Stainless hex bolt," (reproduced). Descriptions only ever
reach `read`, and the numbers, subtotal and total stay checked.

**Known limits, closed by PR 2's rule.** The guard still misses money it does not recognise,
and each of these lets a wrong total reach `checked` beside a true balance: a bare "550" (no
cents, no sign), codes the reader does not know ("550AUD", "CHF 550", "AUD | 550") and
"550,-". The advisor's structural rule ends the class: every unclaimed word with a digit
outside the table blocks `checked`, claimed only by a read value's box, the total itself, a
typed parse, or a run from the vendor's record or the buyer's address. It costs 43 of 188
checked totals (23%) on the committed sets and needs a buyer address record, so it goes into
PR 2, where posting lives (plan.md, PR 2).

Results after the tip review:

| Set | Header fields | Line items | Boxes |
| --- | --- | --- | --- |
| Seed 21, A to E | 2,026/2,028 | 775/780 | 5,307/5,307 |
| Seed 23, A to E | 1,768/1,768 | 555/558 | 4,044/4,044 |
| Layout F (dev set) | 260/260 | 165/165 | 1,011/1,011 |
| Wild set, 13 files (dev set) | 156/169 | 110/110 | 680/686 |
| Blind-1, 24 files (dev set) | 262/312 | 27/54 | 340/349 |
| Blind-2, 16 files (dev set) | 135/208 | 9/26 | 143/153 |

No value is wrong at `checked` on any set, seed 23's floors hold, and all 373 corpus PDFs give
the same glyphs and no held page.

Digests at the tip (`reader.py` and `field_eval.py` refreshed after a comment-only change in
90db02f, with no change in behaviour):

| File | SHA-256 |
| --- | --- |
| `docket/invoices/glyphs.py` | `bf049c06a9dc98fdf775dbefe43a4d0b0ce91d3b075c25581a9651e1ed2839c2` |
| `docket/invoices/reader.py` | `c19be4e1ae95dec2b0dc4b3f1fba126256d5833224e34aaed491af7c7a37c8d0` |
| `docket/invoices/erp_data.py` | `a7bbb6d7572654f0bf491933419275058905db2674fe32b169f51fd0603f1e27` |
| `docket/invoices/field_eval.py` | `872d737adc0ad74e44b1a7caccf829579bb06332179192286de69c4ae289077f` |

### PR 2: the structural totals guard

The one reader change in PR 2, as the plan sets it out ("The totals guard becomes
structural", from `advisor-out-guard.md`; Cristian accepted its cost on 2026-11-29). Page-wide,
outside the item table, every word holding a digit keeps the total from `checked` unless it is
claimed:

1. it is one of the words of a value the reader read, inside that value's box;
2. it equals the total;
3. a typed parse took it whole: a full date, an `N%` word, or a labelled terms, page, routing
   or phone value;
4. it sits in a run of two or more adjacent words from the matched vendor's record or the
   buyer's own name and addresses.

Nothing is claimed by its line, zone or shape. Claim 4 needs a buyer record, so
`config/erp/buyer.json` holds the demo buyer the generator prints. Each hand-labelled set has
its own `buyer.json`, written from the bill-to and ship-to blocks its invoices print. Blind-2's
comes from its 8 run-now templates only. The blind kit names no standard buyer, so the sealed
templates may print another; when they run, a buyer they print that this file lacks keeps more
totals unchecked, never fewer. The
words left over are on `Reading.unclaimed` (it was `unclaimed_amounts`, which held money
only). `glyphs.py` is unchanged.

The four current field reports (seed 23, wild, blind-1 and blind-2) were rerun in place, the
lead's decision. They change only in their level counts. Every header field, line, box and
wrong-at-`checked` count is the same, and no value is wrong at `checked` on any set. The
first-run reports (`blind-first-run.*`, `blind-2-first-run.*`) and the recorded crops are
untouched. Values at `checked`, before (4536d13) and after:

| Set | Totals | Tax | Shipping |
| --- | --- | --- | --- |
| Seed 21, A to E | 154 -> 148 | 8 -> 8 | 37 -> 37 |
| Seed 23, A to E | 134 -> 128 | 6 -> 6 | 40 -> 40 |
| Layout F (dev set) | 20 -> 0 | 2 -> 0 | 6 -> 0 |
| Wild set (dev set) | 13 -> 6 | 13 -> 6 | 11 -> 5 |
| Blind-1 (dev set) | 15 -> 9 | 9 -> 6 | 12 -> 6 |
| Blind-2 (dev set) | 6 -> 2 | 4 -> 2 | 0 -> 0 |

That is 43 of the 188 checked totals on seed 23, wild, blind-1 and blind-2 (23%), as the
advisor's prototype measured. What keeps each lost total from `checked`:

- **Seed 23 (26):** layout F's "Customer ID: DEMO-0042" (20). On the unknown-labels invoices
  (6), the number under "Document ref", which is not read; these hold as `fields_missing`
  anyway. Seed 21 loses the same 6.
- **Wild (7):**
  - unlabelled phone numbers, "(555) 010-4417" (chrome-1, -3, -5, quartz-2, libreoffice-3);
  - "Customer account DDC-0042" (chrome-3);
  - the invoice number printed again on the remittance advice (chrome-4);
  - on libreoffice-2, the "Pos." and "Article" columns left of the table the reader reads, plus
    "30 days" with no terms label and "HRB 00418".
- **Blind-1 (6):** the invoice number again in a payment sentence (chrome-a). On quartz-g, the
  stock numbers: its known table limit puts them outside the table.
- **Blind-2 (4):** two-digit-year dates, which are not full dates (quartz-m). On quartz-p,
  "Invoice reference: SQ-31226", a label outside the lists.

**The 11 money forms the advisor tried**, each beside a total read from "Total before tax",
keep that wrong total at `read`: a bare "550", "550AUD", "AUD550", "CHF 550", "550 CHF", "AUD |
550", "550 | AUD", "550,-", "550.-", "550 | 00" and "(550)". Each form, and each claim at its
edge, has a test that builds its PDF (`tests/invoices/test_totals_guard.py`).

**Known limit, closed in the next round:** a line the item table takes as part of a row's
description is inside the table, so this guard does not see it. Reproduced: "Balance payable
550" in the description column directly under the last item, above "Total before tax 500.00",
joins that item's description, and 500.00 reaches `checked`.

Digests after the change:

| File | SHA-256 |
| --- | --- |
| `docket/invoices/glyphs.py` | `bf049c06a9dc98fdf775dbefe43a4d0b0ce91d3b075c25581a9651e1ed2839c2` |
| `docket/invoices/reader.py` | `e77f948732567e3ecea04f12b9aef5b69213f844c9064339a23b24eff599a0af` |
| `docket/invoices/erp_data.py` | `c25f5ece2691126a892e552d48c2a3e9815bf23ff6d5822b49a45d35ce7ec8ae` |
| `docket/invoices/field_eval.py` | `723b45d89cabe582fefea79e767d58744db63372bcd8cbdd35a9b703f101bd67` |

### PR 2: claims by record, and the table's end at its last priced row

From `advisor-out-posting.md` (the advisor's verdict on which claims are safe), built as the
lead set it out. Each new claim checks a word against the matched vendor's ERP record or a value
read at a label, never against its shape:

- **Claim 4** adds the vendor's phone and the descriptions on its PO lines to the record runs.
  A phone is never claimed by its shape: "(550)" is one of the 11 money forms.
- **Claim 5:** a word equal to one of the vendor's PO numbers or PO line SKUs, or, right after a
  customer or client label, the record's customer number.
- **Claim 6:** a word equal to the invoice number read at a label, when that number has a
  letter, "-" or "/" between its first and last digit. "550", "USD550" and "AR-48026" never
  qualify.
- **Claim 3, tightened:** a page number above the page count is not one. Before, a bare "550"
  under or beside "Page" was claimed, and a wrong total reached `checked`.
- **The table ends at its last priced row** for the guard. Description lines given to that row
  from below face the guard, with the PO line descriptions as claim-4 records. Lines held
  between rows are not routed: routing every wrapped line costs A-E 6 and F 4 postings in the
  advisor's prototype.
- **The vendor's currency (controls 1 and 8)** stands in when the invoice prints no currency
  sign (any Unicode currency symbol) and no ISO 4217 code anywhere, the PO read at a label is
  the vendor's, and both currencies agree. "£" or "All amounts in CHF" keeps it out. The bill
  says when its currency came from the record, and the outcome eval now counts a wrong currency
  as a wrong posting.

**Data added, from what the invoices print:**
- `config/erp/vendors.csv` gains `customer_number` and `phone`. Every demo vendor's customer
  number is DEMO-0042: layout F prints "Customer ID: DEMO-0042" for every vendor
  (`docket/invoices/layouts.py`). Phones, from the wild set's vendor blocks: V-1001 (555)
  010-4417 (chrome-1, -5), V-1003 (555) 010-7731 (chrome-3, libreoffice-6), V-1005 (555)
  010-2268 (quartz-1), V-1006 (555) 010-5584 (quartz-2), V-1008 (555) 010-3390
  (libreoffice-3). The other seven print none.
- `corpus/invoices/wild/erp_records.json` gets the same fields, since it mirrors the demo ERP
  (`test_erp_seed.py` compares them). Wild chrome-3 prints "Customer account DDC-0042",
  addressed to the wild set's buyer; the record holds DEMO-0042, so that word stays
  unexplained (the invoice is held for its price anyway).
- Blind-1 and blind-2 records: nothing added. Their invoices print no phone and no customer
  number; blind-2 was read from its 8 run-now templates only. Blind-1's "AR-48026" is a payment
  reference that changes with each invoice, not a customer number.

**Outcomes**, before (c8718b0) and after, with 0 wrong postings on every set both times:

| Set | Posted correctly | Held for the right first reason | Totals at `checked` |
| --- | --- | --- | --- |
| Seed 23, A to E | 60/60 -> 58/60 | 80/80 -> 79/80 | 128 -> 124 |
| Layout F (dev set) | 0/20 -> 18/20 | none to hold | 0 -> 18 |
| Wild set (dev set) | 3/9 -> 8/9 | 1/4 -> 3/4 | 6 -> 11 |
| Blind-1 (dev set) | 2/16 -> 3/16 | 2/8 -> 3/8 | 9 -> 12 |
| Blind-2 (dev set) | 0/10 -> 0/10 | 2/6 -> 2/6 | 2 -> 2 |

The postings are the advisor's prototype figures. The seed-23 floors hold: 58 of 60 posted (96.7%,
floor 90%), 79 of 80 held for the right reason (98.75%, floor 95%), 22 of 22 duplicates, bank
changes, currency mismatches and scans held.

What moved:
- **Layout F:** 18 post, by the customer number. inv-028 and inv-080 stay held: a wrapped
  description line under the last row, "packed in cartons of 12", is on no PO line.
- **Wild:**
  - chrome-1 and -5 post by the vendor's phone, and chrome-4 by its invoice number printed
    again;
  - quartz-1 and libreoffice-4 post in the vendor's currency, which is their PO's, with no
    currency printed;
  - quartz-2 and libreoffice-3 are now held for their own reasons (quantity, no PO), since the
    vendor's phone no longer holds them first.
  - libreoffice-2 stays held: the "Pos." numbers left of the table, "30 days" with no terms
    label, and "HRB 00418".
- **Blind-1:**
  - quartz-g-1 posts by its SKUs;
  - quartz-g-2 now holds as `line_not_on_po`, the merged-titles table limit;
  - quartz-g-3 is held for its own reason (PO closed).
- **The table's end costs**:
  - seed 23 A-E: inv-063 and inv-149, which held for "packed in cartons of 12" and "batch 7587,";
  - inv-119, held first for an unexplained "100" ahead of its bank change;
  - inv-156, which is still held for its arithmetic;
  - seed 21: 9 totals, all from the same wrapped lines.

Posted bills whose line description differs from the label, counted apart: 2 on seed 23 (cut
at a page break) and 1 on blind-1 (quartz-g-1, two descriptions missing their first word, the
monospace merged-titles limit; matched by SKU, with the PO lines, quantities and prices right).

**Field reports**, rerun in place: only level counts change, no value is wrong at `checked`
on any set, and the first-run reports and recorded crops are untouched. Values at `checked`,
before (c8718b0) and after:

| Set | Totals | Tax | Shipping |
| --- | --- | --- | --- |
| Seed 21, A to E | 148 -> 139 | 8 -> 8 | 37 -> 36 |
| Seed 23, A to E | 128 -> 124 | 6 -> 6 | 40 -> 40 |
| Layout F (dev set) | 0 -> 18 | 0 -> 2 | 0 -> 6 |
| Wild set (dev set) | 6 -> 11 | 6 -> 11 | 5 -> 10 |
| Blind-1 (dev set) | 9 -> 12 | 6 -> 6 | 6 -> 9 |
| Blind-2 (dev set) | 2 -> 2 | 2 -> 2 | 0 -> 0 |

So the guard now keeps 21 of the 188 totals the PR 1 reader checked on seed 23, wild, blind-1
and blind-2 from `checked` (11%; it was 43):
- 6 unknown-labels and 4 table-end on seed 23 A-E, and 2 table-end on F;
- chrome-3 and libreoffice-2 on wild;
- chrome-a's payment reference on blind-1;
- quartz-m's two-digit-year dates and quartz-p's unread "Invoice reference" on blind-2.

The 11 money forms still keep a wrong total at `read`. Each new claim has a test at its edge
(`tests/invoices/test_guard_claims.py`), and so does the vendor currency
(`tests/invoices/test_controls.py`).

Digests after the change:

| File | SHA-256 |
| --- | --- |
| `docket/invoices/glyphs.py` | `bf049c06a9dc98fdf775dbefe43a4d0b0ce91d3b075c25581a9651e1ed2839c2` |
| `docket/invoices/reader.py` | `4aecc6941d2cc714486f4ea15b23e4605d256ecb6a0b9245435fde693672acc5` |
| `docket/invoices/erp_data.py` | `825de2a5208feda122ddca918b99662a6f0a02e9a0e1fa4191ad796cebad763e` |
| `docket/invoices/controls.py` | `f0b99e09c099544ea24e709b43c8e8939852c1c4cdc460de11ec9cfc5ea925bc` |
| `config/erp/vendors.csv` | `b846aa103d38a5dd0551c1bfef8c1d81d9b9d44b1554c2309532141b9526594f` |

### PR 2: two guards on the claims by record

The lead's follow-up, checked by the advisor:

- **Claim 5 never explains a word that reads as an amount** (`parse_amount`, punctuation
  stripped as claim 2 does). An all-digit SKU or PO number equal to a balance, or "USD550", is
  refused. A PO number found with no label (suggested) was also explained by claim 1, as a
  value's own word. It is now left to claim 5, so the same refusal covers it.
- **A second currency's mark holds the invoice:** with a currency read, any currency sign or
  ISO 4217 code of another currency printed anywhere holds it as `fields_missing`, naming the
  marks. A code inside a run of two or more words from the matched vendor's PO line descriptions
  is passed over, by claim 4's test: "12 AWG" on a wire line is not the Aruban florin.
  `ErpLookup` gains a fifth call, `purchase_orders(vendor_id)`, for those descriptions. They
  come from all the vendor's POs, not only the one read: with no PO read, seed-23 inv-073 (a
  `no_po` invoice that prints "12 AWG") would have no descriptions to exempt the code, and would
  hold as `fields_missing` instead of `no_po`.
- **A "$" with letters right before it** ("C$", "A$", "HK$", "NZ$", "S$", "R$", "MX$") names
  another dollar. It counts as another currency's mark: with USD read it holds the invoice as
  `fields_missing`, and it keeps the vendor's currency out. "US$" is the US dollar's own mark:
  with USD read it does not hold, with EUR read it does. No invoice in these sets prints a "$"
  with letters before it.
- **Known limit:** a local abbreviation that is neither a sign nor an ISO 4217 code ("kr",
  "Fr.", "zł", "Rs") is not seen as a currency mark. With nothing else printed, the vendor's
  currency stands in for it when the vendor's PO is in that currency.

Nothing moved: every field and outcome report is byte-identical after the rerun, so the
figures in the round above stand. Tests: an all-digit SKU, "USD550", an all-digit PO number and
an all-digit customer number each stay unexplained (`test_guard_claims.py`). "CAD $550", "$"
with "€", "£", "C$550" and "HK$ 1,000.00" each hold; the read currency's own sign and code do
not, nor does "US$" with USD read; "12 AWG" holds unless it is on one of the vendor's PO lines (`test_controls.py`).

| File | SHA-256 |
| --- | --- |
| `docket/invoices/reader.py` | `cea652ae98a55f6dbc4cbe6aee099a93c62a1a24dc472077119eb18a8027f6d6` |
| `docket/invoices/controls.py` | `b61bd1522e073ce635ef8f615dff84e2ee243cbd22d09baa74f38226d7ce5a1d` |
| `docket/invoices/lookup.py` | `2c17b013b97c73fe6db757be40cba64d0e4ef464aa0af36ffb8293d1c642a98c` |

### PR 2: review fixes to the guard and the currency marks

From the PR review (records `reviews/2026-11-30-01-42-16-1f1a6f` and `-fe6f59`) and its fix
checks (`fix-1796004137879-44880a`, `fix-1796003900121-d89b6a`) and the tip review
(`2026-11-30-10-16-09-1f8ba1`):

- **Claim 1 takes only the parsed words.** A labelled invoice number or PO is the first token
  of the phrase after its label, and a labelled date its start; the whole phrase's words were
  claimed, so "Invoice No. OV-77104 Balance payable 550.00" or "Due 2026-12-02 balance 550.00"
  let a wrong total post. A tax id is the whole phrase, so with several words it counts only
  as the matched vendor's tax id. The vendor name and the remit-to are whole phrases too and
  keep claim 1: leaning on claim 4 alone for them would cost blind-2's 2 checked totals (vendor
  name) and 5 of seed 23's held-for-the-right-reason (remit-to, on invoices whose vendor is
  not in the ERP).
- **Claim 2 compares whole amounts.** A word restates the total only when the whole amount
  it is part of equals it: its money run, or numbers next to each other in one phrase that
  `parse_amount` reads as one amount, cents or not. "500 500.00" and "500 500" both read
  500,500.00 and explain nothing; the same numbers in separate cells stay apart.
- **Currency codes in any case.** An ISO 4217 code standing apart from other letters is a
  currency mark anywhere on the page, in capitals or not ("Currency code: chf"). Sixteen codes
  are also common English words or first names (`WORD_CODES` in `controls.py`: ALL, BOB, COP,
  CUP, GEL, LAK, MAD, MOP, NAD, PEN, RON, RUB, SOS, TND, TOP, TRY). Not in capitals, one of
  those counts only touching or next to money, or right after "currency" or "amounts in".
  Money is a token with cents, a currency sign or a code ("Total all 550.00", "550.00 try"),
  or a money run as the reader builds it (`money_runs`, shared with the controls), so a
  grouped amount ("Total try 1 000,00") or a sign apart from its amount ("Total try $ 1000")
  counts; the controls see each line as one phrase. "in" alone is no cue, so "Available in all
  sizes" posts, as does "All 3 boxes". Checked
  against `/usr/share/dict/words` (web2) and `propernames`: their everyday matches are all on
  the list; web2's rare ones (bam, cad, che, dop, gip, mru, sar, yer, zar) are not, so they
  count anywhere and a doubtful one holds.
  Known cost, all on the holding side: an everyday code next to an amount ("Coffee cup 12.00",
  on no PO line of the vendor) holds; abbreviations that are codes count anywhere ("25 kgs",
  "svc", "scr", "mnt", "php" in a web address); in capitals every code counts anywhere, "ALL
  SALES FINAL" included. On seed 21, "55 Pen, logo imprint" is a count beside PEN, not money,
  and the vendor's PO line passes it over as well.
  Known limit, on the posting side: a word code in a column header ("Unit price (try)"), with
  its amount on another line, or after a cue other than "currency" or "amounts in" ("Prices
  in try") is not seen. Counting word codes everywhere would close it, at the cost of seed
  23's held-for-the-right-reason floor: A-E held right falls from 79/80 to 75/80, and posted
  from 58/60 to 57/60.
- **The vendor record's new columns are optional.** A `vendors.csv` without
  `customer_number` or `phone` loads, with both empty.

Nothing moved: every report is byte-identical after the rerun, and no invoice's total level,
unclaimed words or decision changed on seed 21, seed 23, wild, blind or blind-2.

| File | SHA-256 |
| --- | --- |
| `docket/invoices/reader.py` | `597d6d2d4f5f7b70a639d704afda0a2eed46bd5edcaae35dc617de20ac955868` |
| `docket/invoices/controls.py` | `cd4849d0fe73733f6c8183abfc541f662e375c065d69a1d7102ed5cf2be9c3f9` |
| `docket/invoices/erp_data.py` | `4b73a07393d415e065ee55b321d923d7577eea50f1ca994b741bcc2c45e97f2c` |

## What the reader holds

pdfminer.six handles three things the pypdf route does not (read from its source:
`PDFType3Font`, `CMapDB`, vertical `PDFCIDFont`; none is in the wild set). The reader does not
guess at them. It places a glyph only with what was measured here, and otherwise holds the
page as `unreadable_text`, naming the trigger. Two triggers cover text a viewer draws outside
the page's content, which the reader does not read: annotations (their appearances, form
field values and free-text notes) and tiling-pattern cells. A link, a sticky note, or an
annotation or pattern that draws no text, passes.

| Trigger | What sets it off |
| --- | --- |
| `form_cycle` | a form that draws itself, directly or through other forms |
| `form_limit` | more than 5,000 form draws on the page, or forms nested more than 50 deep |
| `type3_font` | a Type3 font |
| `unsupported_cmap` | a composite font with a CMap other than Identity-H |
| `unsupported_font` | any other font type |
| `rotated_text` | text that is rotated, skewed, mirrored or upside down on the page |
| `unmapped_code` | a code with no ToUnicode entry and no named encoding |
| `missing_width` | a code with no width in `/W`, `/Widths` or the standard-14 metrics |
| `missing_font` | a `Tf` naming a font the page (or the form) does not have |
| `annotation_text` | an annotation whose normal appearance shows text; a form field whose own or inherited value is a non-empty text string, or a list or combo box whose value is an array holding one; a list box whose options hold text; a free-text note with contents or rich text |
| `pattern_text` | a tiling pattern whose cell shows text |
| `clip_complex` | a clip that is not one rectangle along the page's axes: several subpaths, curves, any other polygon, an empty path, a turned rectangle or form `/BBox`, or text shown in render modes 4 to 7 |
| `clip_partial` | a glyph a clip (or the crop box, or a form's `/BBox`) cuts by more than 1 pt or by more than 20% of its width or height |
| `parse_error` | anything else that fails while reading the page, caught once per page |

Each trigger has a test that builds its PDF inside the test (`tests/invoices/test_glyph_holds.py`,
`tests/invoices/test_forms.py` and `tests/invoices/test_graphics_state.py`); none is added to
the corpus. A glyph wholly outside the clip is not read. Text in a form is read, so a
form's Type3 or rotated text holds the page like the page's own. A self-drawing form, and a
pair that draw each other, hold in 0.1 ms; forms ten wide and six deep (a million leaf draws
if read in full) hold in 35 ms, best of five on this Mac.

**Check F (advisor F).** A copy of chrome-1 printed with `opacity: .7` on one block and one
emoji: the block's text was drawn inside a form XObject, and the emoji is a Type3 font
(`type3_font`, Apple Color Emoji). So ordinary Chrome output tripped the form hold, and forms
are now read; the emoji still holds the page. Translucent text colour, box shadows,
gradients, rounded corners, PNG and SVG logos, an `rgba` watermark and Menlo drew no form and
no Type3 font.

## Rerun

```
uv run --with pdfminer.six==20260107 python builds/invoices/measure_libraries.py \
  > builds/invoices/measure-results.json
```

This needs poppler's `pdftotext` on PATH. pdfminer.six comes in only for the run; it is not
added to `pyproject.toml`.

The field eval:

```
uv run docket invoice eval --set seed-23
uv run docket invoice eval --set wild --crops poppler
uv run docket invoice eval --set blind --crops poppler
uv run docket invoice eval --set blind-2 --crops poppler
```

`--crops poppler` asks poppler for the text in each box and records the answers in
`evals/invoices/<set>-crops.json`. CI replays that recording (`--crops replay`, the default),
so it needs no poppler; a box the recording does not hold fails the replay. The wild-set label
test reads poppler's text of each PDF from `corpus/invoices/wild/pdftotext.json`, recorded
with `pdftotext <file> -`; it fails when a PDF no longer matches the digest recorded there.
