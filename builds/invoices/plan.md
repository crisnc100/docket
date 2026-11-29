# Docket for invoices: plan (rev 1, 2026-11-28, draft for Cristian)

Built on main da95603 (sandbox PR 1 merged). Sandbox PRs 2 (uploads) and 3 (your own units)
are planned in `docket-sandbox/builds/sandbox/plan.md` (rev 5) and are not repeated here.

## Goal

Show that Docket reads an invoice correctly and puts it where a business keeps it. A visitor
sends an invoice and sees three things:

1. **What it read, on the page itself.** The PDF beside the fields it read (vendor, invoice
   number, PO number, dates, line items, tax, shipping, total). Each value is boxed where it
   was found and carries how sure Docket is, with the reason.
2. **Where it went.** A small built-in ERP with vendors, purchase orders and bills. A good
   invoice lands there as a bill, matched to its PO and to what was received. A bad one stops
   in an exceptions queue with the reason in plain words. Beside it is the exact signed JSON
   Docket sent, which a real system (NetSuite, QuickBooks, a CRM, an internal tool) would
   receive.
3. **Plain numbers.** A replayable eval that leads with "posted N of M invoices by itself,
   all correctly, and sent the rest to a person with the reason instead of guessing".

The rules decide and the model only suggests (v0.2). That holds here: no invoice posts on a
value only the model read.

## Checked while planning (2026-11-28, by running or reading it)

| Claim | Evidence |
| --- | --- |
| The corpus PDFs have a text layer; no OCR is needed for them | `docket/corpus.py:52-72` draws text with reportlab `drawString`; pypdf reads `corpus/seed-11/doc-0001-clean.pdf` as text |
| pypdf gives each text run's page position | `page.extract_text(visitor_text=...)` on doc-0001 returned `(40.0, 708.0, 'Address: 1510 Birch Street Apt 16')`; mediabox 612 × 792 |
| pypdf does not give run widths directly | The visitor gets the text matrix and font size, not a width. Widths must come from the font's metrics (see Extraction) |
| The sweep and Delete now find workflows by id | `doc-<document_id>` (`docket/ingress.py:33`, `docket/sweep.py:210-242`, `:491`) |
| Postgres holds no visitor document text in beta | Sandbox plan rev 5, "What is kept where" |
| The review page shows the PDF in an `iframe` | `web/src/main.ts:329-332`; no PDF.js today |
| The inbound webhook signs `timestamp.body` with HMAC-SHA256 | `docket/webhook.py:75-88` |
| Haiku 5.5 price | $0.10 input / $0.50 output per million tokens (`config/model_prices.yaml`) |

## What a visitor sees, step by step

1. On the beta, an **Invoices** tab beside today's property demo. Its samples have plain
   labels: "Matches its PO", "Price 4% over the PO", "Billed for more than arrived", "Same
   invoice sent twice", "Bank details changed", "Credit note", "Scanned paper invoice",
   "Vendor's name spelled differently", "Two pages of line items", "In euros".
2. They send one. The steps tick by: read, vendor found, PO matched, checks, then **Posted**
   or **Needs a person**.
3. **The document view.** The PDF on the left, rendered with PDF.js, with a box on every value
   read. The fields on the right; hovering one lights its box, and the reverse. Each field
   shows a level:
   - **Checked:** read at a known label and confirmed by something independent (the lines add
     up to the total; the PO exists for this vendor; the tax id is on the vendor record).
   - **Read:** read at a known label; nothing independent confirms it (invoice number, dates).
   - **Suggested:** from the model, or from a pattern with no label. Never enough to post.
   - **Not found.**

   Levels, not percentages: a "93%" would be invented, and the reason is what a clerk acts on.
4. **The match.** A table of invoice line, PO line and received quantity, with each check,
   its tolerance and its result ("unit price $10.40 vs PO $10.00: 4.0%, limit 2%").
5. **If posted:** "Sent to the ERP". The payload panel shows the headers and body exactly as
   signed, the delivery attempts, and the sandbox's signing key, so anyone can check the
   signature with the one-line `openssl` command shown. "Open in the ERP" shows the bill and
   the PO's billed quantity going up.
6. **If held:** it waits in the exceptions queue with the reason. A person can correct a
   field (the checks run again), approve anyway with a written reason, or reject it back to
   the vendor. Every action goes into the trail.
7. **The numbers** from the held-out eval, in a sentence and a small table.
8. **Delete now** works as today and also removes the invoice rows, ERP bills and deliveries.

## What an engineer can verify

- `uv run docket invoice read <pdf>` prints each field, its level, its page box and the rule
  that read it, with no services and no key.
- `uv run docket invoice check <pdf>` adds vendor, PO match, every control and the decision.
- `uv run docket invoice eval --seed 23 --mode replay` rebuilds the committed report.
- The ERP is a separate package that only learns of a bill through the signed webhook. A
  test fails if Docket's side writes ERP tables directly.
- A contract test posts the documented payload to the in-repo receiver: valid, replayed,
  stale, re-signed with the wrong key, and duplicate.
- `docs/webhooks.md` has a 20-line receiver in plain Python that verifies a delivery; a test
  runs it against a real delivery.

## Scope cuts

| Out | Why |
| --- | --- |
| OCR and vision for scans | A scan with no text layer is held "scanned: no text to read" and goes to a person. OCR adds a heavy dependency, CPU on the beta host and a new parser to contain for uploads. Decision 2 |
| Payments, remittance, payment runs | The ERP pays. Docket's job ends when the bill is posted |
| Real NetSuite or QuickBooks calls | They need OAuth accounts and per-company id mappings. The plan says what an adapter needs; nothing is sent outside |
| Visitor-set webhook URLs | Server-side request forgery from a public demo. The beta delivers only to the in-repo receiver |
| Separation of duties, approval chains, roles | One reviewer approves everything. Real approval chains depend on the business |
| FX conversion | An invoice in a currency other than its PO's is held, not converted |
| Accruals, GL coding of non-PO spend, cost centres | Non-PO invoices are held for a budget owner. Coding is the ERP's job |
| Auto-detecting property paperwork versus invoices | The visitor picks the tab. Mixing the two flows adds a classifier for no visible gain |
| Changing the property flow, its evals or prompts | Frozen. Invoices are a second flow beside it |
| Creating vendors or POs from an invoice | Like units today, Docket never creates master data from document text |
| Uploads in these PRs | Sandbox PR 2 owns uploads. PR 7 here only routes an upload to the invoice flow |

## Domain model

Two sides with one boundary, the way a real integration works.

**The ERP (`docket/erp/`), the destination system.** It owns master data and the ledger.

- **Vendors** (shipped, read-only, `config/erp/vendors.csv`): ERP id, legal name, aliases,
  tax id (EIN or VAT), remit-to address, currency, payment terms, tax rate, date and number
  locale, bank account (last 4 shown). 12 vendors, 2 in EUR.
- **Purchase orders** (shipped, `config/erp/purchase_orders.json`): number, vendor, currency,
  status (open or closed), lines (line number, SKU, description, quantity, unit price), and an
  optional freight line. About 40.
- **Receipts** (shipped): PO line, quantity received, date. Some POs are partly received.
- **Bill history** (shipped): about 30 bills posted before the demo, so a duplicate or a credit
  note can refer to one in a fresh sandbox.
- **Bills** (sandbox rows, written only by the receiver): vendor, invoice number, dates,
  currency, lines with their PO line, amounts, kind (bill or vendor credit), approvals, and the
  delivery's event id.
- **Deliveries** (sandbox rows): every webhook call received, its verdict and its event id.

A PO line's **open to bill** quantity is received minus billed (shipped history plus this
sandbox's bills).

**Docket (`docket/invoices/`).** It reads, checks and decides.

- **Invoice reading** (one JSON object per document in object storage, see "Fits the beta"):
  each field's value, level, rule, page and box; line items with the same.
- **Match result:** vendor and the signals that found it; PO; per line the PO line,
  quantities, prices, variances and verdicts; header checks.
- **Exceptions queue:** documents held with a reason code from a fixed list, the facts behind
  it, and the actions taken. Postgres holds the status and reason code only.
- **Outbox:** one row per event to deliver: event id, sequence number, payload's object key,
  attempts, last result.
- **Audit trail:** today's `events` table, one row per step with its inputs and outcome.

Docket reads the ERP through one interface, `ErpLookup` (find vendor, get PO, open-to-bill
quantities, bill history), and writes to it only through the webhook. A real adapter would
implement the same interface against NetSuite or QuickBooks.

## Extraction

**The rules read every field.** A reader per known layout family would be overfitting, so
there is one reader that works from positions:

- **Text runs with boxes.** pypdf's visitor gives each run's origin, font and size. Width
  comes from the font's widths (the `/Widths` array, or the standard-14 metrics for fonts
  like Helvetica). A run's box is origin, width and font size; a value's box is the slice of
  its run. **PR 1 measures this first** against the generator's gold boxes. If fewer than 95%
  of values land within the gold box (overlap at least half), the fallback is pdfminer.six's
  per-character boxes, a new dependency, and the builder stops to report before adding it.
- **Header fields** are found by label: a list of label words per field ("Invoice No.",
  "Invoice #", "Inv. Number", "Bill No."; "PO", "P.O. Number", "Your order"; "Due", "Payment
  due"), with the value to the right of or below the label. A value found by pattern alone
  (a date anywhere) is Suggested.
- **Line items** come from a table found by its header row (Qty, Description, Unit price,
  Amount, in any order). Columns are x ranges; rows are y bands; a description wrapped over
  two lines joins its row. Tables continue across pages ("continued" headers are skipped).
- **Numbers and dates** are read in the vendor's locale once the vendor is known ("1.234,56"
  and "28.11.2026" for a EUR vendor). Before that, an ambiguous date stays unresolved.
- **The vendor** is found from the tax id, the name in the header, and the remit-to address,
  matched to the vendor list (see Matching).
- **Checks that raise a field to Checked:** line quantity × unit price = amount (to the cent);
  lines add up to the subtotal; subtotal + tax + shipping = total; the PO number exists for
  this vendor; the tax id is on the vendor's record.

**The model (PR 3, decision 1) suggests only what the rules did not find.** One call per
invoice with a missing required field, never otherwise. It answers with field values; each
value must appear in the text, which gives it a box, or it is dropped. A model value can
become Checked only through one of the arithmetic or PO checks above. Fields with no
independent check (invoice number, dates) stay Suggested, so the invoice is held, with the
suggestions pre-filled for the person.

- **Prompt:** new, `invoice-fields-v1`, structured output. Existing prompts are not touched.
- **Cost:** an invoice is about 1,000 to 3,000 input tokens and the answer at most 512 output
  tokens: at most $0.0003 + $0.00026 = **under $0.0006 a call**, and $0 for invoices the rules
  read fully. The recording pass over both seeds is under $0.05.

**Scans:** a page with no text layer (fewer than 20 characters) is held `no_text_layer`.

## Matching and controls

Checks run in a fixed order; the first failure is the reason shown, and every failure is
listed. Amounts are `Decimal`, rounded to the cent half-up.

| # | Control | Rule | Reason code when it fails |
| --- | --- | --- | --- |
| 1 | Readable | A text layer and every required field at least Read | `no_text_layer`, `fields_missing` |
| 2 | Arithmetic | Each line qty × price = amount; lines = subtotal; subtotal + tax + shipping = total; each to $0.01 | `totals_dont_add_up` |
| 3 | Vendor | Two of: tax id exact; name (normalized, aliases, close spelling at 0.90 or above); remit-to address. Same two-signal idea as v0.2. One signal or two vendors named: held | `vendor_unknown`, `vendor_uncertain` |
| 4 | Bank details | A bank account printed on the invoice that differs from the vendor record: always held. This is the common invoice-fraud pattern | `bank_details_changed` |
| 5 | Duplicate | Same vendor and same invoice number after normalizing (case, spaces, dashes, leading zeros), in history or this sandbox: held | `duplicate` |
| 6 | Possible duplicate | Same vendor, same total, invoice dates within 14 days, different number | `possible_duplicate` |
| 7 | PO | A PO number is read, it belongs to this vendor, and it is open. No PO: held for a budget owner | `no_po`, `po_unknown`, `po_other_vendor`, `po_closed` |
| 8 | Currency | Invoice currency equals the PO's | `currency_mismatch` |
| 9 | Line match | Each invoice line maps to one PO line by SKU, else by description (0.85 or above) at the same unit price | `line_not_on_po` |
| 10 | Price (two-way) | Unit price within 2% of the PO price **and** the line's extra cost at most $50 | `price_variance` |
| 11 | Quantity (three-way) | Quantity at most open to bill (received minus billed). No tolerance on counted goods | `qty_exceeds_received` |
| 12 | Tax | Tax within $0.02 of the vendor's rate × taxable subtotal | `tax_mismatch` |
| 13 | Shipping | Up to the PO's freight line; with none, up to $25 | `unplanned_freight` |
| 14 | Credit note | "Credit note" or "credit memo" title, or a negative total. It names an original bill that exists, and is at most that bill's amount | `credit_without_original`, `credit_exceeds_original` |
| 15 | Dates | Invoice date not in the future and not over a year old. A missing due date is set from the vendor's terms | `date_out_of_range` |
| 16 | Approval | A total of $10,000 or more needs a person even when every check passes | `needs_approval` |

The tolerances live in `config/invoice_controls.json`, with a test that fails if a value
changes without the eval report being rebuilt. They are business policy, not tuned to the
corpus.

**A person's actions:**
- **Correct a field:** the checks run again from the corrected value; the trail keeps both.
- **Approve anyway:** a reason is required. Controls 4 and 5 (bank details, duplicate) also
  need the reason to say what was verified; the page asks for it in plain words.
- **Reject:** with a reason, and nothing posts.

## The destination

### The in-repo ERP view (`/erp`)

Three tabs and a log, each one plain table:
- **Vendors:** name, tax id, terms, currency, bank account (last 4).
- **Purchase orders:** each line ordered, received, billed and open to bill.
- **Bills:** posted bills, each linking to its source document, its match and who approved it
  (the rules, or a person with the reason).
- **Deliveries:** every webhook call received, its verdict, its event id.

The ERP learns of a bill only from a delivery it accepted. It refuses a bill whose vendor and
invoice number it already holds, as NetSuite and QuickBooks do.

### The webhook contract (`docs/webhooks.md`)

- **One event type**, `bill.posted`, schema `docket.bill.v1`. A credit note is a bill of kind
  `vendor_credit` with negative amounts. Held invoices stay in Docket: an ERP gets only what is
  approved.
- **Body:** event id, sequence, occurred time; document id; vendor (ERP id, and the name as
  read); invoice number; invoice and due dates (ISO 8601); currency (ISO 4217); PO (ERP id and
  number); lines (PO line, SKU, description, quantity, unit price, amount, all decimal
  strings); subtotal, tax, shipping, total; approvals (rules or person, with the reason);
  evidence (each field's page and box, so the ERP can link back).
- **Headers:** `Docket-Event-Id`, `Docket-Event-Type`, `Docket-Timestamp`, `Docket-Sequence`,
  and `Docket-Signature: sha256=<hex>`, the HMAC-SHA256 of `timestamp.body`. That is the scheme
  the inbound webhook already checks (`docket/webhook.py:75`), reused rather than invented.
- **Idempotency:** the event id is fixed per document and approval, so a retry carries the same
  id. The receiver stores ids under a unique key; a repeat answers 200 with
  `"duplicate": true` and writes nothing.
- **Order:** the sequence rises by one per sandbox. A receiver that needs order holds a gap;
  ours records it.
- **Retries:** delivery is an activity in the invoice's own workflow. 2xx or a duplicate means
  delivered. A timeout, a connection error or a 5xx retries with backoff (1 s doubling, 8 tries,
  about 4 minutes in the demo; a real deployment would allow a day). A 4xx other than 409 does
  not retry: the invoice goes back to the exceptions queue as `delivery_refused` with the
  receiver's reason.
- **Keys:** locally, `DOCKET_ERP_WEBHOOK_SECRET`. In beta, each sandbox's key is an HMAC of the
  sandbox id under a server secret, shown on the page so a visitor can verify a signature.
  The key signs only that sandbox's demo traffic.
- **Showing retries (small, in PR 6):** an "ERP is down for 30 seconds" switch in the sandbox
  makes the receiver answer 503, so the page shows attempts failing and then delivering once,
  with one bill.

### What a real NetSuite or QuickBooks adapter needs later

Not built; written in `docs/webhooks.md` so the gap is honest.
- **Auth:** OAuth 2.0 per company (QuickBooks Online; NetSuite also offers token-based auth),
  with token refresh and storage.
- **Id mapping:** Docket vendor and PO ids to the ERP's internal ids; items or expense
  accounts; tax codes; subsidiaries or locations.
- **The calls (unverified, check the vendors' docs when building):** QuickBooks Online creates
  a Bill with a `VendorRef`, item lines and a link to the PO, and takes a `requestid` for
  idempotent retries. NetSuite turns a PO into a vendor bill (a record transform), so receipts
  and billed quantities stay linked.
- **Errors back into the queue:** an ERP refusal (closed period, inactive vendor) becomes
  `delivery_refused` with its text.
- **Limits:** both throttle; the adapter queues and spaces calls.

An adapter is then a receiver for this payload, or an `ErpLookup` plus a delivery activity.
Decision 5 asks whether to also show the QuickBooks shape.

## Synthetic invoice corpus and eval

**The generator** (`docket/invoices/corpus.py`) writes PDFs with reportlab
(`invariant=1`, as today), with gold labels: every field's value and its box, the expected
outcome and reason, the vendor and the PO. Committed with digests, as `corpus/seed-*` is today.

- **Seeds:** 21 to build against; 23 held out. 160 invoices each.
- **Layouts:** five families (A to E): label positions left or right, header block top or side,
  table column order, label wording, one or two pages. Seed 23 also puts 20 of its postable
  invoices in a **sixth family, F, never seen while building**, reported on its own. That is
  the honest test of whether the reader generalizes rather than fits the five.
- **The mix,** per seed:

| Case | Count | Expected |
| --- | --- | --- |
| Clean, matches its PO | 24 | posted |
| Price within 2% | 8 | posted |
| Partial delivery, billed for what arrived | 8 | posted |
| Two or three pages of lines | 10 | posted |
| Tax and shipping, both allowed | 8 | posted |
| Vendor name spelled differently, tax id present | 8 | posted |
| Credit note against a posted bill | 5 | posted (vendor credit) |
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
| Credit note with no original | 3 | `credit_without_original` |
| Invoice currency differs from the PO | 4 | `currency_mismatch` |
| Totals that do not add up | 4 | `totals_dont_add_up` |
| $10,000 or more | 4 | `needs_approval` |
| Bank details changed | 4 | `bank_details_changed` |
| Scanned, no text layer | 4 | `no_text_layer` |
| Labels the reader does not know | 6 | `fields_missing` |

80 postable and 80 held. The mix is deliberately harder than a real AP inbox, so the share
posted is not a forecast for real mail; the README says so.

**Metrics and floors.** Written here before any run. Measured on seed 23, layouts A to E; F is
reported with the same measures and only the first floor.

| Measure | Floor |
| --- | --- |
| Wrong postings (posted when it should be held, or posted with a wrong vendor, PO, invoice number, line or total) | **0**, all 160, F included |
| Postable invoices posted by themselves | at least 90% of those in A to E |
| Held invoices with the right first reason | at least 95% |
| Every duplicate, bank change, currency mismatch and scan held | 100% |
| Header fields exactly right, per field, text-layer invoices | at least 98% |
| Line items exactly right (all four columns) | at least 97% |
| Values boxed where they are (overlap with the gold box at least half) | at least 95% |
| Model cost (PR 3) | mean under $0.001 an invoice; worst case stated |

With PR 3, the report adds rules-only versus with model, and the share of `fields_missing`
invoices whose suggestions were all correct ("a person confirms in one click"). Every rate
has its 95% Wilson interval, as the current report does.

**The headline, in plain words** (the figures here are placeholders until the run): "Of 160 invoices it had never seen,
Docket posted 74 by itself, every one correctly. It sent the other 86 to a person, each with
the reason, rather than guess." Then one line on layout F.

**Replay.** Rules-only runs need no recordings. PR 3's answers are recorded once on both seeds
and replayed in CI; `./verify.sh --step eval` gains the invoice replay. Reports go in
`evals/invoices/`; nothing under `evals/reports/` or `corpus/seed-*` changes.

## Fits the beta

- **Sandbox:** invoice documents are `documents` rows with a new `kind` column (`property` by
  default), so a sandbox, its cookie, its queue and its lock apply unchanged. The workflow id
  stays `doc-<document_id>`, so the sweep and Delete now find it with no change
  (`docket/sweep.py:242`, `:491`).
- **A new workflow type, not a change to the old one.** `InvoiceWorkflow` sits beside
  `FileDocumentWorkflow`, which is untouched, so ADR 002's patch rules are not triggered.
- **What is kept where.** The sandbox plan keeps document text out of Postgres. Here:
  - the reading (values, boxes, match detail) and each outbox payload are JSON objects under
    `sbx/<sandbox>/`, wiped on disk with the rest;
  - Postgres holds statuses, reason codes, ERP ids, sequence numbers and amounts;
  - ERP bills, which hold an invoice number, are written only for **server-made samples**. An
    upload is read and checked against the demo ERP but never posts in beta: the page shows
    "would post" with the payload it would send, built on the fly and not stored. A real
    invoice cannot match a demo PO anyway.
  - **Before PR 4 is built,** this split goes to `/advisor mythos` (a security design call on
    a no-login demo).
- **Temporal:** positioned runs can pass 2 MB on long invoices, so the workflow passes object
  keys, not the reading.
- **Deletion:** the new tables cascade from `sandboxes` and `documents`. Sandbox PR 1's marker
  test is extended to the reading, the outbox payload, bills and deliveries.
- **Caps:** invoice samples count toward today's sample caps (20 an hour per address, 300 a
  day). Model fallback calls reserve against the shared $1 a day like any other call, with the
  per-invoice ceiling computed by `document_ceiling`'s method.
- **No outbound calls.** Deliveries go to the in-repo receiver only; a delivery URL is a setting,
  never visitor input.
- **Uploads:** after sandbox PR 2, an upload on the Invoices tab runs `InvoiceWorkflow` through
  the contained parser. The child then returns positioned runs, not just text; its 1 MiB
  output limit is re-measured for 20 pages (PR 7).

## PR split: 7 PRs

Each leaves main working when merged alone, and each is one review slice. PRs 1 to 3 add a new
package, config, corpus, evals and a CLI group; they touch none of the files sandbox PR 2
touches, so they can be built now. PRs 4 to 7 share `api.py`, `db.py`, `sweep.py`,
migrations and `main.ts` with the sandbox PRs and wait until sandbox PR 2 is merged.
Migration heads: whichever lands second sets its `down_revision` to main's head after merging
main in.

### PR 1: invoice corpus and reading

- **Delivers:** the ERP seed data, the generator (both seeds, committed with digests and
  labels), the positioned reader with field levels, `docket invoice read`, and a field-only
  eval with its committed report.
- **Files:** `docket/invoices/{__init__,corpus,reader,layouts}.py`, `docket/invoice_cli.py`
  (one `add_typer` line in `docket/cli.py`), `config/erp/*`, `corpus/invoices/seed-{21,23}/`,
  `evals/invoices/`, tests.
- **Acceptance:**
  - Regenerating both seeds reproduces the committed digests.
  - On seed 23: header fields at least 98%, lines at least 97%, boxes at least 95% (A to E).
  - A scan has no fields and says why; a EUR invoice reads "1.234,56" as 1234.56.
  - `docket invoice read` needs no services.
- **Risks:** box widths from pypdf (measured first; pdfminer.six fallback with a stop);
  overfitting the reader to the generator (layout F is the check).

### PR 2: matching and controls

- **Delivers:** `ErpLookup` over the shipped data, the vendor rule, the 16 controls,
  `config/invoice_controls.json`, `docket invoice check`, the outcome eval with the headline,
  a README section and an ADR (next free number at merge).
- **Files:** `docket/invoices/{match,controls,lookup,evaluate}.py`, `docket/erp/seed.py`,
  config, `evals/invoices/`, `README.md`, `docs/adr/`, tests.
- **Acceptance:**
  - Every floor in the metrics table met on seed 23.
  - A test per control at its edge: price at exactly 2% and $50 passes, one cent more fails;
    quantity equal to open to bill passes, one more fails.
  - Invoice number normalization finds `INV-001042` = `inv 1042`.
  - Changing a tolerance without rebuilding the report fails a test.
- **Risks:** the corpus testing what the rules were written for. Each control gets one
  hand-written PDF outside the generator, built in the test.

### PR 3: model suggestions for missing fields (decision 1)

- **Delivers:** the `invoice-fields-v1` prompt, the grounding check, a recording over both seeds,
  replay in CI, and the report comparing rules only and with the model.
- **Files:** `docket/invoices/suggest.py`, `docket/prompts.py` (a new function only),
  `evals/recordings/`, `evals/invoices/`, `verify.sh`, tests.
- **Acceptance:**
  - Wrong postings stay 0.
  - A model value not in the text is dropped.
  - A model value with no independent check never lets an invoice post.
  - The injection invoices change nothing.
  - The replay keys of the existing prompts are unchanged (the existing pin and eval replay).
- **Risks:** low value if the rules read nearly everything. The report says so plainly if the
  model adds nothing.

### PR 4: invoices in the service and the sandbox

- **Delivers:** the migration (`documents.kind`, invoice status and outbox tables), the
  `InvoiceWorkflow` and its activities, routes to send an invoice sample and to act on an
  exception, the readings in object storage, deletion and marker tests, and invoice samples in
  the beta. Posting writes the outbox row and the signed payload; nothing delivers yet.
- **Files:** `docket/invoices/{workflow,activities}.py`, `docket/worker.py`, `docket/db.py`,
  `migrations/versions/`, `docket/api.py`, `docket/beta_samples.py`, `docket/sweep.py` (only
  if a new store needs it), `docs/operations.md`, tests.
- **Acceptance:**
  - A sample goes through the workflow to posted or held, and the trail shows each control.
  - A worker killed mid-check resumes and posts once.
  - Correct, approve and reject work and are recorded; an approval with no reason gets 422.
  - Cookie B cannot see or act on A's invoices (the route-table test covers the new routes).
  - Delete now removes the rows and objects; the marker test passes.
  - The property workflow's tests and eval replay are unchanged.
- **Risks:** the largest PR. If it grows past one review slice, the exception actions split off.

### PR 5: the document view

- **Delivers:** the Invoices tab, PDF.js with value boxes, fields with levels, the match
  table, the exceptions queue and actions, and the payload panel (headers, body, signature,
  verify command). Plain styling; the `/impeccable` redesign comes later.
- **Files:** `web/src/` (new `invoice.ts`), `web/package.json` (`pdfjs-dist` pinned exactly),
  `web/tests/invoice.spec.ts`.
- **Acceptance (browser tests):**
  - Hovering a field lights its box, and the reverse.
  - A held sample shows its reason in words.
  - Correcting a field re-runs the checks.
  - Script-like text in a value shows as text.
  - In beta, the PDF comes from the server only for samples, and from the tab's own copy for
    uploads (sandbox PR 2's rule).
- **Risks:** PDF.js size and its worker under the beta's content policy; checked in the first
  commit.

### PR 6: the ERP and the webhook

- **Delivers:** `docket/erp/` (receiver route, bills and deliveries tables, the duplicate
  refusal), delivery with retries in the workflow, the `/erp` view, the "ERP is down" switch,
  `docs/webhooks.md` with the tested example receiver, and the contract test.
- **Files:** `docket/erp/{receiver,models,views}.py`, `docket/invoices/deliver.py`,
  `migrations/versions/`, `docket/api.py`, `web/src/erp.ts`, `docs/webhooks.md`, tests.
- **Acceptance:**
  - The contract test covers valid, replayed, stale, wrongly signed and duplicate deliveries.
  - With the ERP down, attempts fail and then deliver once, with one bill.
  - A 4xx returns the invoice to the queue as `delivery_refused`.
  - The open-to-bill quantity drops by the billed amount.
  - A test fails if `docket/invoices` imports ERP tables.
  - The example receiver verifies a real delivery.
  - Sequence numbers rise by one per sandbox.
- **Risks:** retries holding a workflow open past the sandbox's life. Delivery stops at the
  sandbox's expiry, and the sweep deletes it as today.

### PR 7: uploads to the invoice flow (after sandbox PR 2)

- **Delivers:** an upload on the Invoices tab starts `InvoiceWorkflow`. The contained child
  returns positioned runs, and an upload is checked but never posts ("would post").
- **Files:** `docket/api.py`, the child from sandbox PR 2, `web/src/invoice.ts`, tests.
- **Acceptance:**
  - Sandbox PR 2's U1 to U13 still pass.
  - The child's output for a maximal 20-page invoice is under its 1 MiB limit (measured).
  - An upload naming a demo vendor and PO shows "would post" and writes no bill.
- **Risks:** the child's output growth (measured first).

**After these:** the dedicated `/impeccable` redesign PR, which also decides how the front page
leads (decision 4), then the video.

## Checks while building

- **Builders run the tests for what they touched:** `uv run pytest tests/invoices` and the
  touched modules, `./verify.sh --step eval` for PRs 1 to 3, and `npm test` in `web/` for
  PRs 5 to 7.
- **The full suite runs at close.**
- **Generated data** (corpus, recordings, reports) is checked by regeneration and replay, not
  by model review.

## Open decisions for Cristian

1. **Does the model have a part in reading invoices?** Recommendation: **yes, as PR 3, after
   the rules.** It only suggests fields the rules missed, grounded in the text, and never
   posts on its own. Cost is under $0.0006 an invoice. It is the first thing to cut if time is
   short, and the report says plainly if it adds nothing.
2. **Scans: OCR now, or hold them for a person?** Recommendation: **hold them**
   (`no_text_layer`) and say so on the page. OCR is a separate goal with its own parser
   containment for uploads.
3. **How sure it is: levels or percentages?** Recommendation: **levels** (Checked, Read,
   Suggested, Not found) with the reason. A percentage would be invented; the reason is what a
   clerk acts on.
4. **The front page after the redesign.** Recommendation: **invoices lead.** The property flow
   stays in the repo, the review page and its frozen evals, and moves to a second tab. AP is
   the problem a business owner recognizes in seconds.
5. **Show the QuickBooks shape beside Docket's payload?** Recommendation: **no, not now.**
   Describe the adapter in `docs/webhooks.md` instead. A mapping we cannot test against
   QuickBooks would be a shape we only claim is right.
