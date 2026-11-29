# Advisory brief — invoice reader: two proposed new rules

## THE ASK
Docket must show it reads real invoices correctly (AI-focused portfolio; public no-login beta; visitor invoice uploads come in PR 8). The rule that matters most: never post an invoice wrongly; unsure means hold for a person.

## WHAT WE KNOW
Phase 1 (commit 4c055a7) built a positioned glyph reader on pypdf (docket/invoices/glyphs.py) and measured it against pdfminer.six on 6 self-made invoices from Chrome and Quartz: both tie (372/373 value boxes; the miss is a poppler-judge ligature artifact). Details: builds/invoices/measure.md. pypdf was chosen (one PDF parser, faster), pending approval.

## CURRENT DIRECTION — the builder proposes (not built):
1. Read text inside Form XObjects (`Do`), applying the form's /Matrix and own resources, with a depth limit, before uploads (PR 8).
2. Treat any page that uses Type3 fonts, a non-Identity-H CMap, or vertical writing as unreadable → the invoice is held (reason like `unreadable_text`), rather than implementing them.

## DECISIONS IN PLAY
1. Is each proposal needed, and is it the simplest fix? (e.g. is "hold when unsure" already the outcome without a new rule, because fields would just be missing?)
2. When should form XObjects land (PR 1 phase 2, or with uploads in PR 8)?
3. Anything a hostile uploaded PDF (PR 8) makes dangerous in either proposal (depth, recursion, cost)?

## READ FIRST
- /Users/cortega/Documents/Projects/docket/docket-invoices/docket/invoices/glyphs.py
- /Users/cortega/Documents/Projects/docket/docket-invoices/builds/invoices/measure.md
- /Users/cortega/Documents/Projects/docket/docket-invoices/builds/invoices/plan.md (sections Extraction, Matching and controls, PR 1, PR 8)
