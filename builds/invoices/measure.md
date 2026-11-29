# Invoices PR 1, phase 1: pypdf against pdfminer.six on the wild set

Measured 2026-11-28 on this Mac: macOS 27.0.1, Python 3.12, pypdf 7.0.0, pdfminer.six
20260107, poppler 26.04.0.

## Result

**Recommendation: pypdf, with the plan's handling** (`docket/invoices/glyphs.py`). The two
libraries read the six wild invoices identically:

- **Every glyph matches.** Each library places all 6,222 visible glyphs within 0.1 pt of the
  other, with the same text. The reportlab corpus sample matches too, 178 of 178.
- **Value boxes:** 372 of 373 pass for each library.
- **Word boxes:** 1,250 of 1,251 pass for each library.
- **The one miss is the same for both,** and the judge causes it (below).

Since accuracy is a tie, the choice rests on three things:

- **No second parser for untrusted files.** pypdf is already a dependency and Docket's only
  PDF parser (`docket/core/extraction.py:5`). Uploads (sandbox PR 2, then invoices PR 8) will
  parse visitors' files. pdfminer.six would put a second parser on that path, plus
  `cryptography`, which is not in `uv.lock`.
- **Speed.** pypdf was faster on every file: 4.6 to 25 ms per invoice, against 6.6 to 42 ms.
  Both are fast enough.
- **The cost of the pypdf route:**
  - Docket owns a small content-stream interpreter.
  - It imports `pypdf.generic._font.Font`, a private module that a pypdf upgrade can move.
    `tests/invoices/test_glyphs.py` covers each width path (`/W`, `/Widths`, standard 14), so
    an upgrade that breaks one fails a test.
  - It also lacks four things pdfminer.six handles. None appears in the wild set. See "Gaps
    and proposals".

The choice is provisional until the LibreOffice and Word invoices are in. When they land,
rerun the script below. If pypdf falls behind pdfminer.six on any of them, revisit.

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

**Quartz routes.** cupsfilter on this Mac has no RTF filter; it converts only plain text. So
quartz-2 goes through `rtf2pdf.swift`, which prints the RTF with AppKit's text system, as
TextEdit does.

**Labels.** The 58 line items and every header field were written by hand from the sources.
`tests/invoices/test_wild_set.py` checks four things:
- every printed value is in its source;
- the amounts add up;
- each invoice agrees with the demo-ERP records it names (`erp_records.json`);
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
| corpus sample (reportlab) | 7 | 62 | 10, 12 | 0 | standard 14, no widths |

Each item the advisor's spike found shows up here:
- quartz-1 draws each line as one run, table columns included, and moves it with `cm`.
- Both Quartz files set `Tf` to 1 and put the real size in the matrix.
- Chrome writes subset composite fonts whose widths are only in `/DescendantFonts` `/W`.

Chrome also flips the page with `.24 0 0 -.24 0 792 cm` and writes each glyph's text matrix
upside down, so a position read from `Tm` alone is wrong.

## Results

Boxes are value boxes that pass. Words are word boxes that pass. Agreement counts glyphs
placed within 0.1 pt by both libraries.

| File | pypdf boxes | pdfminer.six boxes | control boxes | pypdf words | pdfminer.six words | control words | Agreement | pypdf ms | pdfminer.six ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| chrome-1 | 28/28 | 28/28 | 0/28 | 136/136 | 136/136 | 0/121 | 725/725 | 8.6 | 15.0 |
| chrome-2 | 196/196 | 196/196 | 1/196 | 549/549 | 549/549 | 2/549 | 2,325/2,325 | 25.0 | 42.4 |
| chrome-3 | 33/33 | 33/33 | 0/33 | 130/130 | 130/130 | 0/130 | 656/656 | 7.5 | 12.6 |
| chrome-4 | 54/54 | 54/54 | 0/54 | 185/185 | 185/185 | 0/185 | 929/929 | 13.5 | 25.9 |
| quartz-1 | 33/33 | 33/33 | 0/33 | 134/134 | 134/134 | 0/134 | 949/949 | 9.8 | 11.4 |
| quartz-2 | 28/29 | 28/29 | 0/29 | 116/117 | 116/117 | 1/98 | 638/638 | 4.6 | 6.6 |
| **Wild set** | **372/373** | **372/373** | **1/373** | **1,250/1,251** | **1,250/1,251** | **3/1,217** | **6,222/6,222** | | |
| corpus sample | | | | 29/29 | 29/29 | 8/29 | 178/178 | 0.6 | 0.9 |

The raw output is in `builds/invoices/measure-results.json`.

**By producer:**

| Producer | pypdf | pdfminer.six |
| --- | --- | --- |
| Chrome | 311/311 value boxes, 1,000/1,000 words | 311/311, 1,000/1,000 |
| Quartz | 61/62 value boxes, 250/251 words | 61/62, 250/251 |

**The one failure, the same for both.** quartz-2's header prints "Quillon Office Interiors"
with an "fi" ligature glyph. Both libraries read it as U+FB01 at the same place, and Docket
normalizes that to "fi". Poppler drops the glyph: its plain `pdftotext` of the page also
prints "Quillon Of ce Interiors". So the judge reads the box as "Quillon Of ce Interiors". The
same name in the remit line, with no ligature, passes. It stays counted as a failure for both
libraries.

## Before and after

Every change to the reader made after the wild set was first read:

| Change | Why | Wild set before | Wild set after |
| --- | --- | --- | --- |
| Read string operands with pypdf's `original_bytes` instead of `get_original_bytes()` | pypdf decodes `<0032>` as UTF-16 while parsing, and `get_original_bytes()` adds a byte order mark when it gives the codes back. So every Chrome glyph came with a phantom U+FEFF glyph that pushed it right. Any two-byte hex string that starts with a zero byte hits this. | pypdf: Chrome 0/311 value boxes, 4 of 994 word boxes; Quartz unchanged | Chrome 311/311, 1,000/1,000 |

No other change to `glyphs.py` followed a wild-set result. One test expectation changed: the
quartz-1 column positions include the page's `0.0001 Tc`, which adds 0.0012 pt per glyph at
12 pt.

## Gaps and proposals

The pypdf route does not handle four things pdfminer.six does. That pdfminer.six handles them
was read from its source (`do_Do`, `PDFType3Font`, `CMapDB`, vertical `PDFCIDFont`), not
measured on a file. None appears in the six wild invoices:

1. **Form XObjects (`Do`).** Text drawn inside a form is not read. Proposal: before uploads
   (PR 8), read forms the way the page is read, with the form's `/Matrix` and its own
   resources, and a depth limit. This handling is not on the plan's list, so it needs a yes.
2. **Type3 fonts.** Their widths are in glyph space, set by `/FontMatrix`, not thousandths.
3. **Composite fonts with a CMap other than Identity-H.** Their codes are not all two bytes.
4. **Vertical text.**

**Proposal for 2 to 4:** rather than read these fonts possibly wrong, the reader treats a page
that uses one as having no readable text, so the invoice is held. This is new decision logic,
so it goes to the advisor before anyone builds it.

**One point for phase 2's wild-set box check.** If the check crops boxes with the reader's own
glyphs, it agrees with itself by construction. For an independent check, it can use poppler
as here, which is a tool on this Mac and not a dependency, or the other library.

## Slots waiting on Cristian

The plan has 12 wild invoices. Six are here (4 Chrome, 2 Quartz). The other six need a
producer that is not on this Mac:
- **4 from LibreOffice:** `soffice` is not installed.
- **2 from Word:** Word is not installed. Without Word, these become LibreOffice `.docx`
  exports, as the plan says.

Their planned mix keeps the plan's 8 posted and 4 held: 4 posted, plus one held for `no_po`
and one held for `bank_details_changed`.

**Producers on this Mac that were not used:**
- **Pages and Numbers** are installed. Their PDFs come out of the same Quartz PDFContext, so
  they are not a new engine.
- **poppler's `pdftocairo`** (Homebrew) writes PDFs with cairo, a separate writer. But it only
  re-renders an existing PDF, so the layout would come from another producer. Not proposed.
- **Docker** is installed. A LibreOffice container would fill the four LibreOffice slots
  without installing anything on the Mac. That means pulling an image, so it is Cristian's
  call.

## Rerun

```
uv run --with pdfminer.six==20260107 python builds/invoices/measure_libraries.py \
  > builds/invoices/measure-results.json
```

This needs poppler's `pdftotext` on PATH. pdfminer.six comes in only for the run; it is not
added to `pyproject.toml`.
