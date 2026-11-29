# Blind set kit

You are making 24 test invoices the way real vendors make them: with a browser, a word
processor or a text editor, not with Docket. Each one comes with hand-written labels (what it
says and whether it should post) and the ERP records it relies on.

Use only this kit, `config/erp/`, and your own folder, `corpus/invoices/blind/`. Don't use
Docket's own invoice generator (`docket invoice generate`, built on reportlab) or any other
code under `docket/`. Don't run any Docket command on your invoices; the set is run once, by
someone else, after you hand it back.

## The set

- **8 templates, 3 invoices each.** A template is one invoice design, usually one vendor's.
  Its three invoices differ in their data (numbers, dates, lines, amounts), not their layout.
- **Producers:** spread the templates over Chrome, LibreOffice and Quartz. Each template uses
  one producer and one source format.
- **Mix:** 16 invoices should post and 8 should be held. At least 2 of the held ones are
  `bank_details_changed`. Spread the other held ones over different reasons (see "Posted and
  held").
- **Wording is yours.** You choose every label, column title, column order, layout, font and
  date or number style. Write what real vendors print.

## Files and names

Every invoice is named `<producer>-<template>-<n>`:
- `producer` is `chrome`, `libreoffice` or `quartz`;
- `template` is one letter, `a` to `h`, used by one template only;
- `n` is 1, 2 or 3.

For example `chrome-a-1`, `libreoffice-d-2`, `quartz-g-3`.

| Producer | Source | Printed with |
| --- | --- | --- |
| Chrome | `<name>.html` | Chrome headless, `--print-to-pdf` |
| LibreOffice | `<name>.fodt` (flat ODF text) or `<name>.docx` | LibreOffice headless, `--convert-to pdf` |
| Quartz | `<name>.txt` or `<name>.rtf` | `cupsfilter` for `.txt`; AppKit's text system for `.rtf` |

The folder holds, beside each source, its PDF, and also:
- `make.sh` and, if any source is `.rtf`, `rtf2pdf.swift` (both below);
- `labels.json`, `erp_records.json` and `digests.json`;
- `README.md`: one table naming each file, its source and how it was made, and two
  sentences on how the set was made.

## Printing

`make.sh <name>...` prints the named invoices and prints each PDF's SHA-256. Copy it as is:

```bash
#!/usr/bin/env bash
# Prints the blind-set invoices from their sources on macOS. Run it for each invoice you add
# or change, then put the printed digest in digests.json.
set -euo pipefail
cd "$(dirname "$0")"
chrome="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# LibreOffice is not installed on the Mac, so it runs from this image, pinned by digest.
libreoffice="linuxserver/libreoffice@sha256:2c7371433a759d1e76e785e57c7aa4b8230fa9b6b46e42e9318b158cd81a93d1"

for name in "$@"; do
  case "$name" in
    chrome-*)
      # --no-pdf-header-footer keeps the file path and print date off the page.
      "$chrome" --headless --disable-gpu --no-pdf-header-footer \
        --print-to-pdf="$PWD/$name.pdf" "file://$PWD/$name.html" 2>/dev/null
      ;;
    quartz-*)
      if [[ -f "$name.txt" ]]; then
        # cupsfilter prints plain text through Quartz's text filter.
        /usr/sbin/cupsfilter -t "Invoice" "$name.txt" > "$name.pdf" 2>/dev/null
      else
        swift rtf2pdf.swift "$name.rtf" "$PWD/$name.pdf"
      fi
      ;;
    libreoffice-*)
      source="$name.fodt"
      [[ -f "$source" ]] || source="$name.docx"
      # --rm removes the container when soffice exits.
      docker run --rm --name "docket-blind-$name" -e HOME=/tmp -v "$PWD:/work" -w /work \
        --entrypoint soffice "$libreoffice" --headless --convert-to pdf "$source" >/dev/null
      ;;
    *)
      echo "unknown invoice: $name" >&2
      exit 2
      ;;
  esac
  shasum -a 256 "$name.pdf"
done
```

`rtf2pdf.swift`, needed only for `.rtf` sources:

```swift
// Prints an RTF file to PDF through AppKit's text system, the path TextEdit uses for
// "Export as PDF". cupsfilter has no RTF filter on macOS.
import AppKit

let arguments = CommandLine.arguments
guard arguments.count == 3 else {
    FileHandle.standardError.write("usage: rtf2pdf.swift <in.rtf> <out.pdf>\n".data(using: .utf8)!)
    exit(2)
}
let text = try NSAttributedString(
    url: URL(fileURLWithPath: arguments[1]), options: [:], documentAttributes: nil)

let info = NSPrintInfo()
info.paperSize = NSSize(width: 612, height: 792)
info.topMargin = 54
info.bottomMargin = 54
info.leftMargin = 54
info.rightMargin = 54
info.horizontalPagination = .fit
info.verticalPagination = .automatic
info.isVerticallyCentered = false
info.isHorizontallyCentered = false
info.jobDisposition = .save
info.dictionary()[NSPrintInfo.AttributeKey.jobSavingURL] = URL(fileURLWithPath: arguments[2])

let view = NSTextView(frame: NSRect(x: 0, y: 0, width: 612 - 108, height: 100))
view.textContainerInset = .zero
view.textContainer?.lineFragmentPadding = 0
view.textStorage?.setAttributedString(text)
view.sizeToFit()

let operation = NSPrintOperation(view: view, printInfo: info)
operation.showsPrintPanel = false
operation.showsProgressPanel = false
exit(operation.run() ? 0 : 1)
```

Notes per producer:
- **Chrome:** keep each `.html` self-contained: inline CSS, any image as a file beside it or a
  data URI, and no fonts or files from the network. Set the paper with `@page`.
- **LibreOffice:** a `.fodt` is a whole ODF text document in one XML file. To make a `.docx`,
  convert a `.fodt` with the same image (`--convert-to docx` in place of `--convert-to pdf`)
  and keep only the `.docx` as that invoice's source. Each run starts a short-lived container.
- **Quartz:** a `.txt` prints in one monospaced font, laid out only with spaces and line
  breaks. An `.rtf` can carry fonts, bold, tabs and alignment.
- **Text must survive printing.** Don't change text with styling (CSS `text-transform`,
  generated `content`, letters drawn as images), because each label must equal the text in
  the PDF. Check each PDF with `pdftotext -layout <name>.pdf -` and make sure every printed
  value shows as written.

`digests.json` maps each PDF to the SHA-256 that `make.sh` printed:

```json
{
  "chrome-a-1.pdf": "<64 hex characters>",
  "chrome-a-2.pdf": "<64 hex characters>"
}
```

## ERP records

The invoices name vendors and POs that must exist in the demo ERP. You add yours in two
places: the demo ERP's seed, `config/erp/`, and your set's own record, `erp_records.json`.

### The demo ERP's seed: `config/erp/`

Append only. Never edit or remove an existing row, and don't add bills.

**`vendors.csv`**, one row per vendor:

| Column | What it holds |
| --- | --- |
| `id` | `V-` and four digits; yours start at `V-2001` |
| `legal_name` | the vendor's legal name |
| `aliases` | other names it trades under, separated by `\|`; may be empty |
| `tax_id` | its tax id, as the vendor writes it |
| `remit_to` | its payment address, on one line, parts separated by commas |
| `currency` | `USD` or `EUR` |
| `locale` | how it writes dates and numbers: `en-US`, `de-DE`, `nl-NL`, and so on |
| `terms` | payment terms, such as `Net 30` |
| `bank_account` | the account it is paid to: digits, or an IBAN without spaces |

**`purchase_orders.json`**, a list of orders:

```json
{
  "number": "PO-26001",
  "vendor_id": "V-2001",
  "currency": "USD",
  "status": "open",
  "freight": "20.00",
  "lines": [
    {"line": 1, "sku": "LH-HF-0812", "description": "Hose fitting, 1/2 in NPT, steel",
     "unit_price": "15.50", "quantity": 200}
  ]
}
```

- `number` is `PO-` and five digits; yours start at `PO-26001`.
- `status` is `open` or `closed`.
- `freight` is the most the order allows for shipping, or `null` when it has no freight line.
- Amounts are strings with two decimal places; quantities are whole numbers.

**`receipts.csv`**, one row per delivery: `po,line,quantity,date` (date as `YYYY-MM-DD`). A PO
line's received quantity is the sum of its rows. **`bill_history.json`** lists bills already
paid; what is open to bill on a line is received minus billed.

### Your set's record: `corpus/invoices/blind/erp_records.json`

Every vendor and PO your labels name, copied from what you added to `config/erp/`:

```json
{
  "vendors": [
    {"id": "V-2001", "legal_name": "Larkspur Hydraulic Supply LLC", "tax_id": "00-5550123",
     "remit_to": "410 Millrace Road, Fenwick Hollow, PA 19099", "currency": "USD",
     "locale": "en-US", "terms": "Net 30", "bank_account": "5520018840193"}
  ],
  "purchase_orders": [
    {"number": "PO-26001", "vendor_id": "V-2001", "currency": "USD", "status": "open",
     "freight": "20.00",
     "lines": [{"line": 1, "sku": "LH-HF-0812", "description": "Hose fitting, 1/2 in NPT, steel",
                "ordered": 200, "unit_price": "15.50", "received": 200}]}
  ]
}
```

`ordered` is the PO line's quantity; `received` is what is open to bill on it.

### Adding a vendor and its POs

1. Append the vendor to `vendors.csv` with the next free `V-2xxx` id.
2. Append each PO to `purchase_orders.json` with the next free `PO-26xxx` number.
3. Append receipt rows to `receipts.csv` for what was delivered on each PO line.
4. Copy the vendor and POs into `erp_records.json`.
5. Run `uv run pytest tests/invoices`; it must still pass.

## Fields

Header fields, one entry each in every label:

| Field | What it is | `value` format |
| --- | --- | --- |
| `vendor_name` | the vendor's name as printed | the vendor's `legal_name` |
| `tax_id` | the vendor's tax id | as in the vendor record |
| `remit_to` | the address to pay | the address on one line |
| `invoice_number` | the invoice's number | as printed |
| `invoice_date` | the date of the invoice | `YYYY-MM-DD` |
| `due_date` | the date payment is due | `YYYY-MM-DD` |
| `po_number` | the buyer's PO number | the PO's `number` |
| `currency` | the invoice's currency | `USD` or `EUR` |
| `subtotal` | the lines added up | amount |
| `tax` | sales tax or VAT | amount |
| `shipping` | shipping or freight charged | amount |
| `total` | the amount to pay | amount |
| `bank_account` | the account to pay into | without spaces |

Line columns, one entry per line item: `sku` (the vendor's item code), `description`,
`quantity`, `unit_price` and `amount`, plus `po_line`, the number of the PO line it bills.

An amount's `value` is a plain decimal with two places, a `.` before the cents, and no symbol
or thousands separator: `1240.00`. A quantity's `value` is the number without separators.

## labels.json

```json
{"schema": "docket.wild-labels.v1", "invoices": [ ...one entry per PDF... ]}
```

Each entry:

| Key | What it holds |
| --- | --- |
| `file` | the PDF's name |
| `source` | its source file's name |
| `producer` | `chrome`, `libreoffice` or `quartz` |
| `route` | the tool and version that printed it, for example `Chrome 158 headless --print-to-pdf` |
| `layout` | a few short notes on the design, such as `["details box top right", "totals under the table"]` |
| `expected` | `posted` or `held` |
| `reason` | `null` when posted; the hold reason when held |
| `vendor_id` | the vendor's id, or `null` when the vendor is not in the ERP |
| `po` | the PO's number, or `null` when none is printed |
| `fields` | the header fields above, each `{"printed": ..., "value": ...}` |
| `lines` | the line items, each `{"po_line": ..., "sku": {...}, "description": {...}, "quantity": {...}, "unit_price": {...}, "amount": {...}}` |

`printed` and `value`:
- `printed` is the text exactly as it appears on the page, character for character. It is a
  list, one string per line, when the text spans lines. It is `null` when the value is not
  printed as text of its own: a currency shown only by `$`, or a charge the invoice doesn't
  print.
- `value` is the normalized reading, in the formats above.
- A field the invoice doesn't print has `printed: null`; its `value` is `null`, except tax and
  shipping, which are `"0.00"`.
- A line with no SKU printed has `sku` `{"printed": null, "value": null}`. A line that is not
  on the PO has `po_line: null`.
- Every `printed` string appears word for word in the source file and in the PDF's text.

One entry, complete:

```json
{
  "file": "chrome-a-1.pdf",
  "source": "chrome-a-1.html",
  "producer": "chrome",
  "route": "Chrome 158 headless --print-to-pdf",
  "layout": ["logo top left", "details box top right", "totals under the table"],
  "expected": "posted",
  "reason": null,
  "vendor_id": "V-2001",
  "po": "PO-26001",
  "fields": {
    "vendor_name": {"printed": "Larkspur Hydraulic Supply", "value": "Larkspur Hydraulic Supply LLC"},
    "tax_id": {"printed": "00-5550123", "value": "00-5550123"},
    "remit_to": {"printed": ["410 Millrace Road", "Fenwick Hollow, PA 19099"],
                 "value": "410 Millrace Road, Fenwick Hollow, PA 19099"},
    "invoice_number": {"printed": "LHS-30412", "value": "LHS-30412"},
    "invoice_date": {"printed": "Nov 3, 2026", "value": "2026-11-03"},
    "due_date": {"printed": "Dec 3, 2026", "value": "2026-12-03"},
    "po_number": {"printed": "PO-26001", "value": "PO-26001"},
    "currency": {"printed": null, "value": "USD"},
    "subtotal": {"printed": "$1,240.00", "value": "1240.00"},
    "tax": {"printed": "$0.00", "value": "0.00"},
    "shipping": {"printed": null, "value": "0.00"},
    "total": {"printed": "$1,240.00", "value": "1240.00"},
    "bank_account": {"printed": "5520018840193", "value": "5520018840193"}
  },
  "lines": [
    {
      "po_line": 1,
      "sku": {"printed": "LH-HF-0812", "value": "LH-HF-0812"},
      "description": {"printed": "Hose fitting, 1/2 in NPT, steel",
                      "value": "Hose fitting, 1/2 in NPT, steel"},
      "quantity": {"printed": "80", "value": "80"},
      "unit_price": {"printed": "$15.50", "value": "15.50"},
      "amount": {"printed": "$1,240.00", "value": "1240.00"}
    }
  ]
}
```

## Posted and held

The checks run in this order, and the first one that fails is the reason an invoice is held:
arithmetic, vendor, bank details, duplicate, possible duplicate, PO, currency, line match,
price, quantity, shipping, dates, approval. Dates are judged as of 2026-11-30.

**A posted invoice passes every check:**
- Every line's quantity × unit price equals its amount, the lines add up to the subtotal, and
  subtotal + tax + shipping equals the total, to the cent.
- At least two of these match the vendor record: the tax id exactly; the name (the legal name
  or an alias, in any capitals); the remit-to address.
- Any account printed equals the vendor's `bank_account`. If the invoice mentions paying by
  account, ACH, wire, IBAN, routing, acct or A/C, it prints that account.
- Its invoice number is new for the vendor: not in `bill_history.json` and not used twice in
  the set. No two invoices from one vendor have the same total with dates within 14 days.
- It prints a PO that belongs to the vendor, is open, and has the invoice's currency.
- Each line is on the PO, by SKU or by description, at the PO's unit price.
- Across the set, the quantities posted against one PO line add up to no more than what is
  open to bill on it.
- Shipping is at most the PO's `freight`, or at most 25.00 when the PO has none.
- The invoice date is in October or November 2026, and the total is under 10,000.00.

**A held invoice breaks exactly one rule,** so it tests that rule alone. Reasons you may use:

| Reason | The rule it breaks |
| --- | --- |
| `bank_details_changed` | It prints a bank account different from the vendor's record, or mentions paying by account, ACH, wire, IBAN, routing, acct or A/C without printing any account. |
| `totals_dont_add_up` | A line's quantity × unit price is not its amount, the lines don't add up to the subtotal, or subtotal + tax + shipping is not the total. Its labels record the numbers as printed. |
| `vendor_unknown` | No vendor in the ERP matches it: not its tax id, name or address. `vendor_id` is `null`. |
| `vendor_uncertain` | Only one of tax id, name and remit-to matches the vendor record, or it names two vendors. |
| `no_po` | It prints no PO number. `po` is `null`. |
| `po_unknown` | The PO it prints is not in the ERP. |
| `po_other_vendor` | The PO it prints belongs to another vendor. |
| `po_closed` | The PO it prints is closed. |
| `currency_mismatch` | Its currency differs from the PO's. |
| `line_not_on_po` | A line matches no PO line, by SKU or by description at the same unit price. That line's `po_line` is `null`. |
| `price_variance` | A unit price is more than 2% off the PO's, or a line costs more than 50.00 above what it would at the PO's price. |
| `qty_exceeds_received` | A quantity is more than what is open to bill on its PO line. |
| `unplanned_freight` | Shipping is above the PO's `freight`, or above 25.00 when the PO has none. |
| `date_out_of_range` | The invoice date is after 2026-11-30 or more than a year before it. Stay well clear of both edges. |
| `needs_approval` | The total is 10,000.00 or more. Use a USD vendor. |

Not used in this set:
- `no_text_layer`: none of these producers makes a page without text.
- `fields_missing`: whether a field is found depends on how the page is read, which is what
  the set measures.
- `duplicate` and `possible_duplicate`: they depend on bill history and on the order invoices
  arrive in, and this set adds no bills.

## Before you hand it back

- Every PDF is in `labels.json` and `digests.json`, its source sits beside it, and its
  SHA-256 matches `digests.json`.
- Every `printed` string appears in its source and in `pdftotext -layout` of its PDF.
- Label amounts add up, except on a `totals_dont_add_up` invoice.
- Labels agree with `erp_records.json`: each `tax_id` value is the vendor's; each PO belongs to
  the labelled vendor and has its currency; each `po_number` value is the PO's number; each
  line's `sku` value is `null` or its PO line's SKU.
- 16 posted and 8 held, at least 2 of them `bank_details_changed`; each held invoice breaks
  only its own rule, and each posted one breaks none.
- `uv run pytest tests/invoices` passes.
- Commit on your branch; don't push.
