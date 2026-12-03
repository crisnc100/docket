# Brief: Docket sandbox PR 3, your own units

Worktree: /Users/cortega/Documents/Projects/docket/docket-sandbox-units, branch `sandbox-units`, off main 605ff5e.

## Goal

A visitor who uploads their own lease can enter 1 to 10 of their own units (address and up to 3 tenant names each) and see Docket match and file the lease against *their* units, privately, with unit text never entering Temporal or logs and a prompt-injected unit or document unable to file or pick outside the shortlist. This is sandbox plan PR 3; its section "PR 3: your own units" in `builds/sandbox/plan.md` (about line 348), including "The unit prompt" and the acceptance table R1–R12, is the contract. In short:

- `PUT /sandbox/units` (1–10 units; fixed 422 for 11 units, too-long fields, NUL, control characters, bad UTF-8; NFC first, lengths counted after); server-assigned ids `UNIT-9001`–`UNIT-9010`; building code `YOURS-` + 8 hex from the sandbox id;
- units stored in S3 as `sbx/<sandbox>/units-<revision>.json`, `units_revision` bumped on each save and part of an upload's identity, so re-uploading after a change reads again ("Read again with your units");
- one loader for shortlist and choose, reading the document's own sandbox and revision, uncached, failing closed (non-retryable, fixed message, `from None`, never quoting input);
- the file activity builds the filing key from the sandbox, building code and chosen id (the shipped-list lookup raises `StopIteration` today, `docket/activities.py:251-253`);
- the frozen `v1` choose prompt is untouched and its replay key pinned by a test (value in the plan); the new `choose_units_request` variant, prompt version `units-v1`, `ensure_ascii=False`, shortlisted units only, never recorded or replayed;
- the price ceiling covers the worse prompt with all 10 maximal units ($0.0164 per document), proved by R11;
- the form beside the upload button, rendered with `textContent`, units kept in `sessionStorage` (never `localStorage`), re-sent to a new sandbox on "Start fresh", gone on tab close or "Delete now"; the countdown line gains "your units stay in this tab"; the units notice per the plan's "Privacy copy".

## Read first

- `builds/sandbox/plan.md` in full, especially "Data model", "Routes and ownership", "Deletion", "PR 3", "Limits and switches", "Privacy copy, verified", "Tests that change", "Bounce map" and "Delta map" (the security deltas; `builds/sandbox/delta-mythos.md` if present).
- `builds/sandbox/measure.md` and ADR 012 for the upload path PR 2 built; uploads stay behind the `uploads` switch, which is off on the beta.
- `docs/operations.md` "Hosted beta mode".
- **Another builder is working in parallel** on invoice PR 4 in a separate worktree, also off 605ff5e. It adds `documents.kind`, a payable table, `InvoiceWorkflow`, routes and sample state, touching `docket/api.py`, `docket/db.py`, `docket/worker.py`, `docket/beta_samples.py`, migrations and `docs/operations.md`. Keep your edits to those shared files small and additive; don't refactor or reorder shared code, so the later merge stays simple.
- **Migration head:** main's head is `b9d4f2a6c8e1`. Set your `down_revision` to it; whichever branch merges second fixes its own later.
- Security tests here need hostile inputs (injection strings, four-byte and control characters). Build them as plain test data with a clear defensive purpose.
- The CI gate runs `./verify.sh` steps: lint, secrets, eval, web, and the Postgres/Temporal/SeaweedFS suites (`.github/workflows/verify.yml`).

## Off limits

- `choose_request` and prompt version `v1` (`docket/prompts.py:18-29`), the committed recordings, `corpus/**` and `evals/**` except to read; the sealed blind-2 templates in `/Users/cortega/Documents/Projects/docket/blind-author-2` must never be opened.
- The upload switch's default (off) and the `beta_flags` rows; the parser child's limits from PR 2.
- Out of scope per the plan: pasting a free-form list; former tenants and aliases; more than 10 units; recording the variant's answers.

## Checks to run

- `uv run pytest` on the tests you add or touch and the modules you change, without Docker. Tests needing Postgres, Temporal or SeaweedFS: write them, mark them the way the repo already does, list them in your report; they run at close.
- `./verify.sh --step lint` and `./verify.sh --step eval` (R8).
- `npm --prefix web run build`, and the web unit tests for what you touch. Playwright tests (R1, R6, R7): write them; they run at close.

## How you work (all briefs)

- **Commit** at the end of each phase, including this build folder. Never push, never open a PR, never merge, never run reviews, grades or other models.
- **Comments and docs:** every comment tells the next reader something the code can't (why, a constraint, a trap). No narration, no section labels, no "fixed/now/previously". Docs describe how things work now. Plain short sentences, no jargon, terms defined on first use. Don't add, move or delete directive comments (`# type: ignore`, lint directives).
- **Existing tests:** never loosen one to make code pass. Any change to an existing test goes in its own commit touching test files only, with a message naming each changed assertion and the behaviour it still guards.
- **Order, not timing:** when a test must prove an order (refuse before work, delete before answer), prove it directly (patch the function and count calls). A timing bound is only a loose cost check; host speeds differ.
- **zsh does not word-split** `$F`. List files literally or use `bash -c`.
- **No Docker, no full suite** on this Mac. Run only the targeted tests below. The full suite runs at close, elsewhere.
- **How to wait:** run tests and long commands in the foreground with a timeout long enough to finish. Never end a turn waiting on a background job.
- **When to stop and come back:** if a fix or feature needs new decision logic not described in this brief or the plan (a new guard, matcher or rule, not a correction to existing logic), stop and propose it instead of building it. Putting an existing check on a sibling path is not new decision logic. If you see a problem with any approach labelled "suggestion", say so before building.
- **Report:** what you built, the commits, the tests you ran and their results (pass counts), and anything not done.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
