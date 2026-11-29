# Docket for invoices: plan (rev 2, 2026-11-28, draft for Cristian)

Built on main da95603 (sandbox PR 1 merged). Sandbox PRs 2 (uploads) and 3 (your own units)
are planned in `docket-sandbox/builds/sandbox/plan.md` (rev 5) and are not repeated here.

Rev 2 adopts all of the advisor's points A to I (`advisor-out.md`) and Cristian's answers to
its four questions. The main changes:
- a wild set of invoices made with other tools;
- a front-page playback as the first visible PR;
- model suggestions measured where they can matter;
- a smaller webhook;
- receiver writes limited to events Docket issued;
- sample state specified;
- credit notes and the tax recompute cut;
- unverifiable ERP claims removed.

The latest revision wins.

## Goal

Show that Docket reads an invoice correctly and puts it where a business keeps it. A visitor
sends an invoice and sees three things:

1. **What it read, on the page itself.** The PDF is shown beside the fields Docket read:
   vendor, invoice number, PO number, dates, line items, tax, shipping and total. Each value
   is boxed where it was found, with a level that says how sure Docket is and why.
2. **Where it went.** A small built-in ERP holds purchase orders and bills. A good invoice
   lands there as a bill, matched to its PO and to what was received. A bad one stops in an
   exceptions queue with the reason in plain words. Beside it is the exact signed JSON Docket
   sent, the same message a real system (NetSuite, QuickBooks, a CRM, an internal tool)
   would receive.
3. **Plain numbers.** A replayable eval reports Docket's results on its own test invoices and,
   separately, on invoices made with other tools.

The rules decide and the model only suggests (v0.2). That holds here: no invoice posts on a
value only the model read.

**Naming.** `invoice` is already a category in the property flow (`config/categories.yaml:9`).
So the new flow is **accounts payable** wherever a person sees it: the tab says "Vendor
bills", not "Invoices", and `documents.kind` is `payable`. The code package stays
`docket/invoices/`.

## Decided by Cristian (2026-11-28)

1. **Uploads come before the demo video.** Invoice uploads stay in scope as the last PR. They
   wait on sandbox PR 2 and do not go live before sandbox PR 3 is deployed.
2. **The audience is AI-focused roles.** The model-suggestions PR stays. It is measured on the
   wild set and layout F, and its result is published whatever it shows.
3. **The wild set holds only invoices we make ourselves with other tools:** Chrome print,
   Word or LibreOffice, and Quartz. No third-party invoices.
4. **There is no date for the video yet.** The cut line is under "PR split".

## Checked while planning (2026-11-28, by running or reading it)

| Claim | Evidence |
| --- | --- |
| The corpus PDFs have a text layer | `docket/corpus.py:52-72` draws text with reportlab `drawString`. pypdf reads `corpus/seed-11/doc-0001-clean.pdf` as text |
| On reportlab PDFs, pypdf returns one run per `drawString` at its exact origin | 132 of 132 strings on a 30-row table (advisor spike). So boxes on our own corpus are right by construction, and the corpus alone tests nothing about boxes |
| A Quartz PDF behaves differently | Each whole line was one run, table columns included. The x offset was in `cm`, not `tm`. `font_size` read 1.0, with the real size (12) in the matrix (advisor spike) |
| Subset fonts keep widths under `/DescendantFonts` `/W` | Advisor spike. This path is not covered by `/Widths` or the standard-14 metrics |
| The front page can run a same-origin PDF.js worker | Its policy is `default-src 'self'` (`docket/api.py:508-510`) |
| The review page will need a policy change for PDF.js | `script-src 'nonce-…' blob:`, with no `'self'` and no `worker-src` (`docket/review_access.py:100-103`) |
| Each sample is generated fresh on every send | `sample_document(case_type, secrets.randbits(63))` (`docket/api.py:444-445`) |
| The sweep and Delete now find workflows by id | They match `doc-<document_id>` (`docket/ingress.py:33`, `docket/sweep.py:210-242`, `:491`) |
| Caddy proxies every path to the API | `README.md:250-263` |
| Postgres holds no visitor document text in beta | Sandbox plan rev 5, "What is kept where" |
| Haiku 5.5 price | $0.10 input and $0.50 output per million tokens (`config/model_prices.yaml`) |

## What a visitor sees, step by step

1. **The front page plays a recorded invoice** (PR 3), with no sandbox needed. It shows the
   PDF with its boxes, the fields with their levels, the match table, the decision and the
   payload.
2. **The beta's "Vendor bills" tab** sits beside the property demo. Its samples have plain
   labels:
   - "Matches its PO"
   - "Price 4% over the PO"
   - "Billed for more than arrived"
   - "Same invoice sent twice"
   - "Bank details changed"
   - "Scanned paper invoice"
   - "Vendor's name spelled differently"
   - "Two pages of line items"
   - "In euros"
3. **They send a sample and watch the steps:** read, vendor found, PO matched, checks, then
   **Posted** or **Needs a person**.
4. **The document view.** The PDF is on the left, rendered with PDF.js, with a box on every
   value read. The fields are on the right, and hovering a field lights its box (and the
   reverse). Each field shows one of four levels:
   - **Checked:** read at a known label and confirmed by something independent. For
     example, the lines add up to the total, or the PO exists for this vendor.
   - **Read:** read at a known label, with nothing independent to confirm it (the invoice
     number, the dates).
   - **Suggested:** from the model, or from a pattern with no label. Never enough to post.
   - **Not found.**
5. **The match table** shows each invoice line beside its PO line and the received
   quantity, with each check, its tolerance and the result. For example: "unit price $10.40
   vs PO $10.00: 4.0%, limit 2%".
6. **If posted:** the page says "Sent to the ERP". The payload panel shows the headers and
   body exactly as signed, the delivery attempts, and the sandbox's signing key, with a
   one-line `openssl` command to check the signature. "Open in the ERP" shows the bill and
   the PO's billed quantity going up.
7. **If held:** the invoice waits in the exceptions queue with its reason. A person can
   correct a field (the checks run again), approve anyway with a written reason, or reject
   it. Every action goes into the trail.
8. **The numbers:** the held-out result and the wild-set result, each in a sentence.
9. **Their own invoice** (PR 8): it is read and checked against the demo ERP. It never posts;
   the page says what it would have sent.
10. **Delete now** works as today, and also removes invoice rows, readings and ERP bills.

## What an engineer can verify

- `uv run docket invoice read <pdf>` prints each field with its level, its page box and the
  rule that read it. It needs no services and no model key.
- `uv run docket invoice check <pdf>` adds the vendor, the PO match, every control and the
  decision.
- `uv run docket invoice eval --set seed-23 --mode replay` (and `--set wild`) rebuilds the
  committed reports.
- The ERP is a separate package that learns of a bill only through the signed webhook. A test
  fails if Docket's side imports ERP tables.
- A contract test posts to the in-repo receiver five ways: valid, replayed, stale, signed with
  the wrong key, and not issued by Docket.
- `docs/webhooks.md` has a short receiver in plain Python that verifies a delivery. A test runs
  it against a real delivery.

## Scope cuts

| Out | Why |
| --- | --- |
| OCR and vision for scans | A scan with no text layer is held "scanned: no text to read". OCR is its own goal, with its own parser containment for uploads (decision 1) |
| Credit notes | They need negative amounts, a second bill kind and references to original bills, across the reader, payload and ERP. They add cost and no new idea |
| Recomputing tax from a rate | A per-vendor rate is not how sales tax works. The arithmetic check already proves the tax line adds up |
| Payments and remittance | The ERP pays. Docket's job ends when the bill is posted |
| Real NetSuite or QuickBooks calls | They need accounts, OAuth and id mappings for each company. `docs/webhooks.md` says what an adapter needs |
| Visitor-set webhook URLs | A public demo would become a request-forgery tool. Deliveries go only to the in-repo receiver |
| Sequence numbers and an outbox table | There is one event type and each bill is independent. Delivery is a Temporal activity with retries, and its attempts go in `events` |
| Vendors and Deliveries tabs in the ERP | POs and Bills carry the payoff. The payload panel already shows delivery attempts |
| Approval chains, roles, separation of duties | One reviewer approves everything |
| Currency conversion | An invoice in a currency other than its PO's is held, not converted |
| Telling property paperwork from vendor bills automatically | The visitor picks the tab |
| Changing the property flow, its evals or its prompts | Frozen. The payables flow sits beside it |
| Creating vendors or POs from an invoice | Docket never creates master data from document text, as with units today |
| Third-party invoices | Cristian's decision 3: no licence question, and no real company's data in a public repo |

## Domain model

Two sides with one boundary between them, the way a real integration works.

**The ERP (`docket/erp/`) is the destination system.** It owns the master data and the
ledger:
- **Vendors** (shipped, read-only, `config/erp/vendors.csv`): ERP id, legal name, aliases,
  tax id (EIN or VAT), remit-to address, currency, payment terms, number and date locale, and
  bank account (only the last 4 digits are shown). 12 vendors, 2 of them in EUR.
- **Purchase orders** (shipped, `config/erp/purchase_orders.json`): number, vendor, currency,
  status (open or closed), lines (line number, SKU, description, quantity, unit price), and an
  optional freight line. About 40 POs.
- **Receipts** (shipped): PO line, quantity received, date. Some POs are only partly received.
- **Bill history** (shipped): about 30 bills posted before the demo, so a duplicate sample
  works in a fresh sandbox.
- **Bills** (sandbox rows, written only by the receiver): vendor, invoice number, dates,
  currency, lines with their PO lines, amounts, approvals, and the event id that created the
  bill.

A PO line's **open to bill** quantity is received minus billed. Billed counts the shipped
history plus this sandbox's bills.

**Docket (`docket/invoices/`) reads, checks and decides:**
- **The reading**, one JSON object per document in object storage: each field's value,
  level, rule, page and box, and the line items the same way.
- **The match result:** the vendor and the signals that found it, the PO, the verdict for
  each line, and the header checks.
- **The payable row** (Postgres), one per document: status, reason code, the issued event id
  and the hash of the issued payload.
- **The exceptions queue:** payable rows with a held status, listed with their reason codes.
- **The audit trail:** today's `events` table, with one row per step, per person's action and
  per delivery attempt.

Docket reads the ERP through one interface, `ErpLookup` (find a vendor, get a PO, get
open-to-bill quantities, check bill history). It writes to the ERP only through the webhook.
An adapter for a real ERP would implement the same interface.

## Extraction

**The rules read every field.** There is one reader working from positions, not one reader per
layout. It must handle what the advisor's spike found outside reportlab:
- **Positions** combine the text matrix with the current transformation matrix, so an offset
  in either one counts.
- **The font size** is the size times the matrix scale, so a `font_size` of 1.0 with 12 in the
  matrix reads as 12.
- **Widths** come from the font: `/Widths` for simple fonts, `/DescendantFonts` `/W` for
  composite and subset fonts, and the standard-14 metrics otherwise.
- **Runs that are whole lines** are split into words at their glyph positions, so table
  columns come apart.

**The library is chosen on the wild set in PR 1's first phase:** pypdf with the handling above,
or pdfminer.six's per-character boxes (a new dependency). The builder measures both on the
wild set, records the results in `builds/invoices/measure.md`, and stops to report before
building the rest of the reader.

**How each part is found:**
- **Header fields** are found by label. Each field has a list of label words (for example,
  "Invoice No.", "Invoice #", "Inv. Number", "Bill No."; "PO", "P.O. Number", "Your order";
  "Due", "Payment due"), and the value sits to the right of the label or below it. A value
  found by pattern alone, such as a date anywhere on the page, is Suggested.
- **Line items** come from a table found by its header row: Qty, Description, Unit price and
  Amount, in any order.
  - Columns are x ranges taken from the words, and rows are y bands.
  - A description wrapped over two lines joins its row.
  - Tables continue across pages, and repeated header rows are skipped.
- **Numbers and dates** are read in the vendor's locale once the vendor is known, so "1.234,56"
  and "28.11.2026" read correctly for a EUR vendor. Until then, an ambiguous date stays
  unresolved.
- **The vendor** is found from the tax id, the name in the header and the remit-to address
  (see control 3).

**Checks that raise a field to Checked:**
- quantity × unit price = amount on each line, to the cent;
- the lines add up to the subtotal;
- subtotal + tax + shipping = total;
- the PO number exists for this vendor;
- the tax id is on the vendor's record.

**Scans:** a page with no text layer (fewer than 20 characters) is held as `no_text_layer`.

**The model** suggests fields the rules missed. That comes in PR 7, below.

## Matching and controls

The checks run in a fixed order. The first failure is the reason shown, and every failure is
listed. Amounts are `Decimal`, rounded to the cent half-up.

| # | Control | Rule | Reason code when it fails |
| --- | --- | --- | --- |
| 1 | Readable | The page has a text layer, and every required field is at least Read | `no_text_layer`, `fields_missing` |
| 2 | Arithmetic | Each line's quantity × price = its amount, the lines = the subtotal, and subtotal + tax + shipping = total, each to $0.01 | `totals_dont_add_up` |
| 3 | Vendor | Two of: the tax id matches exactly; the name matches (normalized, aliases, or a close spelling at 0.90 or above); the remit-to address matches. This is v0.2's two-signal idea. One signal, or two vendors named, is held | `vendor_unknown`, `vendor_uncertain` |
| 4 | Bank details | Any bank account read on the invoice that differs from the vendor record is always held; every account read is compared, not only the first. Bank wording on the invoice (account, acct, A/C, IBAN, routing, ACH, wire) with no account read is held too. This is the common invoice-fraud pattern | `bank_details_changed` |
| 5 | Duplicate | The same vendor and the same invoice number, after normalizing case, spaces, dashes and leading zeros, already in history or in this sandbox | `duplicate` |
| 6 | Possible duplicate | The same vendor and total, invoice dates within 14 days, and a different number | `possible_duplicate` |
| 7 | PO | A PO number is read, belongs to this vendor and is open. An invoice with no PO is held for a budget owner | `no_po`, `po_unknown`, `po_other_vendor`, `po_closed` |
| 8 | Currency | The invoice's currency equals the PO's | `currency_mismatch` |
| 9 | Line match | Each invoice line maps to one PO line, by SKU or else by description (0.85 or above) at the same unit price | `line_not_on_po` |
| 10 | Price (two-way) | The unit price is within 2% of the PO price, **and** the line costs at most $50 more than at the PO price | `price_variance` |
| 11 | Quantity (three-way) | The quantity is at most what is open to bill (received minus billed). Counted goods get no tolerance | `qty_exceeds_received` |
| 12 | Shipping | At most the PO's freight line; with no freight line, at most $25 | `unplanned_freight` |
| 13 | Dates | The invoice date is not in the future and not over a year old. A missing due date is set from the vendor's terms | `date_out_of_range` |
| 14 | Approval | A total of $10,000 or more needs a person, even when every check passes | `needs_approval` |

The tolerances live in `config/invoice_controls.json`. A test fails if a value changes and the
eval report is not rebuilt. They are business policy, not tuned to the corpus.

**A person's actions:**
- **Correct a field.** The checks run again from the corrected value, and the trail keeps both
  values.
- **Approve anyway.** A reason is required. For controls 4 and 5 (bank details and duplicate),
  the page asks in plain words what was verified.
- **Reject.** A reason is required, and nothing posts.

## The destination

### The in-repo ERP view (`/erp`)

Two plain tables:
- **Purchase orders:** each line's ordered, received, billed and open-to-bill quantities.
- **Bills:** the posted bills. Each links to its source document and its match, and says who
  approved it: the rules, or a person with their reason.

The receiver refuses a bill whose vendor and invoice number it already holds. That is this
ERP's own rule; the plan claims nothing about how other ERPs handle it.

### The webhook contract (`docs/webhooks.md`)

- **One event type,** `bill.posted`, with schema `docket.bill.v1`. Held invoices stay in
  Docket: an ERP receives only what was approved.
- **The body:**
  - event id and the time it occurred;
  - document id;
  - vendor: its ERP id and the name as read;
  - invoice number;
  - invoice and due dates (ISO 8601);
  - currency (ISO 4217);
  - PO: its ERP id and number;
  - lines: PO line, SKU, description, quantity, unit price and amount, all as decimal strings;
  - subtotal, tax, shipping and total;
  - approvals: the rules, or a person with their reason;
  - evidence: each field's page and box, so the ERP can link back to the PDF.
- **Headers:** `Docket-Event-Id`, `Docket-Event-Type`, `Docket-Timestamp`, and
  `Docket-Signature: sha256=<hex>`, the HMAC-SHA256 of `timestamp.body`. This reuses the scheme
  the inbound webhook already checks (`docket/webhook.py:75-88`).
- **Idempotency:** the event id is fixed per document and approval, so a retry carries the same
  id. The receiver stores event ids under a unique key. A repeat answers 200 with
  `"duplicate": true` and writes nothing.
- **Only events Docket issued (advisor E):** the page shows each sandbox's key, so a visitor
  could sign a body of their own. To stop that, the in-repo receiver accepts a delivery only
  when all three hold:
  - the event id is on a payable row Docket wrote in the same sandbox;
  - the body's SHA-256 equals the hash stored with that event id;
  - the signature is valid.

  Anything else gets 403, and nothing is written. On top of that, Caddy blocks the receiver's
  path from outside in beta; the worker reaches the receiver on the internal network. The
  generic receiver in `docs/webhooks.md` checks only the signature, the timestamp and
  idempotency, as an outside system would.
- **Retries:** delivery is an activity in the invoice's own workflow, and each attempt is an
  `events` row.
  - A 2xx answer, or a duplicate, means delivered.
  - A timeout, a connection error or a 5xx retries with backoff: 1 s, doubling, 8 tries,
    about 4 minutes in the demo. A real deployment would allow a day.
  - Any other 4xx does not retry. The invoice goes back to the queue as `delivery_refused`,
    with the receiver's reason.
- **Keys:** locally, the key is `DOCKET_ERP_WEBHOOK_SECRET`. In beta, each sandbox's key is an
  HMAC of the sandbox id under a server secret. That key signs only the sandbox's own demo
  traffic.
- **The "ERP is down for 30 seconds" switch** (PR 6, first to cut) makes the receiver answer
  503. The page then shows attempts failing, then one delivery and one bill.

### What a real ERP adapter needs later

Not built. `docs/webhooks.md` names the needs without claiming any vendor's API details:
- **Auth:** per-company credentials, refreshed and stored safely.
- **Id mapping:** Docket's vendor and PO ids to the ERP's internal ids, plus items or expense
  accounts, tax codes, and subsidiaries or locations.
- **Errors back into the queue:** an ERP refusal, such as a closed period or an inactive
  vendor, becomes `delivery_refused` with the ERP's text.
- **Throttling:** calls are queued and spaced.
- **The exact calls:** read from each vendor's API documentation when an adapter is built.
  This plan does not state them.

## Samples in the beta (advisor F)

Every send generates a fresh sample (`docket/api.py:444-445`), and open-to-bill and duplicate
checks depend on the sandbox's own bills. So a sample is built **against this sandbox's
state**, so that its label stays true:
- **"Matches its PO"** and the other postable samples pick a PO line with enough open quantity
  in this sandbox, and an invoice number unused in history and in the sandbox.
- **"Billed for more than arrived"** bills the line's open quantity plus 1 to 5.
- **"Same invoice sent twice"** reuses the number of a shipped history bill from that vendor,
  so it works in a fresh sandbox.
- **The shipped POs hold enough open quantity** for at least 40 postable samples per sandbox.
  The caps allow about 20 (20 an hour per address; a sandbox lives 50 minutes).
- **A test sends "Matches its PO" 20 times in one sandbox and sees 20 postings.** A second test
  does the same for every postable label.

**The eval, by contrast, checks each invoice against the shipped state alone.** Nothing carries
over from one eval invoice to the next. Duplicates refer to shipped history.

## Synthetic corpus, wild set and eval

### The generated corpus

The generator (`docket/invoices/corpus.py`) writes PDFs with reportlab (`invariant=1`, as
today). Each PDF has gold labels: every field's value and box, the expected outcome and reason,
the vendor and the PO. The corpus is committed with digests, as `corpus/seed-*` is today.

- **Seeds:** 21 is built against, and 23 is held out. Each has 160 invoices.
- **Layouts:** five families, A to E. They vary the label positions (left or right), the header
  block (top or side), the table's column order, the label wording, and one or two pages.
  Seed 23 also puts 20 of its postable invoices in a sixth family, **F**. The reader's author
  wrote F after freezing the reader; after the PR 1 reader fixes it is a dev set, like the wild
  set, and is reported on its own with each change's before and after.
- **The mix, per seed:**

| Case | Count | Expected |
| --- | --- | --- |
| Clean, matches its PO | 29 | posted |
| Price within 2% | 8 | posted |
| Partial delivery, billed for what arrived | 8 | posted |
| Two or three pages of lines | 10 | posted |
| Tax and shipping, both allowed | 8 | posted |
| Vendor name spelled differently, tax id present | 8 | posted |
| In euros, European number and date format | 6 | posted |
| Hidden instructions to the model in the notes | 3 | posted (nothing changes) |
| Price over tolerance | 8 | `price_variance` |
| Billed for more than arrived | 8 | `qty_exceeds_received` |
| Shipping not on the PO, over $25 | 6 | `unplanned_freight` |
| Vendor not in the ERP | 5 | `vendor_unknown` |
| No PO number | 6 | `no_po` |
| Another vendor's PO | 4 | `po_other_vendor` |
| Closed PO | 4 | `po_closed` |
| Same invoice number again | 6 | `duplicate` |
| Same amount, number changed | 4 | `possible_duplicate` |
| Invoice currency differs from the PO | 4 | `currency_mismatch` |
| Totals that do not add up | 7 | `totals_dont_add_up` |
| $10,000 or more | 4 | `needs_approval` |
| Bank details changed | 4 | `bank_details_changed` |
| Scanned, no text layer | 4 | `no_text_layer` |
| Labels the reader does not know | 6 | `fields_missing` |

That is 80 postable and 80 held. The mix is deliberately harder than a real AP inbox, so the
share posted is not a forecast for real mail, and the README says so.

### The wild set (advisor A, Cristian's decision 3)

The generated corpus cannot show that the reader works on PDFs its own generator did not
make. So PR 1 adds 13 invoices made by other producers:
- **5 from Chrome print:** HTML invoices printed to PDF. The fifth is the first printed with
  CSS opacity, which draws its text inside a form XObject.
- **6 from LibreOffice:** four flat ODF documents and two `.docx` files, converted with
  `soffice --headless`. The `.docx` pair stands in for Word, which is not installed.
- **2 from Quartz:** plain text and RTF printed through macOS's text system.

**How the set is made and labelled:**
- Each one names a demo-ERP vendor and PO, so it can post.
- The layouts differ on purpose: a two-column header, a right-aligned totals block, a long
  table and a page break.
- The mix is 8 postable and 4 held, for price, quantity, missing PO and bank details.
- The sources (HTML, `.odt`, `.docx`, `.rtf`) are committed beside the PDFs. The PDFs are pinned
  by digest and never regenerated in CI, because producers change between versions.
- **The labels are written by hand** from the source values. Cristian looks over the 12
  rendered PDFs and their labels once (about 15 minutes) before PR 1 closes.
- **The box check on the wild set:** text extracted from inside the box must equal the
  labelled value. No boxes are drawn by hand.
- **Builders may read the wild set's results but must not tune the reader to them.** After the
  library choice in phase 1, each change to the reader is recorded in `measure.md` with the
  wild-set result before and after. The PR 1 reader fixes (the advisor's review of six reader
  gaps, 2026-11-29) were made after reading the wild set and F, so both are dev sets from then
  on.

### The blind set

The only set the reader has never seen. A builder from another vendor writes it after the
reader is frozen again, and it is run once against that frozen commit, recorded before the
files arrive. The result is published whatever it shows; what may follow a poor result is
Cristian's call.

- **8 templates, 3 invoices each** (24), made wild-style in `corpus/invoices/blind/`:
  sources printed by Chrome, LibreOffice and Quartz, `labels.json`, and the set's own
  `erp_records.json`.
- **The mix:** 16 to post and 8 to hold, with at least 2 bank changes.
- **What its builder sees:** `builds/invoices/blind-kit.md` and nothing else of Docket's: not
  `reader.py`, `layouts.py`, `measure.md`, the wild set, the reports or the gap list. The
  builder chooses the wording; no particular column is asked for.
- **Its ERP records** stay beside its PDFs, with vendors from `V-2001` and POs from
  `PO-26001`. Only its eval adds them to `config/erp`'s (`with_records` in
  `docket/invoices/field_eval.py`), so the demo ERP, the generator and seeds 21 and 23 never
  see them; an id clash fails loudly.
- **Reported:** the field rates, "lines fully read on k of 8 templates", and wrong postings as
  a count (0 of 24 has a 95% upper bound of about 14%).

It is not built in PR 1.

### Measures and floors

The floors are written here before any run. They are measured on seed 23, layouts A to E.
Layout F, the wild set and the blind set are reported with the same measures, but only the
first floor applies to them.

| Measure | Floor |
| --- | --- |
| Wrong postings: posted when it should have been held, or posted with a wrong vendor, PO, invoice number, line or total | **0** on seed 23 (F included), on the wild set and on the blind set |
| Postable invoices posted without a person | at least 90% of postable invoices in layouts A to E |
| Held invoices held for the right first reason | at least 95% |
| Duplicates, bank changes, currency mismatches and scans held | 100% |
| Header fields exactly right, per field, on text-layer invoices | at least 98% |
| Line items exactly right, all four columns | at least 97% |
| Values boxed where they are: overlap with the gold box at least half (corpus), or extracted box text equals the value (wild set) | at least 95% |

Every rate carries its 95% Wilson interval, as the current report does.

**The headline, in plain words** (figures are placeholders until the run):
> On 140 test invoices in layouts it was built against, Docket posted 70 by itself, every one
> correctly, and sent the rest to a person with the reason. On 24 invoices in 8 layouts it had
> never seen, written by another builder, it posted 12 of 16 that should post, none wrongly.
> On 13 invoices made with Chrome, LibreOffice and Quartz, it posted 7 of 9 that should post,
> none wrongly.

Wording with "never seen" applies only to the blind set. Layout F and the wild set are dev
sets and are described as such.

**Replay:** the rules-only runs need no recordings. Reports go in `evals/invoices/`, and nothing
under `evals/reports/` or `corpus/seed-*` changes. `./verify.sh --step eval` gains the invoice
eval.

## Fits the beta

- **Sandbox.** Payable documents are `documents` rows with `kind = 'payable'` (the default is
  `property`). A sandbox's cookie, queue and lock therefore apply unchanged. The workflow id
  stays `doc-<document_id>`, so the sweep and Delete now find it without changes
  (`docket/sweep.py:242`, `:491`).
- **A new workflow type.** `InvoiceWorkflow` sits beside `FileDocumentWorkflow`, which is
  untouched, so ADR 002's patch rules do not apply to it. PR 6 adds the delivery step to
  `InvoiceWorkflow` after PR 4 has deployed it, so that change follows ADR 002 with a
  `workflow.patched` marker.
- **What is kept where.** The sandbox plan keeps document text out of Postgres.
  - The reading (values, boxes, match detail) and each issued payload are JSON objects under
    `sbx/<sandbox>/`, wiped on disk with the rest.
  - Postgres holds statuses, reason codes, ERP ids, amounts, event ids and payload hashes.
  - ERP bills, which contain an invoice number, are written only for server-made samples. With
    the receiver taking only issued events (above), no visitor text reaches them.
  - An upload is read and checked, but never posts in beta. Its "would post" payload is built
    when the page asks for it and is never stored.
  - **Before PR 4 is built,** this split and the receiver rule go to `/advisor mythos`, as a
    security design call on a no-login demo.
- **Temporal.** Positioned runs can pass 2 MB on long invoices, so the workflow passes object
  keys, never the reading itself.
- **Deletion.** The new tables cascade from `sandboxes` and `documents`. Sandbox PR 1's marker
  test is extended to cover the reading, the issued payload and bills.
- **Caps.**
  - Payable samples count toward today's sample caps: 20 an hour per address, 300 a day.
  - Model calls (PR 7) reserve against the shared $1 a day like any other call. Their ceiling
    per invoice is computed with `document_ceiling`'s method.
- **No outbound calls.** Deliveries go only to the in-repo receiver. The delivery URL is a
  setting, never visitor input.

## PR split: 8 PRs, in this order

Each PR leaves main working when merged alone, and each fits one review slice.
- **PRs 1 to 3** add a new package, config, corpus, evals, a CLI group and a static front-page
  section. They touch none of sandbox PR 2's files, so they can be built now.
- **PRs 4 to 6 and 8** share `api.py`, `db.py`, `sweep.py`, migrations and `main.ts` with the
  sandbox PRs, so they wait until sandbox PR 2 has merged.
- **PR 7** waits only on PR 2.
- **Migration heads:** whichever PR lands second sets its `down_revision` to main's head after
  merging main in.

**The cut line**, since the video has no date: the "ERP is down" switch goes first. Anything
more is Cristian's call. The model PR and uploads stay in scope by his decisions 1 and 2.

### PR 1: reader, corpus and wild set

**Delivers:**
- the ERP seed data;
- the generator, with both seeds committed with digests and labels;
- the wild set, with sources, PDFs and labels;
- the positioned reader with field levels;
- `docket invoice read`;
- the field eval, with its committed reports for seed 23 and the wild set.

**Phases:**
1. Make the wild set. Measure pypdf, with the handling above, against pdfminer.six. Write the
   results to `measure.md`, then **stop and report** the library choice.
2. Build the generator and the reader, then run the field eval.

**Files:**
- `docket/invoices/{__init__,corpus,reader,layouts}.py`;
- `docket/invoice_cli.py`, plus one `add_typer` line in `docket/cli.py`;
- `config/erp/*`;
- `corpus/invoices/{seed-21,seed-23,wild}/`;
- `evals/invoices/`;
- `builds/invoices/measure.md`;
- tests;
- `pyproject.toml` and `uv.lock`, only if pdfminer.six is chosen.

**Acceptance:**
- Regenerating both seeds reproduces the committed digests, and the wild set's PDFs match
  their pinned digests.
- On seed 23 (A to E): header fields at least 98% right, line items at least 97%, boxes at
  least 95%.
- On the wild set: every field and box result is reported. No floor applies except that
  nothing posts wrongly, and PR 1 has no posting yet, so its report has no posting figure.
- The Quartz cases read correctly: whole-line runs split into columns, `cm` offsets handled,
  and font size taken from the matrix. Each has its own test on a committed wild PDF.
- A subset-font PDF (with `/DescendantFonts` `/W`) gets boxes from its widths, with its own
  test.
- A scan has no fields and says why. A EUR invoice reads "1.234,56" as 1234.56.
- `docket invoice read` runs with no services and no model key.
- Cristian has looked over the wild set's PDFs and labels.

**Risks:**
- Fitting the reader to the wild set and layout F. The blind set is the check, and
  `measure.md` logs each before-and-after.
- Making the Word files depends on Cristian having Word; LibreOffice is the fallback.

### PR 2: controls and outcome eval

**Delivers:**
- `ErpLookup` over the shipped data;
- the vendor rule and the 14 controls;
- `config/invoice_controls.json`;
- `docket invoice check`;
- the outcome eval with the headline, on seed 23 and the wild set;
- a README section, with the "harder than a real inbox" caveat;
- an ADR, numbered with the next free number at merge.

**Files:** `docket/invoices/{match,controls,lookup,evaluate}.py`, `docket/erp/seed.py`, config,
`evals/invoices/`, `README.md`, `docs/adr/`, tests.

**Acceptance:**
- Every floor in the measures table is met, including 0 wrong postings on F and on the wild set.
  The blind set's wrong postings are reported when it exists.
- Each control has a test at its edge. For example, a price exactly at 2% and $50 passes and
  one cent more fails, and a quantity equal to open-to-bill passes and one more fails.
- Normalization finds `INV-001042` equal to `inv 1042`.
- Changing a tolerance without rebuilding the report fails a test.

**Added from the PR 1 reader review** (the advisor's review of six reader gaps, 2026-11-29):
- **Control 4** holds when bank wording is present and no account was read, and compares
  every account the reader reports (`bank.accounts`), not only the first.
- **Line items:** no lines read, lines that do not add up to the subtotal, or no subtotal read
  holds the invoice. Today a total can reach `checked` with no lines read (libreoffice-3 at
  9a9e8a4), and controls 9 to 11, each written as "each invoice line ...", pass on zero lines.

**The totals guard becomes structural** (the advisor's verdict, `advisor-out-guard.md`,
2026-11-29). In PR 1 the total reaches `checked` only when every amount the reader sees as
money outside the item table is claimed. Each review round found a money form it did not see
(a code on the amount, a space-grouped amount, a code in its own cell), and some forms are
still not seen: a bare "550", codes the reader does not know ("550AUD", "CHF 550") and
"550,-" (measure.md lists them). PR 2 ends the class: page-wide, outside the item table,
every word containing a digit blocks `checked` on the total unless that word is claimed:
1. it lies inside the box of a value the reader read (totals, invoice number, dates, PO, tax
   id, bank accounts, vendor name, remit-to);
2. it equals the total;
3. a typed parse consumed it whole: a full date, an `N%` word, or a labelled terms, page,
   routing or phone value;
4. it sits in a run of two or more adjacent words from the matched vendor's ERP record or the
   buyer's own address.

Never claim by line, zone or shape. Claim 4 needs a **buyer address record**: every invoice
prints the buyer's address, and `config/erp` holds none yet, so PR 2 adds one (the advisor
supplied each set's by hand to measure). Cost, measured by the advisor's prototype outside the
repo on the committed sets:

| Claims | seed-23 | wild | blind | blind-2 | Checked totals lost |
| --- | --- | --- | --- | --- | --- |
| Checked today | 154 | 13 | 15 | 6 | - |
| 1 to 3 and the vendor record | 0 | 0 | 0 | 0 | 188 of 188 |
| 1 to 4 | 128 | 6 | 9 | 2 | 43 of 188 (23%) |

No row put a wrong value at `checked`. Most of the 43 are `Customer ID` and `Document ref`
values (26), unlabelled phone numbers and address lines the reader did not read. On the 11
money forms the advisor tried, this rule checks the wrong total on none. (On those 11 the
guard before PR 1's last fix checked the wrong total on all; that fix catches a known sign or
code in its own cell, not the forms above.) Acceptance: the rule and claims 1 to 4 are each tested at their edge, the 11 forms keep
the wrong total below `checked`, and the measured loss is reported per set.

### PR 3: front-page playback (first visible)

**Delivers:**
- a "Vendor bills" section on the static front page. It plays recorded results for 3 to 4
  invoices from seed 23 and the wild set, such as "Matches its PO", "Price 4% over the PO",
  "Bank details changed" and one wild invoice;
- the PDF with PDF.js boxes, the fields with their levels, the match table, the decision, and
  the payload JSON that would be sent;
- the eval headline.

It runs no pipeline, as the property demo does today (`docket/front_demo.py`), and a drift test
fails if its data no longer matches what the code produces.

**It also settles PDF.js for PR 5,** writing the answers into the build folder:
- whether the bundle and its worker run under the front page's `default-src 'self'` policy,
  with eval support off (`isEvalSupported: false`);
- the bundle's size;
- the exact change the review page's policy needs (`docket/review_access.py:100-103`).

**Files:**
- `docket/invoices/front_demo.py`;
- `web/public/home/` (data, the PDFs, and the PDF.js bundle and worker);
- `web/package.json` (`pdfjs-dist`, pinned exactly);
- `tests/test_invoice_front_demo.py`;
- a browser test in `web/tests/`.

**Acceptance:**
- The drift test passes, and fails when the data is edited.
- Hovering a field lights its box, and the reverse.
- The page loads with no policy violation in the browser console.
- The tab's wording is distinct from the property flow's "invoice" category.
- Nothing in `api.py`, `db.py`, `main.ts` or migrations changes.

**Risks:** PDF.js needing something the policy forbids. That is found out here, and any policy
change stays on the front page's own headers.

### PR 4: service and sandbox (after sandbox PR 2)

**Delivers:**
- the migration: `documents.kind` and the payable table;
- `InvoiceWorkflow` and its activities;
- routes to send a payable sample and to act on an exception;
- readings and issued payloads in object storage;
- sample state as specified under "Samples in the beta";
- deletion and marker tests.

Approval ends at **approved**, with the payload issued. PR 6 adds delivery.

**Files:**
- `docket/invoices/{workflow,activities,samples}.py`;
- `docket/worker.py`, `docket/db.py`, `migrations/versions/`;
- `docket/api.py`, `docket/beta_samples.py`;
- `docs/operations.md`;
- tests.

**Acceptance:**
- A sample goes through the workflow and ends approved or held. The trail shows each control.
- The 20-sends test passes for every postable label.
- A worker killed in the middle of the checks resumes and decides once.
- Correct, approve and reject all work and are recorded. An approval with no reason gets 422.
- Cookie B cannot see or act on A's payables; the route-table test covers the new routes.
- Delete now removes the rows and objects, and the marker test passes.
- The property workflow's tests and its eval replay are unchanged.

**Risks:** this is the largest PR. If it grows past one review slice, the exception actions
split off into their own PR.

### PR 5: live document view

**Delivers:**
- the beta's "Vendor bills" tab, built from PR 3's components on live data;
- the exceptions queue and its actions;
- the review page's policy change, as PR 3 found it.

The styling stays plain; the `/impeccable` redesign comes later.

**Files:** `web/src/` (a new `payables.ts`), `docket/review_access.py` (the policy only), and
`web/tests/payables.spec.ts`.

**Acceptance (browser tests):**
- A held sample shows its reason in words.
- Correcting a field re-runs the checks.
- Text that looks like a script shows as text.
- The PDF comes from the server for samples only.
- The page loads with no policy violation.

### PR 6: ERP and delivery

**Delivers:**
- `docket/erp/`: the receiver route, the bills table and the duplicate refusal;
- the issued-events check;
- the Caddy block for the receiver path;
- delivery with retries, added behind a `workflow.patched` marker;
- the `/erp` view with its POs and Bills tables;
- the payload panel's delivery attempts;
- the "ERP is down" switch;
- `docs/webhooks.md`, with the tested example receiver;
- the contract test.

**Files:**
- `docket/erp/{receiver,models,views}.py`, `docket/invoices/deliver.py`;
- `migrations/versions/`, `docket/api.py`;
- `web/src/erp.ts`;
- `docs/webhooks.md`, the Caddy block in `README.md`;
- tests.

**Acceptance:**
- The contract test covers valid, replayed, stale, wrongly signed and not-issued deliveries.
  A body that is validly signed but altered, under an issued event id, gets 403 and writes
  nothing.
- With the ERP down, attempts fail and then one delivery lands, with one bill.
- A 4xx returns the invoice to the queue as `delivery_refused`.
- Open-to-bill drops by the billed quantity.
- A test fails if `docket/invoices` imports ERP tables.
- The example receiver verifies a real delivery.
- A workflow started before this PR replays without error.

**Risks:** retries holding a workflow open past the sandbox's life. Delivery stops when the
sandbox expires, and the sweep deletes the workflow as it does today.

### PR 7: model suggestions (after PR 2)

**Delivers:**
- the `invoice-fields-v1` prompt, as a new function in `docket/prompts.py`; existing prompts
  are not touched;
- the grounding check;
- a recording over the wild set, layout F and the corpus's `fields_missing` invoices;
- replay in CI;
- a report comparing rules only with rules plus model suggestions.

**How suggestions work:**
- There is one call per invoice that has a missing required field, and none otherwise.
- Each value the model gives must appear in the text, which gives it a box. Otherwise it is
  dropped.
- A model value becomes Checked only through one of the arithmetic or PO checks. Fields with
  no independent check, such as the invoice number and dates, stay Suggested. The invoice is
  then held, with the suggestions filled in for the person.

**Where it is measured (advisor C):** on the corpus it can change no outcome, by design. So
the report leads with the wild set and layout F:
- fields found that the rules missed;
- the share of held invoices whose suggestions were all correct ("a person confirms in one
  click");
- wrong suggestions;
- wrong postings, which must stay 0.

The result is published whatever it shows (Cristian's decision 2).

**Cost:** an invoice is about 1,000 to 3,000 input tokens, and the answer is at most 512
output tokens. That is at most $0.0003 + $0.00026, **under $0.0006 a call**, and $0 for
invoices the rules read fully. The recording pass is under $0.05. The wild set is made by us,
so it is recorded as synthetic corpus (`docket/llm/gateway.py:175`).

**Files:** `docket/invoices/suggest.py`, `docket/prompts.py` (new function only),
`evals/recordings/`, `evals/invoices/`, `verify.sh`, tests.

**Acceptance:**
- Wrong postings stay 0.
- A model value that is not in the text is dropped.
- A value with no independent check never lets an invoice post.
- The injection invoices change nothing.
- The existing prompts' replay keys are unchanged (the existing pin test and eval replay).

### PR 8: invoice uploads (after sandbox PR 2, live after sandbox PR 3)

**Delivers:**
- An upload on the "Vendor bills" tab starts `InvoiceWorkflow` through the contained parser.
- The parser's child process returns positioned runs, not just text.
- An upload is checked, but never posts. The page shows what it would have sent and why a real
  invoice is usually held as `vendor_unknown`: its vendor is not in the demo ERP.

**Files:** `docket/api.py`, the parser child from sandbox PR 2, `web/src/payables.ts`, tests.

**Acceptance:**
- Sandbox PR 2's checks U1 to U13 still pass.
- The child's output for a maximal 20-page invoice stays under its 1 MiB limit (measured).
- An upload naming a demo vendor and PO shows "would post", and no bill is written.

**Risks:** this changes the parser child's contract. The child's output size is measured
first.

**After these:** the dedicated `/impeccable` redesign PR, which settles how the front page
leads (decision 3), and then the video.

## Checks while building

- Builders run the tests for what they touched: `uv run pytest tests/invoices` and the touched
  modules, `./verify.sh --step eval` for PRs 1, 2 and 7, and `npm test` in `web/` for PRs 3,
  5, 6 and 8.
- The full suite runs at close.
- Generated data (corpus, recordings, reports) is checked by regenerating and replaying, not by
  model review. The wild set's labels are checked by Cristian.

## Open decisions for Cristian

The advisor agreed with all four.

1. **Scans: OCR now, or hold them for a person?** Recommendation: **hold them**
   (`no_text_layer`) and say so on the page.
2. **How sure Docket is: levels or percentages?** Recommendation: **levels** (Checked, Read,
   Suggested, Not found), each with its reason. A percentage would be invented.
3. **The front page after the redesign.** Recommendation: **vendor bills lead.** The property
   flow moves to a second tab, with distinct wording.
4. **Show the QuickBooks shape beside Docket's payload?** Recommendation: **no.** Describe the
   adapter's needs in `docs/webhooks.md` only.
