# Invoice expectations

| File | Template | Vendor | PO | Expected outcome |
| --- | --- | --- | --- | --- |
| chrome-a-1.pdf | a | Alder Reach Industrial Supply LLC | PO-26001 | posted |
| chrome-a-2.pdf | a | Alder Reach Industrial Supply LLC | PO-26002 | posted |
| chrome-a-3.pdf | a | Alder Reach Industrial Supply LLC | PO-26003 | held (bank_details_changed) |
| chrome-b-1.pdf | b | Juniper Bench Packaging Inc. | PO-26004 | posted |
| chrome-b-2.pdf | b | Juniper Bench Packaging Inc. | PO-26005 | posted |
| chrome-b-3.pdf | b | Juniper Bench Packaging Inc. | PO-26006 | held (price_variance) |
| chrome-c-1.pdf | c | Kadeveer Bevestiging B.V. | PO-26007 | posted |
| chrome-c-2.pdf | c | Kadeveer Bevestiging B.V. | PO-26008 | posted |
| chrome-c-3.pdf | c | Kadeveer Bevestiging B.V. | PO-26009 | held (totals_dont_add_up) |
| libreoffice-d-1.pdf | d | Millpath Electrical Supply LLC | PO-26010 | posted |
| libreoffice-d-2.pdf | d | Millpath Electrical Supply LLC | PO-26011 | posted |
| libreoffice-d-3.pdf | d | Millpath Electrical Supply LLC | PO-26012 | held (bank_details_changed) |
| libreoffice-e-1.pdf | e | Winkelried Messtechnik GmbH | PO-26013 | posted |
| libreoffice-e-2.pdf | e | Winkelried Messtechnik GmbH | PO-26014 | posted |
| libreoffice-e-3.pdf | e | Winkelried Messtechnik GmbH | PO-26015 | held (qty_exceeds_received) |
| libreoffice-f-1.pdf | f | Copper Finch Safety Products Inc. | PO-26016 | posted |
| libreoffice-f-2.pdf | f | Copper Finch Safety Products Inc. | PO-26017 | posted |
| libreoffice-f-3.pdf | f | Copper Finch Safety Products Inc. | PO-26018 | held (unplanned_freight) |
| quartz-g-1.pdf | g | Tern Ridge Bearing Service LLC | PO-26019 | posted |
| quartz-g-2.pdf | g | Tern Ridge Bearing Service LLC | PO-26020 | posted |
| quartz-g-3.pdf | g | Tern Ridge Bearing Service LLC | PO-26021 | held (po_closed) |
| quartz-h-1.pdf | h | Fallow Brook Equipment Services LLC | PO-26022 | posted |
| quartz-h-2.pdf | h | Fallow Brook Equipment Services LLC | PO-26023 | posted |
| quartz-h-3.pdf | h | Fallow Brook Equipment Services LLC | PO-26024 | held (needs_approval) |

The kit asks for renderer versions in each route. The labels record the planned commands and leave version verification for the rendering pass. PDF digests and PDF text checks follow rendering. The kit's ERP loading command imports Docket, so the handoff checks only the accompanying JSON records in isolation.

The kit says to match printed text exactly and allows a normalized value for non-printed currency shown by a symbol. The dollar-denominated forms use that convention where they print dollar symbols only.
