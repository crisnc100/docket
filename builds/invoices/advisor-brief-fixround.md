# Advisory brief — one reader fix round after the blind run

## THE ASK
Cristian chose to improve the reader before PR 1 ships rather than publish the blind result as is. Goal unchanged: read real invoices well, never post wrongly, honest numbers, low cost. Audience: AI-focused hiring managers.

## WHAT WE KNOW
The blind set (24 invoices, 8 templates, written by Sol from blind-kit.md only) ran once against frozen reader 77e67a4:
- header 204/312;
- lines 13/54 (2 of 8 templates fully read);
- boxes 207/212;
- no wrong value reached `checked`.
Per-template misses and causes are in builds/invoices/measure.md (blind section) and evals/invoices/blind.md. Main causes:
- labels and column titles outside the lists, English and whole Dutch and German invoices;
- a document title taken as the vendor name on 4 templates;
- gap 4's start-of-cell rule rejecting "Parts subtotal" and "Service subtotal";
- monospace merged column titles;
- remit-to sentence;
- centred vendor block;
- suggested dates boxed with their label word.
The model-suggestions PR (7) comes later and will be measured too.

## CURRENT DIRECTION
One logged fix round of general rules, not word-for-word patches. Then, to keep a real "never seen" number, a second fresh blind set from Sol (same kit, new templates, written without seeing the first), run once against the re-frozen reader. Report: blind-1 before and after (now a dev set), and blind-2 as the headline.

## DECISIONS IN PLAY
1. Which causes to fix, and the general form of each fix. For vocabulary: how to grow label and title lists without fitting to blind-1, e.g. a vocabulary written from general AP knowledge in a separate file, per language, with a stated source rule. Should other languages be in scope at all, or should non-English invoices hold for a person / be left to the model PR?
2. Safety: which fixes could raise a wrong value to `checked` or fail open, and the guard for each.
3. Is a second blind set the right honesty move? Its size and mix?
Keep it short and cheap.

## READ FIRST
- builds/invoices/measure.md (the blind section and the freeze record)
- evals/invoices/blind.md
- docket/invoices/reader.py
- builds/invoices/blind-kit.md
