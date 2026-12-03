# Invoice PR 4 service slice

The payable service accepts the nine vendor-bill sample labels and settles each send to
`approved` or `held`. An approval owns an issued payload, event ID and SHA-256. The
existing property workflow and invoice controls still use their archived inputs.

This is the split allowed by the invoice plan. Correction, human approval, rejection and
the required-reason response move to the exception-actions PR. The service and tests reach
the review-slice limit on their own. Delivery is PR 6.

## Changes and sibling paths

| Check, rule or output | Sibling paths and consumers | Status |
| --- | --- | --- |
| Document kind, separate deduplication and payable row | Existing rows, inbound webhook, local document POST, property samples, replay and uploads use the property default. Property ingress looks up and deduplicates that kind. Payable ingress writes both rows. Payable detail, exception queue, workflow and reconcile consume the payable row. | Applied |
| Sample options and accepted input | Both sends use the same origin policy, size cap, fixed JSON errors, slot transaction, sandbox expiry checks, cookie handling and current sample gate. The payable worker receives a server-selected ID and an allowed label. | Applied |
| Contained uploads and local intake | Upload and local intake already choose the property workflow. The payable worker's row lookup requires the payable kind, the workflow's sandbox and a document with no upload flag. The new routes are beta-only. | Applied |
| Sample label fidelity | The generator uses shipped history and this sandbox's approved payloads for PO quantities, invoice-number collisions and possible duplicates. Concurrent checks serialize in the same sandbox. The standalone invoice CLI and eval still use their own supplied ERP data. | Applied to beta samples. The other consumers have no sandbox. |
| Durable workflow identity and recovery | The worker registers both workflow types. Initial starts and reconcile share the `doc-<id>` identity. Reconcile restarts a missing workflow from a received event under the sandbox lock and preserves settled payables. The existing sweep and Delete now discover both workflow types by document ID. | Applied |
| PDF, reading, match and payload | Sample file preview consumes the real PDF hash after the decision. Payable detail reads the stored reading, match and issued payload. Results use content-addressed keys, and the payload hash and event ID commit with approval. The sampler and controls use approved payloads as bill history in PR 4. | Applied |
| Control trail and terminal state | Each control records status and reason code. The document trace consumes those events. The full check details stay in the reading object. An activity retry returns the existing decision, and retry exhaustion or reconcile can mark an unsettled payable failed. | Applied |
| Sandbox ownership | The existing document trace and preview check the owner. Payable detail and the held queue use the cookie owner. The property action route refuses payable IDs before reading the body. The beta route table and tests cover the new routes. | Applied |
| Write and delete order | Payable ingress, check and failure writes use the existing shared lock. Delete now and expiry take the sandbox away, cascade its documents to payables and events, remove its workflow histories and delete its object prefix. | Applied |
| Exception actions and required reasons | The held queue and detail expose the data for these actions. Correction, approval and rejection endpoints and their tests belong to the split. | Not handled |
| ERP delivery, receiver and delivered-bill state | PR 6 adds delivery and the receiver. The stored event ID and hash are available for its issuance check. | Not needed for this slice |

## Close checks

The standard test paths for services are `tests/workflow/test_invoice_service.py`,
`tests/test_sandbox_routes.py`, `tests/fault/test_invoice_faults.py` and the extended
`tests/browser/test_sandbox_marker.py`. The Compose marker run checks physical erasure
on the deployed storage layout. A native worker crash and Delete now check exercise the
same checkout against Temporal, Postgres and SeaweedFS without Docker.

## Local verification

- `uv run pytest tests/invoices` passed all 465 tests, including 20 sends through the
  reader and controls for each of the nine labels.
- The targeted invoice, API, ledger, beta gate, sample, upload and sandbox identity run
  passed 613 tests with native Postgres.
- The targeted native Postgres, Temporal and SeaweedFS run passed 101 tests. It included
  four 20-send HTTP sequences through the real invoice workflow, the held and ownership
  paths, the route table, property workflow, storage and sandbox deletion tests. One
  upload storage case that runs Docker for its Postgres dump was deselected.
- The native process test used the committed worker fault assertions. Exit 137 rolled
  back the partial control trail. A restarted worker committed all 14 controls, one
  approval and one payload. Native Delete now also removed the approved payable and
  emptied its sandbox's object prefix.
- `./verify.sh --step lint` and `./verify.sh --step eval` passed. Property replay reproduced
  the archived seed-11 report, including its recorded FAIL verdict. The invoice field
  and outcome reports and 42 recorded suggestion answers reproduced.
- The Compose-only physical marker and fault cases collected successfully. Their Compose
  runs remain at close.
