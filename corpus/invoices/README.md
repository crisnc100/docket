# Invoice corpus

Vendor invoices for the accounts-payable flow, kept apart from the property corpus in
`corpus/seed-*`.

| Folder | What | Made by |
| --- | --- | --- |
| `seed-21/` | 160 invoices the reader is built against | `docket invoice generate --seed 21` |
| `seed-23/` | 160 held-out invoices; 20 of its postable ones are in layout F | `docket invoice generate --seed 23` |
| `wild/` | 13 invoices made with Chrome, Quartz and LibreOffice | by hand; see `wild/README.md` |
| `blind/` | 24 invoices in 8 templates, written from `builds/invoices/blind-kit.md` alone by a builder from another vendor, and run once against the frozen reader | by hand; see `blind/README.md` |
| `blind-2/` | 16 invoices in 8 templates, from the same writer and kit, run once against the reader frozen at `16ff225`; 8 more templates stay sealed (`blind-2/sealed.json`) | by hand; see `blind-2/README.md` |

The generated seeds are built against the demo ERP's records in `config/erp/`. Every vendor,
PO, receipt and earlier bill an invoice relies on is there, and nothing here is a real
company. Regenerating a seed must reproduce its `digests.json` byte for byte;
`tests/invoices/test_invoice_corpus.py` checks that.

## The mix

Each seed has 80 invoices that should post and 80 that should be held, one case per row of
the plan's table (`builds/invoices/plan.md`, "The generated corpus"). The mix is harder than
a real accounts-payable inbox on purpose, so the share posted is not a forecast for real mail.

Each invoice is built so that its expected reason is the first control, in the plan's order,
that fails. `tests/invoices/test_invoice_corpus.py` checks that promise on the gold values
against the ERP records. The outcome eval (`docket invoice outcomes`) checks what the controls
decide on what the reader reads, and writes `evals/invoices/outcomes-<set>.md`.

## Labels

`labels.json` holds, for every invoice:
- `case`, `layout`, `expected` (`posted` or `held`), `reason`, `vendor_id` and `po`;
- `fields`: each header field's `printed` text, its normalized `value`, its gold `boxes`
  (`[page, x0, y0, x1, y1]` in PDF points), and `labelled: false` when the page uses a label
  no reader list contains (the `unknown_labels` case);
- `lines`: each line item's cells in the same form, with the PO line it bills.

`as_of` is the date the controls judge invoice dates against.

## Layouts

Layouts A to E (`docket/invoices/layouts.py`) vary the label wording and where labels sit
(left of or above their values), the header block (top or side), the table's column order,
the font, the date style, and whether totals sit on a page of their own. Layout F was written
after the reader was first frozen and is used only in seed 23. Reader fixes were later made
after reading its results, so it is a dev set: its results are reported with each change's
before and after (`builds/invoices/measure.md`), not as a layout the reader has never seen.

Scans are drawn as grey bars with no text. Half of them carry an invisible OCR layer
(render mode 3), which the reader must not trust.

## Results

`evals/invoices/<set>.md` reports each set; `docket invoice eval --set <name>` rewrites it, and
`verify.sh` replays all four current reports (seed-23, wild, blind, blind-2). A first run on a
blind set is kept beside its current report as `<set>-first-run.md`. The wild and blind sets
are judged by the text poppler finds inside each box (recorded in `evals/invoices/*-crops.json`,
so CI needs no poppler); the generated seeds are judged against their gold boxes.

`evals/invoices/outcomes-<set>.md` reports what the controls decide for the same four sets:
posted correctly, held for the right first reason, and wrong postings.
`docket invoice outcomes --set <name>` rewrites it, and `verify.sh` replays it with the rest.
