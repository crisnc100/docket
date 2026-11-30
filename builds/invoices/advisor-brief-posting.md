Repo: this repository (branch invoices-pr2). Under 300 words.

Docket invoices PR 2 adds 14 AP controls and the strict totals guard (builds/invoices/advisor-out-guard.md: outside the item table, every word with a digit blocks `checked` on the total unless claimed by claims 1-4). Cristian approved the guard on "about 23% fewer checked totals". The posting effect outside the generator is larger. Postable invoices posted, wrong postings 0 everywhere:
- with the PR 1 guard: F 20/20, wild 7/9, blind-1 3/16, blind-2 0/10;
- with the strict guard: F 0/20, wild 3/9, blind-1 2/16, blind-2 0/10.
So the strict guard costs 25 postings. The rest of the gap is reader vocabulary (unknown labels, Dutch and German), which PR 7's model is for.

The blocking words where the guard is the cause:
- F: "Customer ID: DEMO-0042" (all 20);
- wild: an unlabelled phone "(555) 010-4417" (2); the invoice number printed again on a remittance advice "BLC/INV/2026/0388" (1); German Pos./Article columns left of the table, "30" from "30 days", and an HRB register number (1);
- blind-1: stock numbers outside the table (2); the invoice number printed again in a payment sentence (after another first reason).

Candidates, measured by the builder:
- (i) Labelled-ID claim (customer/account/reference/document id): F 0 -> 20, others unchanged. Loophole: a bare integer after such a label is claimed ("Payment reference 550" would claim a 550 balance).
- (ii) Vendor-record currency when no sign or code is printed anywhere: wild +2 (quartz-1, libreoffice-4).
Also possible:
- (iii) a word equal to a value the reader already read (invoice number, PO) is claimed wherever it repeats;
- (iv) a phone-shaped token is claimed.

Also an open fail-open: a line the item table gives to a row's description ("Balance payable 550" under the last item) escapes the guard. Fixing it routes description tail lines through the guard (cost unmeasured).

Verdict wanted:
- which of (i) to (iv) are safe and in what exact form (close the (i) loophole);
- whether (ii) is safe AP practice;
- how to close the description-column gap;
- the posting numbers to expect.
Keep wrong postings at 0 by construction. Measure on the committed sets if you can.
