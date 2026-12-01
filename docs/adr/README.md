# Decision records

An architecture decision record (ADR) states a choice, its evidence and its limits.

| Record | Evidence and status |
| --- | --- |
| [001: per-call allowed ids](001-model-enum-spike.md) | Original real-provider prediction preserved; result pending |
| [002: workflow command changes](002-review-workflow-patching.md) | Current histories replay; future deployment prediction unmeasured |
| [004: simulated answers](004-simulated-model-measurements.md) | History: the v0.1 simulation and its limits |
| [005: candidates and reviewer suggestions](005-candidates-and-suggestions.md) | Written after measurement; 44/102 versus 62/102 |
| [006: two independent signals](006-two-signal-rule.md) | Written after measurement; safety results and missed filing |
| [007: Temporal recovery](007-temporal-recovery.md) | Written after measurement; five process/storage fault cases |
| [008: real model answers](008-real-model.md) | Live Haiku 5.5 pass: G1 and G3 missed on synthetic-filler refusals; predictions marked |
| [009: hosting the beta](009-hosting.md) | Written after the load run; one host, Temporal's dev server, measured peaks |
| [010: a private sandbox per browser](010-sandboxes.md) | Written while building; Temporal and SeaweedFS deletion measured, marker test |
| [011: vendor bills and their 14 controls](011-invoice-controls.md) | Written while building, after the outcome eval; floors set in the plan before any run |
| [012: visitors' own PDFs, read by a contained parser](012-uploads.md) | Written while building; limits set from measurements made before the parser |

The original plan's D15 asked for predictions committed before measurements.
The three new measured records are retrospective and say so in Status.
They do not claim to satisfy that timing requirement.
Their choices were already implemented when this documentation was written.
The PR4 brief permits this treatment; the existing Prediction text is unchanged.
