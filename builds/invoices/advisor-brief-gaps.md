# Advisory brief — invoice reader: six gaps, and keeping a blind test

## THE ASK
Docket must show (to AI-focused hiring managers) that it reads real invoices correctly and never posts one wrongly. Cristian wants honest headline numbers and low cost.

## WHAT WE KNOW
PR 1 is built (branch invoices, 291c518; reader frozen at 9a9e8a4). Results:
- seed 23, layouts A–E (the reader's own generator): 100% on fields, lines and boxes;
- layout F (written by the reader's own builder after the freeze): fields 254/260, lines 0/165;
- wild set (12 self-made invoices from Chrome, Quartz and LibreOffice): fields 136/156, lines 70/107, boxes 461/463.
Six gaps, evidence in measure.md, "The field reader (phase 2)":
1. an unknown column title (UOM) breaks row parsing — the whole F line-item score;
2. a line of hyphens inside a table ends it (quartz-1);
3. column titles not in the list ("Extension", "Price Each", "Unit");
4. rows of an unread table leak into header label search (wrong shipping/total read at level `read`; arithmetic fails so control 2 would hold);
5. remit-to by its label takes the whole sentence or the wrong line (1/12 right);
6. a bank account written inside a sentence is not found (4/12 wild).
Form XObject reading is being added now (approved). Plan: a builder from another vendor (Sol) later writes one truly blind layout plus new label wordings, measured against the frozen reader.

## CURRENT DIRECTION
Fix gaps 1, 2, 4 as general rules; add common synonyms for 3; improve 5 and 6. Then freeze again and measure on Sol's blind layout as the honest "never seen" number, reporting the wild set before and after as a dev set.

## DECISIONS IN PLAY
1. Which of the six gaps to fix in PR 1, which to defer, and the simplest form of each fix. Any that are unsafe, e.g. could raise a wrong value to `checked`?
2. Is "wild set becomes a dev set, Sol's blind layout plus wording becomes the held-out test" the right honesty design? What exactly should Sol write so it is a real test, e.g. how many invoices, which producers, and wording rules?
3. Does gap 6 (bank account in prose) matter for safety? Control 4, bank-details change, fires only when an account is read.

Keep it cheap: one pass, short answer.

## READ FIRST
- builds/invoices/measure.md
- docket/invoices/reader.py
- builds/invoices/plan.md (Matching and controls; Measures and floors)
- evals/invoices/wild.md
