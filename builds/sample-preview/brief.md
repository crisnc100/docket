# Brief: Docket, see a sample before you send it

Worktree: /Users/cortega/Documents/Projects/docket/docket-sandbox-units, branch `sample-preview`, off main 313c9e6.

## Goal

A first-time visitor sees a real document before sending it. In "Try a sample" (property samples) and the vendor-bill samples:

1. **Picking a kind shows that PDF right away,** in the panel, before anything is sent.
2. **"Show another"** swaps in a different random document of the same kind, as many times as they like.
3. **"Send this one"** sends exactly the document shown. What gets filed is byte-for-byte the previewed PDF. A test proves this.
4. **The server still picks the files.** A visitor can't choose a seed or name a file. They can only ask for another random one and send what they were shown. Keep the existing reasons: the excluded case types stay excluded, and "a visitor never chooses a file".
5. **Previewing creates nothing.** No document, no sandbox and no model call. It's cheap and rate-limited: one sandbox-scoped limit on previews per visitor or address, hidden until hit, with a plain message when it is.

Suggestion, not an order: `GET /beta/samples/preview?case_type=…` (and the payable one) returns the PDF plus a short-lived token that binds the case type and the server-chosen seed. Sign it with a server secret, or store it server-side. `POST` then takes the token instead of picking its own seed. If you see a better shape, say so before building.

Keep it simple: one clear way to use it, and reuse the existing PDF preview (the iframe in renderDocument) and existing styles. Phone width must work.

## Read first

- `docs/operations.md`: "Sample documents" and "Vendor bill samples", the sandbox section and the route table rules. A new route goes in `docket/review_access.py` with the right access level, plus a test that it 404s outside beta.
- `docket/api.py` lines 438–470, `docket/corpus.py` (case types, exclusions, seeds), and the payable sample code these routes call.
- `web/src/main.ts`: `samplePanel()` (around line 550), the vendor-bill panel and `renderDocument`.
- Upload stays as it is in this PR. A separate PR (B) adds the upload consent and fixes the units-form races.
- CI runs `./verify.sh` (lint, secrets, tests, browser, fault). The secret scan flags fake keys and long hex strings; mark fixtures with `# pragma: allowlist secret` or `# pragma: allowlist nextline secret`.
- Never open the sealed blind-2 invoice templates.

## Off limits

- The upload panel, units and the sandbox lifecycle.
- The model, budget and filing pipeline beyond accepting the previewed file.
- Don't touch `blind-author*` folders or sealed templates.

## Checks to run

- `uv run pytest` on the tests you add or touch. Unit tests run locally. Route and workflow tests need Postgres, S3 and Temporal: write them, and run them if the stack is up locally; otherwise list them, and they run at close.
- `./verify.sh --step lint`, `./verify.sh --step secrets` and `npm --prefix web run build`.
- Browser test: the preview appears on pick, "Show another" changes it, and "Send this one" files that same document. Write it at desktop and phone width.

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
