# Brief: Docket invoice PR 4, service and sandbox

Worktree: /Users/cortega/Documents/Projects/docket/docket-invoices-pr4, branch `invoices-pr4`, off main 605ff5e.

## Goal

A vendor-bill sample sent from a visitor's private sandbox runs through a real `InvoiceWorkflow` and ends **approved** (payload issued) or **held** with its reasons, and a visitor can correct, approve or reject an exception, all scoped to their own sandbox and wiped with it. This is invoice plan PR 4; its "Delivers", "Files" and "Acceptance" in `builds/invoices/plan.md` (section "PR 4: service and sandbox", about line 662) are the contract. In short:

- the migration: `documents.kind` and the payable table;
- `InvoiceWorkflow` and its activities, built on the reader (PR 1) and controls (PR 2) already on main;
- routes to send a payable sample and to act on an exception, added to the one route table in `docket/review_access.py` as sandbox-scoped;
- readings and issued payloads in object storage, under the sandbox's prefix;
- sample state as specified under "Samples in the beta" (plan, about line 329);
- approval ends at approved with the payload issued; delivery is PR 6, not here.

Acceptance (from the plan): a sample ends approved or held and the trail shows each control; the 20-sends test passes for every postable label; a worker killed mid-checks resumes and decides once; correct, approve and reject work and are recorded, and an approval with no reason gets 422; cookie B can't see or act on A's payables and the route-table test covers the new routes; Delete now removes rows and objects and the marker test passes; the property workflow's tests and its eval replay are unchanged.

If it grows past one review slice (about 35–50 KB of diff, tests included), stop at a clean point and report: the plan allows the exception actions to split into their own PR.

## Read first

- `builds/invoices/plan.md` in full for the domain model, extraction, matching and controls, and "Samples in the beta". `builds/sandbox/plan.md` "Routes and ownership" and "Deletion" for how sandboxes work.
- `docs/operations.md` "Hosted beta mode" (sandbox cookie, route table, deletion within the sandbox's life).
- **Another builder is working in parallel** on sandbox PR 3 ("your own units") in a separate worktree, also off 605ff5e. It touches `docket/api.py`, `docket/db.py`, `docket/activities.py`, `docket/review_access.py`, `docket/sweep.py`, migrations and `web/src/main.ts`. Keep your edits to those shared files small and additive (new functions, new routes, new table rows); don't refactor or reorder shared code, so the later merge stays simple.
- **Migration head:** main's head is `b9d4f2a6c8e1`. Set your `down_revision` to it. The other branch will too; whichever merges second fixes its `down_revision` after merging main in. Don't try to pre-empt that.
- The property workflow's prompts and recordings are frozen: any change to an existing prompt changes replay keys and breaks `./verify.sh --step eval`.
- The upload path (sandbox PR 2, ADR 012) runs pypdf in a contained child. Today's *sample* path runs pypdf in the main worker with no CPU limit; only Docket's own samples reach it. Don't widen that path to visitor input in this PR (uploads of invoices are PR 8).
- The CI gate runs `./verify.sh` steps: lint, secrets, eval, web, and the Postgres/Temporal/SeaweedFS suites (`.github/workflows/verify.yml`).

## Off limits

- `corpus/invoices/**` and `evals/invoices/*.json` except to read; the sealed blind-2 templates in `/Users/cortega/Documents/Projects/docket/blind-author-2` must never be opened.
- The property workflow's behaviour, prompts and recordings; the upload route and parser child from sandbox PR 2; the front-page playback from PR 3 (PR 5 builds the live view); the `beta_flags` switches.

## Checks to run

- `uv run pytest tests/invoices` and the tests for every module you touch, without Docker. Tests that need Postgres, Temporal or SeaweedFS: write them, mark them the way the repo already marks such tests, and list them in your report; they run at close.
- `./verify.sh --step lint` and `./verify.sh --step eval`.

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
