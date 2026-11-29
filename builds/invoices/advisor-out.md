## 1. SCOPE VERDICT

**Over-built** — the core is right (reader, controls, document view, ERP as destination), but nothing is visible until PR 5 behind a blocked dependency, several webhook pieces serve imagined integrators, and the one thing the ask needs is missing: evidence it reads a PDF its own generator didn't make.

## 2. ADVISORY

I ran two read-only spikes (in memory and in `$TMPDIR`); no repo file was changed.

**A. Add a "wild" reading set to PR 1. This is the main gap.**
- **What I measured:** on a reportlab invoice with a 30-row table and right-aligned numbers, pypdf's visitor returned exactly one run per `drawString`, at the exact origin, for 132 of 132 strings.
- **What it means:** on the corpus, boxes and table columns come out right by construction. The 95% box floor (`plan.md:327`) and the "measure first" risk (`plan.md:144-146`) test nothing.
- **A non-reportlab PDF behaves differently:** on one made by macOS Quartz, each whole line was one run, including all table columns. The x offset was in `cm`, not `tm`, and `font_size` was 1.0 with the real size (12) in the matrix.
- **Consequences for the reader:** "a run's box is origin, width and font size" and "columns are x ranges" (`plan.md:141-143`, `:151-152`) fail outside the generator. Subset fonts that keep widths under `/DescendantFonts` `/W` are not covered by the plan's `/Widths` or standard-14 route.
- **Change:**
  - Add 10–15 hand-labelled invoices from other producers (Chrome print of an HTML invoice, LibreOffice, Word, Quartz).
  - Report them separately, with zero wrong postings as the only floor.
  - Choose pypdf or pdfminer.six on this set, not on gold boxes.
  - Reword the headline: "160 invoices it had never seen" (`plan.md:334`) overstates it, because layouts A–E were seen and F is the same generator.
- **Risk removed:** a headline number that a technical reviewer discounts in ten seconds, and a reader that breaks on the first real file.

**B. Ship something visible as PR 3, not PR 5.**
- **How:** the front page is static (`web/public/home/`, built by `docket/front_demo.py` with a drift test). A recorded invoice playback there shows the PDF.js boxes, fields with levels, match table, decision and payload JSON.
- **Why it can go now:** it touches none of `api.py`, `db.py`, migrations or `main.ts`, so it does not wait on sandbox PR 2.
- **Risk removed:** the PDF.js risk is retired early. The front page's policy is `default-src 'self'` (`docket/api.py:509`), which should allow a same-origin worker. The review page's policy (`docket/review_access.py:100-103`) has no `worker-src` and no `'self'` in `script-src`, so it will need a change; find that out here, not in PR 5.

**C. Move the model PR to last and aim it at the wild set and layout F.**
- On the corpus it can change no outcome by design (`plan.md:164-167`).
- Its only new figure is over 6 `fields_missing` invoices per seed (`plan.md:311`), which is too few to report.
- I agree with decision 1 ("yes") only with that retargeting; otherwise cut it.

**D. Cut from the webhook.**
- **Sequence numbers** (`plan.md:240-241`, `:478`): one event type with independent bills, and the receiver ignores order.
- **The outbox table:** delivery is already a Temporal activity with retries (`plan.md:242`); record attempts in `events`. This also removes PR 4's "posted but delivers nowhere" state (`plan.md:434`).
- **The Vendors and Deliveries tabs:** POs and Bills carry the payoff, and the payload panel already shows attempts.
- **Keep:** signature, event-id idempotency, retries. The "ERP is down" switch is the first thing to drop if time is short.

**E. Close a write path before PR 4's security review.**
- The page shows the sandbox signing key (`plan.md:247-249`), and Caddy proxies every path to the API (`README.md:254-259`).
- A visitor can therefore sign and POST arbitrary text into `bills` rows, which breaks "Postgres holds no visitor text" (`plan.md:354-357`).
- **Fix:** block the receiver path at Caddy, or have the receiver accept only event ids Docket issued for a sample.

**F. Specify sample state. The plan is silent on it.**
- Samples are generated fresh on each send (`docket/api.py:444-445`), up to 20 an hour.
- Open-to-bill and duplicate checks depend on the sandbox's own bills (`plan.md:117-118`, `:187`).
- So the third "Matches its PO" may be held for quantity, and the label lies.
- **Fix:** the sample picks a PO line with open quantity in this sandbox, and a test sends the clean sample 20 times and sees 20 postings. Also state that the eval runs each invoice against the shipped state alone.

**G. Controls: cut two; the count is not the cost.**
- **Credit notes (#14):** they add negative amounts, a second bill kind, original-bill references and two case types across the reader, payload and ERP.
- **Tax recompute (#12):** a per-vendor tax rate is not how sales tax works, and control 2 already checks that tax adds up.
- Keep the rest, and keep 2×160; the corpus is cheap once the generator exists.

**H. Defer PR 7 (invoice uploads) past the video.**
- Uploads stay off until sandbox PR 3 is deployed (sandbox plan, decision 3).
- Every real invoice ends as `vendor_unknown` (`plan.md:357`).
- It changes the contained parser's contract.
- It exposes the reader exactly where it is unmeasured (item A).

**I. Verify or delete two ERP claims.**
- "As NetSuite and QuickBooks do" (`plan.md:221-222`): I believe both warn on duplicate numbers by preference rather than refuse, but I have not verified it.
- The adapter calls the plan itself marks unverified (`plan.md:261-264`).

**Decisions 2–5:** agree with all four (hold scans, levels not percentages, invoices lead at the redesign, no QuickBooks preview). One thing for the redesign: `invoice` is already a property-flow category (`config/categories.yaml:9`), so the two tabs need distinct wording.

**Resulting order:**
1. Corpus, reader and wild set.
2. Controls and outcome eval.
3. Front-page playback (first visible, unblocked).
4. Service and sandbox, after sandbox PR 2.
5. Live view.
6. ERP and delivery.
7. Optional: model suggestions.
8. Deferred: uploads.

## 3. QUESTIONS

1. **Must a visitor be able to upload their own invoice before the video?** Recommended: no. Ship samples and the playback, and revisit uploads once the wild set shows what the reader does on foreign PDFs.
2. **Is the audience you most want to convince hiring for AI work or for backend and reliability work?** Recommended: treat it as AI-leaning. Keep the model PR, last, measured on the wild set, and publish the result even if it adds nothing. If it is backend-leaning, cut the PR.
3. **For the wild set, will you commit third-party sample invoices, or only ones you make with other tools?** Recommended: only self-made, from three or four producers. There is no licence question and no real company's data in a public repo.
4. **Is there a date for the video?** Recommended: set one, and make the cut line explicit. The "ERP is down" switch and the model PR go first, in that order.
