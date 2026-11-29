Repo: this repository (branch invoices, tip). Answer in under 250 words.

The totals guard in docket/invoices/reader.py (_unclaimed, _money_runs, _totals_block, _check) must stop a wrong total from reaching `checked`: the total is raised only when every money amount printed outside the item table is claimed by a totals field (or restates the total). Three review rounds in a row have found a new money form that slips past it:
1. "50.00USD";
2. "1 500.00USD";
3. now USD and 550 printed in separate cells (the per-phrase scan loses the currency marker), so "Subtotal 500 / Total before tax 500 / Balance payable [USD][550]" gives total 500 at checked.
Each fix patched the money-form detector. This is whack-a-mole.

I want a structural fix that ends the class, not another form. For example: outside the item table, any number at all that the reader did not claim, on any line from the first totals row down (or the whole page outside the table, excluding claimed header fields such as dates, IDs, PO and tax id), blocks `checked` on the total, with no currency marker needed. Is that the right shape? What exactly should count as "claimed", so ordinary invoices (page numbers, phone numbers, dates, addresses, bank numbers) don't all lose `checked`? Count on the committed PDFs (corpus/invoices/seed-23, wild, blind, blind-2) how many checked totals each candidate rule would cost, if you can. Recommend one rule. It must fail closed.

Also: wrapped description lines pending at a page break are appended to the previous item, bypassing the new "join neither" rule (_settle, reader.py:689). Confirm the fix is just routing page-end pending lines through _settle.
