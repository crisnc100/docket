# Wild invoices

Invoices made with tools other than Docket's own generator. They show whether the reader works
on PDFs its generator did not make. Each one is ours: the vendors, POs and bank details are
made up, and each invoice names a vendor and PO from `erp_records.json`.

| File | Source | Made with |
| --- | --- | --- |
| chrome-1.pdf to chrome-4.pdf | `.html` | Chrome headless `--print-to-pdf` |
| quartz-1.pdf | `.txt` | `cupsfilter`, which prints plain text through Quartz |
| quartz-2.pdf | `.rtf` | `rtf2pdf.swift`, AppKit's text system, as TextEdit prints |

`make.sh <name>...` prints the named invoices again. CI never runs it: a new Chrome or macOS
changes the bytes, so the PDFs are committed and pinned in `digests.json`.

## Labels

`labels.json` is written by hand from each source. For every field and line-item cell:
- `printed` is the text as it appears on the page. It is a list when the text spans lines,
  and `null` when the value is not printed as text of its own; the currency behind a `$` is an
  example.
- `value` is the normalized reading: ISO dates, and amounts without symbols or separators.

Each invoice also says whether it should post, and if not, the reason code it should be held
for.

`erp_records.json` holds the vendors and purchase orders the labels assume. The demo ERP's
seed data must include them.

A value's box passes when the text inside it equals `printed`.
