# Public PDFs for parser tests

Real-world PDFs for the contained parser (plan.md, PR 2, U2). Every one of 20 pages or fewer
must be read within half of each limit; Publication 17, at 142 pages, must be refused
`too_many_pages` in under a second, before any text is extracted. Each is a work of the US federal government, so it has no copyright in the US
(17 U.S.C. 105). Downloaded 2026-11-30. Treat them as untrusted input: parse them only in
the limited container.

| File | Kind | Source | SHA-256 | Why public domain |
| --- | --- | --- | --- | --- |
| `irs-fw9-fillable-form.pdf` | Fillable form (AcroForm), 6 pages | https://www.irs.gov/pub/irs-pdf/fw9.pdf | `2d420cbb4123dcf1fb82595b2359cfbb5d81f00b9df9d359fcc7af361d093f53` | IRS Form W-9, written by the IRS |
| `hud-52641a-tenancy-addendum.pdf` | Lease addendum, 5 pages | https://www.hud.gov/sites/dfiles/OCHCO/documents/52641A.pdf | `d257d73c4adce5630414d6425533177cd6f7f7b023cba2c00979e199f6c330be` | HUD-52641-A, the Section 8 tenancy addendum, written by HUD |
| `epa-lead-paint-disclosure-lessor.pdf` | Lease disclosure attachment, fillable, 2 pages | https://www.epa.gov/sites/default/files/documents/lesr_eng.pdf | `abf50bc2bd2dac206f3354e1d5980eb9b769d06cf466e64fb1f17a053d8a3022` | EPA/HUD lead-based paint disclosure for lessors, written by EPA |
| `irs-p17-dense-text.pdf` | Dense text, 2.95 MiB, 142 pages | https://www.irs.gov/pub/irs-pdf/p17.pdf | `2d2381d62c7c77ed4b64b83ac23c28ed85b7c8304eb580c09bd9fd660be0840b` | IRS Publication 17, written by the IRS |
| `irs-p4681-dense-18-pages.pdf` | Dense text, 1.3 MB, 18 pages | https://www.irs.gov/pub/irs-pdf/p4681.pdf | `d87305a0e1817a7f7e7a06bde669586ef76c763878c674196542b624ad5958e7` | IRS Publication 4681, written by the IRS |
| `nara-jfk-104-10003-10041-scan.pdf` | Scan, images only, 1 page | https://www.archives.gov/files/research/jfk/releases/104-10003-10041.pdf | `43e10646e966ea82c4538e6885e8f40de1c81787975b22db56a6105fd45b8f3c` | A federal record released by the National Archives in the JFK collection; the `104-` record prefix is the CIA's. The originating agency was not checked against NARA's index |
| `govinfo-statute-48-pg881-scan.pdf` | Scanned page with a text layer, 1 page | https://www.govinfo.gov/content/pkg/STATUTE-48/pdf/STATUTE-48-Pg881.pdf | `fdfa5e5bceb7eda6589679cf53c6b2cdf6b24b6f192165c3ab7cb35028f70df4` | US Statutes at Large, volume 48, page 881 (1934), published by the GPO |
