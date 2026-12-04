# Brief: Docket, the sample on the big stage, with a reading animation

Worktree: /Users/cortega/Documents/Projects/docket/docket-sandbox-units, branch `preview-stage`, off main (with #22, #23 and #24 merged).

## Goal (Cristian, 2026-12-04, UI/UX only)

1. **The sample preview shows in the large document area on the right**, the Document region where a filed document is shown, not under the picker in the left panel. "Show another" and "Send this one" sit directly above the previewed document, in that area. The left "Try a sample" panel keeps the kind picker and its status line. On phone width, the stage comes right after the picker.
2. **After "Send this one", the same document plays a reading animation in place:** it softens (blur and a slight fade), a scan line sweeps down the page, and then, when the result is in, it sharpens and the result (what was read, filed or held) replaces it in that same area. No jump to another view. The animation runs while the document is actually being processed and ends when the real result arrives. It isn't a fixed timer that pretends.
3. **prefers-reduced-motion:** no blur or sweep, just a plain "Reading…" state, then the result.
4. The behaviour from #22 stays as it is: the token, Show another, send exactly what was shown, the limits, previews in every send state, and late responses dropped. Vendor bills and uploads are unchanged, apart from sharing the stage if that's natural; uploads already preview in the Document region.

Less is more: one clear flow, the existing visual language (DESIGN.md), and animation that feels calm, not flashy. Use CSS transforms, opacity and filter; keep it cheap.

## Read first

- web/src/main.ts: `samplePanel()`, the preview frame (`pdfFrame()`), `renderDocument`, the Document region and the layout (`side`, `layout`), and how a sent sample becomes the selected document (hash and openDocument).
- DESIGN.md (the sample panel, document view, motion rules if any), web/src/style.css.
- web/tests/beta.spec.ts (the preview specs, including the page-wide "only one Sample preview frame" check) and web/tests/uploads.spec.ts U10, which pins the Sample preview iframe's src and count. Moving the frame must keep those meaningful: exactly one "Sample preview" frame while previewing. If an assertion has to change, use a separate test-only commit, and don't loosen it.
- The secret scan flags fake keys and long hex strings; mark fixtures with `# pragma: allowlist secret`.
- Never open the sealed blind-2 invoice templates or blind-author folders.

## Off limits

- The server and API, apart from nothing. This is page-only.
- The upload consent, units, header and Delete now behaviour.

## Checks to run

- `npm --prefix web run build`, `./verify.sh --step lint`, `./verify.sh --step secrets`.
- Browser specs: the preview appears in the Document region; Show another and Send this one are there; after a send the reading state shows, then the result in the same region; reduced motion shows no animation class. Cover desktop and phone width. You can't run browser tests here; they run on Atlas and CI. Update spec counts in a test-only commit if needed.
- Take a screenshot if you can (for example with Playwright against a static build, if that works without the stack). Otherwise describe the layout precisely.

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
