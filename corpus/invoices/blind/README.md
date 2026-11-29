# Docket blind invoice sources

Eight vendor designs were authored as HTML, flat OpenDocument Text, plain text, and RTF, with three invoices in each design. The table records the intended print route for each source, and the labels and ERP records describe the documents and expected posting outcomes.

| PDF | Source | Print route |
| --- | --- | --- |
| chrome-a-1.pdf | chrome-a-1.html | Chrome headless --print-to-pdf |
| chrome-a-2.pdf | chrome-a-2.html | Chrome headless --print-to-pdf |
| chrome-a-3.pdf | chrome-a-3.html | Chrome headless --print-to-pdf |
| chrome-b-1.pdf | chrome-b-1.html | Chrome headless --print-to-pdf |
| chrome-b-2.pdf | chrome-b-2.html | Chrome headless --print-to-pdf |
| chrome-b-3.pdf | chrome-b-3.html | Chrome headless --print-to-pdf |
| chrome-c-1.pdf | chrome-c-1.html | Chrome headless --print-to-pdf |
| chrome-c-2.pdf | chrome-c-2.html | Chrome headless --print-to-pdf |
| chrome-c-3.pdf | chrome-c-3.html | Chrome headless --print-to-pdf |
| libreoffice-d-1.pdf | libreoffice-d-1.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-d-2.pdf | libreoffice-d-2.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-d-3.pdf | libreoffice-d-3.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-e-1.pdf | libreoffice-e-1.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-e-2.pdf | libreoffice-e-2.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-e-3.pdf | libreoffice-e-3.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-f-1.pdf | libreoffice-f-1.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-f-2.pdf | libreoffice-f-2.fodt | LibreOffice headless --convert-to pdf |
| libreoffice-f-3.pdf | libreoffice-f-3.fodt | LibreOffice headless --convert-to pdf |
| quartz-g-1.pdf | quartz-g-1.txt | macOS cupsfilter text-to-PDF |
| quartz-g-2.pdf | quartz-g-2.txt | macOS cupsfilter text-to-PDF |
| quartz-g-3.pdf | quartz-g-3.txt | macOS cupsfilter text-to-PDF |
| quartz-h-1.pdf | quartz-h-1.rtf | macOS AppKit NSTextView via rtf2pdf.swift |
| quartz-h-2.pdf | quartz-h-2.rtf | macOS AppKit NSTextView via rtf2pdf.swift |
| quartz-h-3.pdf | quartz-h-3.rtf | macOS AppKit NSTextView via rtf2pdf.swift |

## Rendered

Printed on 2026-11-29 on this Mac with `make.sh`, the blind kit's script, and pinned in
`digests.json`:
- Chrome 158.0.8127.38 headless (PDF producer Skia/PDF m158);
- LibreOffice 25.8.7.3, from `linuxserver/libreoffice` pinned by digest in `make.sh`;
- macOS 27.0.1 (26A434) Quartz PDFContext, through `cupsfilter` and AppKit (Swift 6.4).

Every PDF is one page. The image was deleted after rendering, so re-printing a LibreOffice
invoice pulls it again by digest; any other renderer version changes the bytes.
