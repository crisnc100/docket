# Docket blind invoice set 2

| File | Template | Vendor | PO | Locale | Expected outcome |
| --- | --- | --- | --- | --- | --- |
| chrome-e-1.html | e | Kwelstroom Ventilatie BV (V-3005) | PO-27009 | nl-NL | posted |
| chrome-e-2.html | e | Kwelstroom Ventilatie BV (V-3005) | PO-27010 | nl-NL | held (po_closed) |
| chrome-f-1.html | f | West Mesa Safety Outfitters LLC (V-3006) | PO-27011 | en-US | posted |
| chrome-f-2.html | f | West Mesa Safety Outfitters LLC (V-3006) | PO-27012 | en-US | posted |
| libreoffice-g-1.fodt | g | Harbor Kettle Workshop Ltd (V-3007) | PO-27013 | en-IE | posted |
| libreoffice-g-2.fodt | g | Harbor Kettle Workshop Ltd (V-3007) | PO-27014 | en-IE | held (price_variance) |
| libreoffice-h-1.fodt | h | Red Bluff Conveyor Spares Inc. (V-3008) | PO-27015 | en-US | posted |
| libreoffice-h-2.fodt | h | Red Bluff Conveyor Spares Inc. (V-3008) | PO-27016 | en-US | posted |
| libreoffice-k-1.fodt | k | Lindenkade Werkplaatsinrichting BV (V-3011) | PO-27021 | nl-NL | posted |
| libreoffice-k-2.fodt | k | Lindenkade Werkplaatsinrichting BV (V-3011) | PO-27022 | nl-NL | held (line_not_on_po) |
| quartz-l-1.txt | l | Briar Pass Label & Ribbon LLC (V-3012) | PO-27023 | en-US | posted |
| quartz-l-2.txt | l | Briar Pass Label & Ribbon LLC (V-3012) | PO-27024 | en-US | held (unplanned_freight) |
| quartz-m-1.txt | m | Lowfield Gauge Service Inc. (V-3013) | PO-27025 | en-US | posted |
| quartz-m-2.txt | m | Lowfield Gauge Service Inc. (V-3013) | PO-27026 | en-US | posted |
| quartz-p-1.txt | p | Stone Quay Marine Equipment Ltd (V-3016) | PO-27031 | en-IE | held (bank_details_changed) |
| quartz-p-2.txt | p | Stone Quay Marine Equipment Ltd (V-3016) | PO-27032 | en-IE | posted |

## Kit interpretation

- The brief specifies a source-only handoff. The labels reserve the future PDF filenames and list the intended print commands without tool versions. PDF rendering, text extraction, and digests remain pending.
- Amounts that carry a currency symbol use a null printed currency and the normalized ISO currency code. Sources with a separate currency code print it alongside the total.
- For the line-match hold, the unmatched invoice line has a null PO line and retains the SKU printed by the vendor.
- The vendor and PO records were checked against the invoice labels in this folder. The kit's demo ERP load command requires the Docket repository and remains pending.
