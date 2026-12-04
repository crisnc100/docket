# Brief: Docket PR B, upload consent and the units-form race

Worktree: /Users/cortega/Documents/Projects/docket/docket-sandbox-units, branch `upload-consent`, off main 60a2d0d (#22 merged). PR #23, the home link, is open separately on `docket-home-link` and touches web/src/main.ts line 80 only; stay clear of the header.

## Goal

1. **"Try your own PDF" opens with a clear, prominent warning:** this is your data, so only upload a document you're okay sharing; it may be sent to Anthropic's model; Docket deletes the file within an hour. Keep the existing privacy facts and links. The visitor must tick a checkbox ("This is a document I'm okay sharing", or similar plain words) before "Upload and read" can be pressed. Unticking disables it again. The tick isn't remembered across reloads. The server is unchanged; this is a page-side consent step.
2. **The units-form race (#21 deferred x1 MEDIUM 14/100, s1 LOW 10/100):** while an upload checks whether the tab's units are saved (sendTabUnits), saving edited units could write the older units back over the newer ones, and pressing "Delete now" in that window could re-send just-deleted units to a new sandbox. Goal: neither can happen. A suggestion: keep the units form, and the Delete now path's re-send, disabled until that check finishes.

Uploads stay switched off on the beta until Cristian's operator checks are done. Behind the switch, the panel must still show the warning, the checkbox, and the switched-off state clearly.

## Read first

- web/src/main.ts: `uploadPanel()` (around line 716), `sendTabUnits` and the units form, and the existing privacy note.
- DESIGN.md: reuse the existing styles. The warning should be visually distinct (a bordered note), not loud red.
- docs/operations.md: the uploads section.
- CI runs `./verify.sh`. The secret scan flags fake keys and long hex strings; mark fixtures with `# pragma: allowlist secret` or `# pragma: allowlist nextline secret`.
- Never open the sealed blind-2 invoice templates or blind-author folders.

## Off limits

- Server upload behaviour, the switch, the parser and limits. The header and title link (PR #23). The sample panel.

## Checks to run

- `npm --prefix web run build`, `./verify.sh --step lint`, `./verify.sh --step secrets`.
- Browser specs in web/tests/uploads.spec.ts and units.spec.ts: Upload is disabled until ticked; ticking enables it; unticking disables it; the race can't overwrite newer units. Write them. You can't run browser tests here; they run on Atlas and CI. Update test_upload_browser's or test_units_browser's expected counts if you add specs (in a separate test-only commit if you change an existing assertion).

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
