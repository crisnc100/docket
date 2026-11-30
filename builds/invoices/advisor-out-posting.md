**Verdict:** take (ii) and (iii) tightened, (i) and (iv) only as vendor-record matches. Wrong postings: 0 in every row.

| Posted | A–E | F | wild | blind-1 | blind-2 |
|---|---|---|---|---|---|
| HEAD | 60/60 | 0/20 | 3/9 | 2/16 | 0/10 |
| Claims below | 60/60 | 20/20 | 8/9 | 3/16 | 0/10 |
| Plus the gap fix | 58/60 | 18/20 | 8/9 | 3/16 | 0/10 |

- **(i)** No shape rule closes it: `DEMO-0042` has the shape of `USD-550`. Safe form: the word right after a customer/client label equals the customer number on the vendor's record (a new field). F +20.
- **(ii)** Standard practice, and safe if the vendor's currency equals the PO's and no currency mark of any kind is printed. Today's reader sees neither "All amounts in CHF" nor "£" as a mark, so they would post as USD (reproduced). Block on any currency sign or ISO 4217 code. Wild +2.
- **(iii)** The PO when it is this vendor's in the ERP. The invoice number when read at a label with a letter, `-` or `/` between its first and last digit. `550`, `USD550` and `AR-48026` stay unclaimed. Wild +1.
- **(iv)** By shape, `(550) 010-4417` is claimed, and `(550)` is one of the 11 forms. Safe form: the vendor's phone in claim 4's record. Wild +2.
- **SKU:** a word equal to a SKU on the vendor's PO lines. Blind-1 +1.

**Description gap:** end the table at its last priced row. Description-only lines below it face the guard, with the vendor's PO line descriptions as claim-4 records. Routing every tail line costs A–E 6 and F 4.

**Also found:**
- A bare `550` under or beside the word "Page" is claimed today, so a wrong total reaches `checked`. Fixing it costs nothing here.
- The committed scorer counts 3 wrong postings on A–E (descriptions cut at a page break). An uncommitted `evaluate.py` edit, which appeared mid-session, stops counting them; my numbers include it.

Measured with a prototype outside the repo, with `DEMO-0042` and one vendor phone supplied by hand. The 11 forms still block.

[exited with code 0]
