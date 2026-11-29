# Advisory brief — Docket invoices plan (rev 1)

## THE ASK
Cristian: "What is the point of Docket? It's to read invoices and PDFs, right? How can we show that it reads documents right and can process that file into a specific area a general business would use (ERP, CRM, internal systems)? We need to make it visual but also very real-life practical, so it's not just demo fluff." Docket is a portfolio project (public no-login beta at docket.cristianortega.dev); the audience is hiring managers / potential clients evaluating an engineer, plus a demo video.

## WHAT WE KNOW
- Docket today files property paperwork to units/tenants: rules decide, model only suggests, unsure goes to a human queue, Temporal workflows, replayable evals. Public beta has a private sandbox per browser, Delete now, sweep, $1/day cap.
- Sandbox PR 2 (visitor uploads) is planned in another worktree and touches api.py, db.py, migrations, main.ts.
- Standing rules: small reviewed PRs each standing alone; logic first, then one dedicated redesign PR before the video; UI "less is more"; existing evals/prompts frozen.
- The plan (builds/invoices/plan.md) proposes 7 PRs: corpus+reader+field eval; matching/16 controls+outcome eval; model suggestions; service+sandbox; document view with PDF.js boxes; in-repo ERP receiver + webhook delivery + /erp view; uploads routed to invoices.

## CURRENT DIRECTION
Adopt the plan as written: 7 PRs, 16 controls, 25 corpus cases, 2x160 invoices, hidden layout family F, field-box positions, signed webhook with retries.

## DECISIONS IN PLAY
1. Is 7 PRs / 16 controls / 25 cases right-sized for a portfolio demo that must feel real, or over-built? What would you cut or merge, and what's the shortest path to something visible a visitor can try?
2. Is the PR order right (e.g. should something visible ship earlier than PR 5)?
3. The plan's 5 open decisions (model help, scans held, plain confidence levels, invoices lead front page, no QuickBooks preview) — agree or not.
4. Anything the "real-life practical" goal needs that the plan misses.

## READ FIRST
- /Users/cortega/Documents/Projects/docket/docket-invoices/builds/invoices/plan.md
- /Users/cortega/Documents/Projects/docket/docket-invoices/README.md
- /Users/cortega/Documents/Projects/docket/docket-sandbox/builds/sandbox/plan.md (sandbox PR 2/3 section only)
