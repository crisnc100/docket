# Advisory brief — invoice reader, round 2: three small calls (keep it short and cheap)

## THE ASK
Same goal as before: Docket must read invoices honestly and never post one wrongly; unsure means hold. Your last verdict is at builds/invoices/advisor-out-gaps.md. It was built: frozen reader a695670, tip 43f5b34. measure.md has the per-gap before and after; wild header 154/169, lines 110/110, F 260/260 and 165/165.

## DECISIONS IN PLAY
1. **"unit" regression.** Adding "unit" with longest-title-wins broke "Description | Qty | Unit | Price | Amount" and "... | Unit | Rate | Amount" (Unit = unit of measure): one-word tie, first wins, so Unit takes the price column, and 0 lines are read (fails closed). Without "unit", libreoffice-4 (only price title "Unit") loses its 30 lines. The builder suggests: bare "unit" claims unit-price only when no other unit-price title is in the row; otherwise it becomes an unnamed column. Or drop "unit". Which?
2. **Text drawn by a viewer with no appearance stream:** widgets with /V and NeedAppearances, and FreeText annotations with /Contents but no /AP, pass silently today. Hold them (as annotation_text) or leave them?
3. **Bank wording false positives:** "wire" in a product line ("THHN wire") counts as bank wording, so control 4 would hold that invoice when no account is read. "A/C 33010047" is wording but not an account label, so it holds too. Accept both, or change?

## READ FIRST
- docket/invoices/reader.py
- docket/invoices/glyphs.py
- builds/invoices/measure.md
