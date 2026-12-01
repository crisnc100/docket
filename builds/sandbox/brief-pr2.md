# Builder brief: Docket sandbox PR 2, upload your own PDF

You are the builder.
- **Worktree:** /Users/cortega/Documents/Projects/docket/docket-sandbox
- **Branch:** `sandbox-pr2`, cut from main 8796239. It has sandbox PR 1 (private sandboxes) and invoice PRs 1-3 and 7 merged.

## Goal (what must be true when done)
A visitor to the hosted beta can upload their own PDF into their private sandbox and see what Docket read and why it was held. Nobody can hurt the worker, other visitors, the budget or the privacy promise with a crafted file.
- **The uploads switch starts off** (no row in `beta_flags` means uploads are refused). Cristian turns it on only after his operator checks.
- **This brief covers phase 1 only:** measure before building. Phases 2 to 4 come in a later brief, built on your numbers.

## Phase 1: measure, then stop and report
Follow builds/sandbox/plan.md, "PR 2: upload your own PDF", phase 1, exactly:
- **Build the app image** (pypdf 7.0.0 from uv.lock).
- **Run today's `extract_document`** under the worker's limits (`docker run --memory 768m --cpus 1`) on two sets:
  - **crafted PDFs from a generator in the tests** (put it under tests/, so phase 2 reuses it): a stream that expands to gigabytes, millions of text operators, a looping page tree, and thousands of claimed pages;
  - **4 to 6 public-domain US government PDFs**, committed with their source URLs: a fillable form, a lease addendum, a dense text document of about 3 MiB, and a scan. Download only from .gov sites, record each URL and sha256, and check that each is public domain.
- **Record** time, peak memory and outcome (finished, killed, error class) per file in builds/sandbox/measure.md, with the exact commands.
- **Propose the limits** phase 2 needs from your numbers: child memory, CPU seconds, wall clock, parses at once, and the page cap. Compare them with the plan's guesses (about 300 MB, 10 s, 12 s, 2 at once, 20 pages) and with the advisor's figures in builds/sandbox/advisor-mythos.md (measured with pypdf 6.14.2 on the host).

## Read first
- **builds/sandbox/plan.md:** the whole "PR 2" section, plus "Limits and switches", "Privacy copy, verified" and "Deploy on Atlas", for context.
- **builds/sandbox/advisor-mythos.md, bounce-mythos.md and delta-mythos.md:** the security reviews the plan answers. Their item numbers are cited in the plan.
- **docket/activities.py:68** (extract) and docket/extract or wherever `extract_document` lives.
- **Docker runs on this Mac** (Cristian chose this, 2026-11-30). Stop every container you start when you finish (`docker compose down` and `docker rm` for one-off runs). The Mac's disk is 83% full: remove dangling images you built, but never another project's.
- **Don't download anything except the public-domain .gov PDFs.** Treat them as untrusted data: never execute them, and parse them only inside the limited container.
- **Never print or read secret files** (.env, .env.beta). No model key is needed for this phase.
- **Comments and docs:** plain short sentences; each comment tells the next reader something the code can't.

## Off limits
- Any change to docket/ application code in this phase. The generator and measurement scripts go under tests/ and scripts/ or builds/sandbox/.
- The existing tests, evals, recordings and prompts.
- Pushing, opening a PR, or running review tools or other models.

## Checks to run
- `uv run ruff check`, `uv run ruff format --check` and `uv run pyright` on anything you add.
- `./verify.sh --step secrets`, since committed PDFs can trip the scan.

## When to stop
- Stop after phase 1 and report. Commit the generator, the public PDFs with their URLs, the measurement script and measure.md. Use plain commit messages ending with the line `Claude-Session: https://claude.ai/code/session_01QQJ3FNp8oyxAkiuY8hDYAH`. Never push.
- If a crafted file takes down Docker or the Mac, or you can't measure something, stop and report what happened.

## How to wait
Run long commands in the foreground with timeouts long enough to finish. Don't stop while a job is running.

## Report (your final message)
- the shas;
- the measurement table;
- the proposed limits with your reasons;
- anything in the plan that your numbers contradict;
- confirmation that every container you started is stopped.
