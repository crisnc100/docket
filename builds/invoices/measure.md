# Invoices PR 1: pypdf against pdfminer.six on the wild set

Measured 2026-11-28 on this Mac: macOS 27.0.1, Python 3.12, pypdf 7.0.0, pdfminer.six
20260107, poppler 26.04.0. Cristian chose pypdf on 2026-11-28, after the first six invoices;
the six LibreOffice invoices were measured after that and did not change the result.

## Result

**pypdf, with the plan's handling** (`docket/invoices/glyphs.py`). The two libraries read
the twelve wild invoices identically:

- **Every glyph matches.** Each library places all 11,212 visible glyphs within 0.1 pt of the
  other, with the same text. The reportlab corpus sample matches too, 178 of 178.
- **Value boxes:** 690 of 691 pass for each library.
- **Word boxes:** 2,237 of 2,238 pass for each library.
- **The one miss is the same for both,** and the judge causes it (below).

Since accuracy is a tie, the choice rests on three things:

- **No second parser for untrusted files.** pypdf is already a dependency and Docket's only
  PDF parser (`docket/core/extraction.py:5`). Uploads (sandbox PR 2, then invoices PR 8) will
  parse visitors' files. pdfminer.six would put a second parser on that path, plus
  `cryptography`, which is not in `uv.lock`.
- **Speed.** pypdf was faster on every file: 3.6 to 23 ms per invoice, against 5.9 to 41 ms.
  Both are fast enough.
- **The cost of the pypdf route:**
  - Docket owns a small content-stream interpreter.
  - It imports `pypdf.generic._font.Font`, a private module that a pypdf upgrade can move.
    `tests/invoices/test_glyphs.py` covers each width path (`/W`, `/Widths`, standard 14), so
    an upgrade that breaks one fails a test.
  - It also lacks four things pdfminer.six handles. None appears in the wild set. A page that
    needs one is held instead of read (see "What the reader holds").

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

**Labels.** The 107 line items and every header field were written by hand from the sources.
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
| quartz-1 | 62 | 80 (a whole line) | 1 only | 62 (every line) | simple, `/Widths`, MacRoman, no ToUnicode |
| quartz-2 | 51 | 85 | 1 only | 84 | simple, `/Widths`, MacRoman, no ToUnicode |
| libreoffice-1 | 61 | 62 | 8 to 20 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-2 | 59 | 92 | 8 to 17 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-3 | 49 | 80 | 8.5 to 14 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-4 | 187 | 81 | 8 to 15 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-5 | 42 | 127 | 8.5 to 22 | 0 | simple subsets, `/Widths`, ToUnicode |
| libreoffice-6 | 46 | 76 | 8 to 17 | 0 | simple subsets, `/Widths`, ToUnicode |
| corpus sample (reportlab) | 7 | 62 | 10, 12 | 0 | standard 14, no widths |

No file draws a form XObject, uses a Type3 font or sets a text render mode (`Tr`).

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
| chrome-1 | 28/28 | 28/28 | 0/28 | 136/136 | 136/136 | 0/121 | 725/725 | 8.0 | 14.2 |
| chrome-2 | 196/196 | 196/196 | 1/196 | 549/549 | 549/549 | 2/549 | 2,325/2,325 | 23.4 | 41.1 |
| chrome-3 | 33/33 | 33/33 | 0/33 | 130/130 | 130/130 | 0/130 | 656/656 | 6.9 | 12.5 |
| chrome-4 | 54/54 | 54/54 | 0/54 | 185/185 | 185/185 | 0/185 | 929/929 | 13.0 | 24.9 |
| quartz-1 | 33/33 | 33/33 | 0/33 | 134/134 | 134/134 | 0/134 | 949/949 | 8.2 | 11.5 |
| quartz-2 | 28/29 | 28/29 | 0/29 | 116/117 | 116/117 | 1/98 | 638/638 | 4.4 | 6.4 |
| libreoffice-1 | 38/38 | 38/38 | 32/38 | 132/132 | 132/132 | 78/132 | 674/674 | 4.6 | 7.1 |
| libreoffice-2 | 34/34 | 34/34 | 27/34 | 135/135 | 135/135 | 62/137 | 723/723 | 4.0 | 6.4 |
| libreoffice-3 | 27/27 | 27/27 | 16/27 | 109/109 | 109/109 | 53/110 | 594/594 | 3.7 | 5.9 |
| libreoffice-4 | 163/163 | 163/163 | 97/163 | 399/399 | 399/399 | 188/407 | 1,882/1,882 | 12.2 | 18.0 |
| libreoffice-5 | 28/28 | 28/28 | 21/28 | 98/98 | 98/98 | 44/98 | 552/552 | 3.6 | 6.3 |
| libreoffice-6 | 28/28 | 28/28 | 21/28 | 114/114 | 114/114 | 48/114 | 565/565 | 3.9 | 7.3 |
| **Wild set** | **690/691** | **690/691** | **215/691** | **2,237/2,238** | **2,237/2,238** | **476/2,215** | **11,212/11,212** | | |
| corpus sample | | | | 29/29 | 29/29 | 8/29 | 178/178 | 0.6 | 1.0 |

The raw output is in `builds/invoices/measure-results.json`.

**By producer:**

| Producer | pypdf | pdfminer.six |
| --- | --- | --- |
| Chrome | 311/311 value boxes, 1,000/1,000 words | 311/311, 1,000/1,000 |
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

### The field reader (phase 2)

The field reader (`reader.py`) was frozen at commit 9a9e8a4 before it first read the wild set,
and layout F was written only after that. Reports: `evals/invoices/seed-23.md` and
`evals/invoices/wild.md`.

| Change | Why | Wild set before | Wild set after |
| --- | --- | --- | --- |
| First run of the frozen reader | baseline | (none) | header fields 132/156, line items 70/107, boxes 459/461 |
| Eval scoring, not the reader: a value the page does not print (no shipping line) is right when the reader reads nothing; the vendor name and remit-to are compared with the printed text | The wild labels write an unprinted shipping charge as 0.00 and the vendor name in its record's case; matching the printed name to the record is control 3's job (PR 2). Made after seeing the first run. | header fields 132/156, boxes 459/461 | header fields 136/156, boxes 461/463; seed 21 unchanged |

No change to the reader followed a wild-set or layout F result. What the two show, left for a
decision because each fix is new decision logic:

1. **A column the table model has no place for.** Layout F's `UOM` column puts "EA" in the
   quantity cell, so no row parses: F reads 0 of 165 line items.
2. **A rule made of characters.** quartz-1 prints a line of hyphens between the header and the
   first row, and the first line that is not a row ends the table: 0 of 4 lines.
3. **Column titles outside the list.** libreoffice-3 titles its columns "Price Each" and
   "Extension"; libreoffice-4 titles its unit price "Unit". Neither table is found: 0 of 3
   and 0 of 30 lines.
4. **An unread table leaks into the header fields.** Its descriptions ("Shipping label",
   "Hazmat delivery fee") match labels, so shipping or total is read wrong, at level `read`.
   None reaches `checked`, because the arithmetic does not add up; control 2 would hold
   these invoices. F: 6 shipping values; libreoffice-4: shipping and total.
5. **Remit-to by its label** takes the whole sentence or the wrong line. Under
   the vendor name it reads right on every generated invoice. Wild: right on 1 of 12.
6. **A bank account in a sentence** ("routing 000000107, account 1407733008816") or under an
   unlisted label is not found. Wild: not found on 4 of 12.

One test expectation changed in phase 1: the quartz-1 column positions include the page's
`0.0001 Tc`, which adds 0.0012 pt per glyph at 12 pt.

## What the reader holds

pdfminer.six handles four things the pypdf route does not (read from its source: `do_Do`,
`PDFType3Font`, `CMapDB`, vertical `PDFCIDFont`; none is in the wild set). The reader does
not guess at them. It places a glyph only with what was measured here, and otherwise holds
the page as `unreadable_text`, naming the trigger:

| Trigger | What sets it off |
| --- | --- |
| `form_xobject` | text drawn inside a form XObject (`Do` on a form). Images are passed over. |
| `type3_font` | a Type3 font |
| `unsupported_cmap` | a composite font with a CMap other than Identity-H |
| `unsupported_font` | any other font type |
| `rotated_text` | text that is rotated, skewed, mirrored or upside down on the page |
| `unmapped_code` | a code with no ToUnicode entry and no named encoding |
| `missing_width` | a code with no width in `/W`, `/Widths` or the standard-14 metrics |
| `missing_font` | a `Tf` naming a font the page does not have |
| `parse_error` | anything else that fails while reading the page, caught once per page |

Each trigger has a test that builds its PDF inside the test
(`tests/invoices/test_glyph_holds.py`); none is added to the corpus. Forms are read in PR 8,
per the advisor's notes, unless Cristian pulls them forward.

**Check F (advisor F).** A copy of chrome-1 printed with `opacity: .7` on one block and one
emoji: the block's text is drawn inside a form XObject (`form_xobject`), and the emoji is a
Type3 font (`type3_font`, Apple Color Emoji). So ordinary Chrome output can trip the hold.
Reported to the lead; forms stay held until Cristian decides. Translucent text colour, box
shadows, gradients, rounded corners, PNG and SVG logos, an `rgba` watermark and Menlo drew no
form and no Type3 font.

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
```

`--crops poppler` asks poppler for the text in each box and records the answers in
`evals/invoices/wild-crops.json`. CI replays that recording (`--crops replay`, the default),
so it needs no poppler; a box the recording does not hold fails the replay.
