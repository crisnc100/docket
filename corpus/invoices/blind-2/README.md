# Docket blind invoice sources, set 2

The builder that wrote the first blind set wrote sixteen vendor designs from the blind kit
alone, two invoices each, as HTML, flat OpenDocument Text and plain text. Eight designs, picked at
random before any was rendered, are here and run against the reader frozen at 16ff225. The
other eight stay sealed until the PR 7 freeze: they are not in this repository, and
`sealed.json` records their names and source digests. Two of the eight here, chrome-e and
libreoffice-k, are Dutch (nl-NL); the other six are English.

| PDF | Source | Print route |
| --- | --- | --- |
| chrome-e-1.pdf | chrome-e-1.html | Chrome headless --print-to-pdf |
| chrome-e-2.pdf | chrome-e-2.html | Chrome headless --print-to-pdf |
| chrome-f-1.pdf | chrome-f-1.html | Chrome headless --print-to-pdf |
| chrome-f-2.pdf | chrome-f-2.html | Chrome headless --print-to-pdf |
| libreoffice-g-1.pdf | libreoffice-g-1.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-g-2.pdf | libreoffice-g-2.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-h-1.pdf | libreoffice-h-1.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-h-2.pdf | libreoffice-h-2.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-k-1.pdf | libreoffice-k-1.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-k-2.pdf | libreoffice-k-2.fodt | LibreOffice headless --convert-to pdf |
| quartz-l-1.pdf | quartz-l-1.txt | Quartz via cupsfilter (plain text) |
| quartz-l-2.pdf | quartz-l-2.txt | Quartz via cupsfilter (plain text) |
| quartz-m-1.pdf | quartz-m-1.txt | Quartz via cupsfilter (plain text) |
| quartz-m-2.pdf | quartz-m-2.txt | Quartz via cupsfilter (plain text) |
| quartz-p-1.pdf | quartz-p-1.txt | Quartz via cupsfilter (plain text) |
| quartz-p-2.pdf | quartz-p-2.txt | Quartz via cupsfilter (plain text) |

`labels.json`, `erp_records.json` and `NOTES.md` are the writer's, cut to these sixteen
invoices. The labels were then checked against poppler's text of each PDF and corrected
where the PDF differs from the source (see `builds/invoices/measure.md`, "Blind-2"):

- In chrome-e-1 and chrome-e-2, Chrome prints the three totals without their cents
  ("€ 1.927,"), so their printed text is null and both invoices are expected to hold as
  `fields_missing`. The values stay as written.
- Descriptions that LibreOffice wraps onto two lines are labelled as two printed parts.

## Rendered

Printed on 2026-11-29 on this Mac with `make.sh`, the blind kit's script, and pinned in
`digests.json`:
- Chrome 158.0.8127.38 headless (PDF producer Skia/PDF m158);
- LibreOffice 25.8.7.3, from `linuxserver/libreoffice` pinned by digest in `make.sh`;
- macOS 27.0.1 (26A434) Quartz PDFContext, through `cupsfilter`.

Every PDF is one page. The image was deleted after rendering, so re-printing a LibreOffice
invoice pulls it again by digest; any other renderer version changes the bytes.
