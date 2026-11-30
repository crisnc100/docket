# Builder brief: Docket invoices PR 7, model suggestions

You are the builder.
- **Worktree:** /Users/cortega/Documents/Projects/docket/docket-invoices
- **Branch:** `invoices-pr7`, cut from main cce8e69, which has invoice PRs 1 to 3 merged.

## Goal (what must be true when done)
When the rules leave a required field missing on an invoice, Docket makes one model call. The call suggests values for the missing fields, so a person can confirm a held invoice in one click.
- Every suggested value must appear in the invoice text, which gives it a box. Otherwise it is dropped.
- A model value becomes Checked only through an existing arithmetic or PO check. Fields with no independent check stay Suggested.
- A suggestion never lets an invoice post that the rules alone would hold. Wrong postings stay 0 on every set.

The result is published whatever it shows: a report comparing rules only with rules plus suggestions. It leads with the wild set and layout F:
- fields found that the rules missed;
- the share of held invoices whose suggestions were all correct;
- wrong suggestions;
- wrong postings, which must be 0.

## Read first
- **builds/invoices/plan.md, "PR 7: model suggestions", is the spec.** Its acceptance list must all be true. Also read the plan's cost and budget notes: model calls reserve against the shared $1 a day.
- **docs/rerecord.md and docs/operations.md#model-gateway:** how live answers are recorded and replayed (`evals/recordings/`, record mode accepts only the synthetic corpus, a rerun never resends an answered request), budgets, and unreadable answers. **docket/llm/gateway.py** is the only way to call the model; line 175 covers synthetic corpus.
- **docket/prompts.py:** add `invoice-fields-v1` as a new function. Never change an existing prompt: their replay keys are pinned by a test and the eval replay.
- **The invoice code to use, not rewrite:** docket/invoices/reader.py (levels, `unclaimed`, boxes), controls.py (control 1 fields_missing, the totals guard and the checks), evaluate.py (outcome scoring), builds/invoices/measure.md (known reader limits), README "Vendor bills" and docs/adr/011-invoice-controls.md.
- **The reader is frozen** for the sealed blind-2 run: don't change reader.py logic. Never open /Users/cortega/Documents/Projects/docket/blind-author-2.
- **Injection:** the corpus has injection invoices. A test must show they change nothing.
- **The key:** a model key is in the worktree's gitignored `.env`. The gateway reads it. **Never print, echo, cat, grep or log it, or put it on a command line.** The recording pass must stay under $0.05; use the budget flag. If recording fails for a key or quota reason, stop and report. Don't work around it.
- **Existing evals, reports and recordings are frozen.** New ones get new files. Generated data is checked by replay.
- **The test gate:** `./verify.sh` runs ruff, ruff format --check, pyright, the eval replays (add the new replay to it) and pytest. Docker is needed for full verify; don't run it, since the full suite runs at close.
- **Comments and docs:** each comment says something the code can't. No narration, no process notes. Plain short sentences.

## Off limits
- docket/api.py, db.py, migrations, web/.
- reader.py logic, existing prompts, the existing recordings and reports, the blind-author folders.
- Pushing, opening a PR, or running review tools or other models yourself. The recording's calls to the product's own model through the gateway are part of the build and are fine.

## Checks to run
- `uv run pytest tests/invoices` plus your new tests.
- `uv run ruff check`, `uv run ruff format --check` and `uv run pyright`.
- The new replay and `uv run python scripts/reproduce_invoice_eval.py`.
- The existing eval replay (`uv run python scripts/reproduce_eval.py`) and the prompt pin test.
- `./verify.sh --step secrets`.

## When to stop and come back
- If a fix needs new decision logic beyond the plan's PR 7 section, stop and propose it.
- If a floor can't be met, stop and report the numbers. Never loosen a check.
- Commit at each phase end, including the build folder. Use plain messages ending with the line `Claude-Session: https://claude.ai/code/session_01QQJ3FNp8oyxAkiuY8hDYAH`. Never push.
- Changes to existing tests go in their own tests-only commit, whose message names each assertion and what it still guards.

## How to wait
Run tests and long commands in the foreground with timeouts long enough to finish. Don't stop while a job is running.

## Report (write it as your final message)
- the shas;
- per set: fields found, suggestions all-correct share, wrong suggestions and wrong postings;
- the recording's cost;
- each acceptance item, pass or fail, with how you checked it;
- the list of existing-test changes;
- the sibling list.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
