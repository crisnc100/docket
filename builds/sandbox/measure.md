# PR 2 phase 1: how today's PDF extraction behaves on hostile and real files

Measured 2026-11-30 on main 8796239, in the app image with pypdf 7.0.0 from `uv.lock`.

## Summary

- **CPU is the threat, not memory.** pypdf 7.0.0 stops every decompression bomb, over-budget
  stream and looping page tree in under 3 s and under 340 MiB. No crafted file was killed for
  memory. The advisor measured 470 MB and over 1 GB on pypdf 6.14.2; the advisor's files were
  not available, but none of these crafted files came near that on 7.0.0.
- **A 10 KB, one-page file costs 15 s of CPU, and an 8 KB file that calls one small form
  4,000 times costs 20 s.** Twenty pages of the first one ran past 120 s; at 15 s a page, it
  needs about 300 s. The 20-page cap does not bound the cost: only a CPU limit does.
- **Real documents are cheap.** Every public PDF of 20 pages or fewer finished in 0.45 s or
  less, at most 66 MiB resident and 73 MiB of address space, including about 0.27 s and
  65 MiB just to start Python and import pypdf.
- **Counting pages is cheap**, even when the file is hostile: 0.41 s for 5,000 real pages, and
  under 0.3 s for every other file.

## Setup

- **Host:** Apple M5, Docker Desktop 29.9.3, Linux 7.0.14-linuxkit, aarch64 containers.
- **Image:** `docker build -t docket-measure:pr2 .` at 8796239
  (sha256:0d4d9dd24035ac03807105dc15d1c88ad75ec53dba2e772bf7ccd1b9ada01f8b). Python 3.12.12,
  pypdf 7.0.0.
- **Limits:** one container per file, `docker run --memory 768m --cpus 1 --network none`. The
  worker's own limits are `mem_limit: 768m` and `cpus: 1.0` (`compose.prod.yaml:167-168`).
  `--network none` only keeps untrusted files off the network; it does not change the
  numbers.
- **Swap:** with `--memory` alone, Docker allows the same amount again in swap
  (`memory.swap.max` read 805306368 in the container, and Docker Desktop's VM has 1 GiB of
  swap). No run used any swap. Atlas's swap was not checked.
- **What runs:** `scripts/measure_extract.py` starts a small parent in each container, which
  runs today's `extract_document` (`docket/core/extraction.py:47`) in a child process with a
  120 s wall-clock kill. The `pages` task runs only `PdfReader` and `len(reader.pages)`, what
  the planned page count would do first.
- **What is recorded:** wall time and CPU time (user plus system) of the child; its peak
  resident memory (`ru_maxrss`); its peak address space (`VmPeak`, what `RLIMIT_AS` caps); the
  container's cgroup peak (`memory.peak`) and swap peak; and OOM kills from `memory.events`.

## Commands

```sh
docker build -t docket-measure:pr2 .
uv run python -m tests.hostile_pdfs "$OUT"
uv run python scripts/measure_extract.py run docket-measure:pr2 "$OUT" --wall 120
uv run python scripts/measure_extract.py run docket-measure:pr2 "$OUT" --task pages
uv run python scripts/measure_extract.py run docket-measure:pr2 tests/public_pdfs --wall 120
uv run python scripts/measure_extract.py run docket-measure:pr2 tests/public_pdfs --task pages
```

Each file runs as:

```sh
docker run --rm --name docket-measure-<ms> --memory 768m --cpus 1 --network none \
  -v scripts/measure_extract.py:/measure/measure_extract.py:ro -v <dir>:/in:ro \
  docket-measure:pr2 python /measure/measure_extract.py inside extract /in/<file> --wall 120
```

Worker memory floor, for sizing two parses beside it:

```sh
docker run --rm --memory 768m --cpus 1 --network none docket-measure:pr2 \
  python -c "import resource, docket.worker; print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)"
```

## Crafted files (`tests/hostile_pdfs.py`)

The crafted set was run twice; the times below are from the second run and the first agreed
within 0.5 s on every file. Every `error` is `DocumentParseError` (reason `corrupt`), chained
to the pypdf error shown.

| File | Size | Wall s | CPU s | RSS MiB | VmPeak MiB | Cgroup MiB | Outcome |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `flate-bomb-2gib` (one stream, 2 GiB of spaces) | 2.0 MB | 0.35 | 0.34 | 187 | 199 | 191 | error: `LimitReachedError`, decompression limit |
| `flate-bomb-chained-2gib` (deflated twice) | 4 KB | 0.34 | 0.33 | 183 | 195 | 186 | error: `LimitReachedError`, decompression limit |
| `flate-bomb-split-30x70mib` (one 70 MiB stream listed 30 times) | 72 KB | 0.40 | 0.40 | 180 | 201 | 183 | error: `LimitReachedError`, array-based stream over 75 MB |
| `text-ops-1m` (one page, 1,000,000 `Tj`) | 11 KB | 2.77 | 2.76 | 324 | 337 | 326 | error: `LimitReachedError`, 2,000,000 tokens per stream |
| `text-ops-990k` (just under the token budget) | 11 KB | 15.11 | 15.07 | 324 | 340 | 326 | **finished**, 990,000 characters |
| `text-ops-990k-x20-pages` (20 pages, same stream) | 14 KB | 120.12 | 119.99 | 330 | not read | 334 | **timeout** at 120 s (killed by the measuring parent) |
| `text-ops-990k-x20-contents` (one page, stream listed 20 times) | 11 KB | 0.32 | 0.32 | 124 | 143 | 127 | error: `LimitReachedError`, array-based stream over 75 MB |
| `text-ops-moves-390k` (a new line per `Tj`) | 12 KB | 5.73 | 5.70 | 280 | 296 | 283 | **finished**, 390,000 characters |
| `form-fanout-4000x1000` (4,000 calls of a 1,000-`Tj` form) | 8 KB | 19.76 | 19.73 | 65 | 72 | 69 | **finished**, 4,003,999 characters |
| `page-tree-self-loop` | 238 B | 0.27 | 0.27 | 65 | 72 | 69 | error: `PdfReadError`, cyclic page references |
| `page-tree-pair-loop` | 703 B | 0.29 | 0.29 | 65 | 72 | 70 | error: `PdfReadError`, cyclic page references |
| `claimed-pages-1m` (`/Count 1000000`, one real page) | 621 B | 0.33 | 0.32 | 65 | 72 | 69 | finished, 1 page (pypdf walks the tree and ignores `/Count`) |
| `real-pages-5000` | 788 KB | 1.06 | 1.05 | 66 | 73 | 71 | finished, 5,000 pages, 74,999 characters |

Page count only (`--task pages`): every crafted file finished in 0.27 to 0.30 s at 65 to
67 MiB, except `real-pages-5000` (0.41 s, 5,000 pages) and the two loops (`PdfReadError` in
under 0.3 s). `text-ops-990k-x20-pages` counts 20 pages, so it passes a 20-page cap.

## Public PDFs (`tests/public_pdfs/`, sources and hashes in `SOURCES.md`)

| File | Size | Pages | Wall s | CPU s | RSS MiB | VmPeak MiB | Outcome |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `irs-fw9-fillable-form` | 141 KB | 6 | 0.31 | 0.31 | 65 | 72 | finished, 38,179 characters |
| `hud-52641a-tenancy-addendum` | 254 KB | 5 | 0.40 | 0.39 | 66 | 73 | finished, 30,123 characters |
| `epa-lead-paint-disclosure-lessor` | 924 KB | 2 | 0.45 | 0.43 | 66 | 73 | finished, 3,930 characters |
| `irs-p17-dense-text` | 3.09 MB | 142 | 4.87 | 4.86 | 75 | 87 | finished, 1,002,714 characters |
| `nara-jfk-104-10003-10041-scan` | 74 KB | 1 | 0.27 | 0.27 | 65 | 72 | finished, 0 characters (no text layer) |
| `govinfo-statute-48-pg881-scan` | 423 KB | 1 | 0.30 | 0.30 | 66 | 73 | finished, 3,285 characters (text layer) |

Page count only: every public file in 0.27 to 0.36 s and at most 68 MiB.

Added in phase 2, measured the same way: `irs-p4681-dense-18-pages` (1.34 MB, 18 pages)
took 0.79 s of wall clock and 0.77 s of CPU, at 67 MiB resident and 74 MiB of address
space, and finished with 129,395 characters. It is the dense file of 20 pages or fewer
that U2 reads.

Python start and the pypdf import take about 0.27 s and 65 MiB of each figure above. The
dense document costs about 32 ms of CPU and 7,000 characters a page, so twenty dense pages
would take about 0.9 s here, and nine of them already pass the 64,000-character cap.

## Proposed limits for the contained parser

| Limit | Plan's guess | Proposed | Why |
| --- | --- | --- | --- |
| Child memory (`RLIMIT_AS`) | about 300 MB | **256 MiB** | Real files peak at 73 MiB of address space (87 MiB for 142 pages), so 256 MiB is over three times that and keeps U2's "within half". The worst crafted file reached 340 MiB, so this stops it with a `MemoryError` before it grows. Two children at 256 MiB plus the worker's import floor of 200 MiB (measured; its running size is higher and was not measured) is 712 MiB of the 768 MiB container; 300 MB each would be over it. |
| CPU seconds (`RLIMIT_CPU`) | about 10 s | **10 s** | Real files use 0.45 s or less at 20 pages and under. Atlas's CPU is likely slower than an M5, so a 20-page dense file could reach a few seconds there; 10 s keeps it within half. It stops `text-ops-990k` (15 s), the form loop (20 s) and the 20-page file (about 300 s). |
| Wall clock (parent kill) | about 12 s | **12 s** | The worker has one CPU. With two children both busy, each gets half of it, so a hostile child reaches 12 s of wall clock at about 6 s of CPU and is killed by the wall clock first. A real file needs under 1 s of CPU, so it finishes in under 2 s even beside a hostile one. |
| Parses at once | 2 | **2** | Fits the memory sum above. Samples do not use the child, so they never wait in this queue. If the worker's running size turns out above about 250 MiB, drop to 1: a third parse waits at most one 12 s slot either way. |
| Page cap | 20 | **20**, kept for text size, not cost | Counting is cheap and safe (under 0.45 s for every file). It does not limit cost: one 10 KB page costs 15 s. The CPU limit is the guard. |

## On the compose stack (phase 4)

`tests/browser/test_upload_stack.py` runs the worker as `compose.prod.yaml` does (768 MiB,
one CPU, the hardening flags) with the limits above. Five crafted uploads at once, with a
sample beside them, ended four `parse_limit` and one `too_many_pages`; the worker idled at
224 MiB, peaked at 488 MiB (cgroup `memory.current` and `memory.peak`) and never
restarted. 224 MiB is under the 250 MiB line, so two parses at once stand.

## What these numbers contradict in the plan

- **The advisor's memory figures (item 1).** On pypdf 7.0.0, no crafted file came near 1 GB
  or was OOM-killed. Memory still needs a cap, but CPU is what an attacker controls cheaply.
- **"It counts pages first and refuses more than 20" reads as a cost guard.** It is not: 20
  pages of 15 s each pass it. Only `RLIMIT_CPU` and the wall clock stop that file.
- **U2, "every public PDF is read".** The dense document the plan asks for (about 3 MiB) is
  IRS Publication 17 at 142 pages, so the 20-page cap refuses it `too_many_pages`. Either U2
  counts a fast, correct refusal as passing for that file, or the set needs a dense file of
  20 pages or fewer; dense text files of about 3 MiB are rarely that short.
- **Two at 300 MB beside the worker.** 2 x 300 MB plus the worker's 200 MiB import floor is
  over the 768 MiB container, which only fits because Docker also allows 768 MiB of swap.
  Hence 256 MiB.

## Today, without the child process

Two crafted files that pypdf 7.0.0 does not stop already work as a denial of service on the
shared path: `text-ops-990k-x20-pages` (14 KB) runs for minutes and `form-fanout-4000x1000`
(8 KB) for 20 s, inside a worker thread that cannot be cancelled (`docket/activities.py:84`)
and is retried up to 5 times (`docket/workflows.py:68`).
