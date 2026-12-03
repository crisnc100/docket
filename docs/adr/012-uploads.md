# ADR 012: visitors' own PDFs, read by a contained parser

Status: accepted; written on 2026-11-30 while building it. The limits were set from
measurements made the same day, before the parser was built
(`builds/sandbox/measure.md`). No prediction was committed before the measurements.

## Choice

A visitor to the hosted beta can upload their own PDF into their private sandbox and see
what Docket read and why it was held. Uploads are off until the operator turns them on.

- **A child process reads each upload.** It starts with an empty environment and
  `python -I`, and imports pypdf and nothing from Docket. Before it reads any input, it
  sets its own limits: 256 MiB of address space, 10 s of CPU, no file writes, core size 0,
  an OOM score of 1000, `nice` 10, and death with the worker. The worker kills it after
  12 s of wall clock. Two parses run at once per worker.
- **Only a reason code leaves a failed parse:** `parse_limit`, `too_many_pages` or
  `encrypted`. pypdf's own messages can quote the file's bytes, so none leaves the child,
  and the samples' in-process path no longer chains them into Temporal either.
- **One attempt per upload.** A `parse_started` event is written before the child starts;
  an attempt that finds it refuses the document unread. A file that kills the worker
  therefore kills it once, not five times.
- **The page cap is 20 pages, and it limits text size, not cost.** It is checked before
  any text is extracted. The CPU limit and the wall clock are what limit cost.
- **Samples keep the in-process path.** They come from Docket's own generator, so a busy
  parser never holds them up.
- **The server never serves an upload back and never sees its name.** The body is the raw
  PDF; the page previews its own copy, re-wrapped as `application/pdf`.

## Measurements

pypdf 7.0.0, in the app image, under `docker run --memory 768m --cpus 1`
(`builds/sandbox/measure.md` has every file, command and number):

| File | Size | CPU | Peak address space | Outcome |
| --- | ---: | ---: | ---: | --- |
| Decompression bombs (2 GiB, chained, split) | 4 KB to 2 MB | 0.3 to 0.4 s | 195 to 201 MiB | pypdf's own limit, under 0.4 s |
| One page, 990,000 text operators | 11 KB | 15 s | 340 MiB | Finished |
| The same page, 20 times | 14 KB | Over 120 s | Not read | Still running when killed |
| A form drawn 4,000 times | 8 KB | 20 s | 72 MiB | Finished |
| Looping page trees, 1,000,000 claimed pages | Under 1 KB | 0.3 s | 72 MiB | pypdf's own checks |
| Public PDFs of 20 pages or fewer | 74 KB to 1.3 MB | 0.77 s at most | 74 MiB at most | Finished |
| IRS Publication 17, 142 pages | 3.1 MB | 4.9 s | 87 MiB | Finished; counting its pages took 0.36 s |

pypdf 7.0.0 stops the decompression bombs and over-budget streams that the security
review measured at 470 MB and over 1 GB on pypdf 6.14.2. What it does not stop is CPU:
one small page can cost 15 s, and 20 such pages pass any page cap. Memory needs a cap,
but CPU is what an attacker controls cheaply.

In the compose-stack test, five crafted uploads at once, with a sample beside them, all
ended `parse_limit` or `too_many_pages`. The worker peaked at 488 MiB of its 768 MiB, idled
at 224 MiB, and never restarted.

## Limits and why

- **256 MiB.** Real files peak at 74 MiB of address space, so this is over three times
  that, and the public PDFs pass with half of it. Two children at 256 MiB beside the
  worker's idle 224 MiB stay under 768 MiB; 300 MB each, the first guess, would not. If the
  worker's running size passes about 250 MiB, run one parse at a time.
- **10 s of CPU.** Real files of 20 pages or fewer used at most 0.77 s on the measuring
  Mac, and the host's CPU is likely slower, so 10 s keeps a real file within half.
- **12 s of wall clock.** The worker has one CPU, so two busy children each get half of
  it, and the wall clock stops a hostile one first, at about 6 s of CPU. A real file needs
  under 1 s of CPU, so it finishes in under 2 s even beside a hostile one.
- **20 pages.** Counting is cheap for every measured file, hostile ones included, and
  the cap keeps the text Docket holds small. Nine dense pages already reach the
  64,001-character cut.

## What a compromised child could reach

The child runs as the worker's user, in the worker's container. The worker makes itself
non-dumpable, so the child cannot read the worker's variables (the model key, the
database password) from `/proc`; a test shows it can without that. The container's
healthcheck runs Python under `env -i`, so it holds none of them either; only `env` itself
has them, for the moment before it starts Python. A `docker compose exec` into the worker
holds them for as long as it runs. The worker container
has a process limit, no capabilities, `no-new-privileges` and a read-only root. This is
hygiene against leaks, not a sandbox. A code-execution bug in pypdf, which is pure Python,
would still reach the internal network: Postgres, the S3 store, and Temporal, which has no
authentication. That is out of scope for this beta and stated here so nobody relies on
the child as a boundary.

## Alternatives considered

- **A parsing container of its own,** with no network. It would close the gap above, at
  the cost of another service, its image and its queue. The security review cut it for
  this beta; the uploads switch and the daily caps bound the exposure instead.
- **Only a page cap and a byte cap.** The measurements show neither stops a crafted file.
- **Parsing in a thread with a timeout.** Python cannot stop a thread, so the parse would
  keep its CPU and memory after the timeout.
- **Adding `cryptography` for AES files.** A new native dependency in the parser for a
  case the page can answer with "print it to a new PDF".

## Consequences

- Real text PDFs of up to 20 pages and 3 MB are read; scans give little or no text, since
  Docket has no OCR, and the page says so.
- A damaged PDF reads as `parse_limit`, the same as a crafted one: only three codes leave
  the child, and the page's wording covers both.
- An upload is matched only against the visitor's own units. With none saved it is held
  for review and never reaches the model.

## Addendum: your own units (sandbox PR 3)

Uploads are now matched against up to 10 units the visitor types, and the choose step
sends the shortlisted units' text to the model in a separate `units-v1` prompt. Both the
units and the document are visitor text, so either can carry instructions to the model.
The guarantee that an injected unit or document cannot file a document, or pick a unit
outside the shortlist, rests on code, not on the model obeying:

- The answer must validate against a schema of the shortlisted ids and `none`, in both
  output modes. Anything else, another of the visitor's units or a sample unit included,
  is unreadable, and the document gets no suggestion.
- The rules alone decide whether a document files; the model's pick is stored only as a
  suggestion.
- In beta, an approve must name one of the document's candidates.

So the most a hostile unit can do is steer the suggestion among the visitor's own
shortlisted units, which a person then sees beside the rules' pick. The tests for this
(`tests/test_units.py`, `tests/workflow/test_units_workflow.py`) script the model's
answers through the real reply reader rather than trusting any model.
