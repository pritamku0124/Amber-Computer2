# Sample data: SYNTHETIC

**Everything in this folder is fictional and hand-written for demos and tests.**
No real manufacturer, supplier, price or product is represented.

| File | What it is | How it was made |
|---|---|---|
| `catalog.json` | 5 fictional industrial fans, 3 fictional suppliers, specs with per-source evidence, price observations | Written by hand. Each product has a `_scenario` explaining which behaviour it tests |
| `gem_export_SYNTHETIC.csv` | Imitation of a GeM listing export | `scripts/make_sample_data.py` |
| `quotation_buildmart_SYNTHETIC.xlsx` | Imitation supplier quotation with letterhead, line items, freight "Extra", a non-product row | `scripts/make_sample_data.py` |
| `datasheet_ventrix_fan500_SYNTHETIC.pdf` | 3-page imitation manufacturer datasheet (power on page 2, warranty on page 3) | `scripts/make_sample_data.py` (tiny built-in PDF writer) |
| `quotation_quickair_SYNTHETIC.pdf` | Single-item PDF quotation (Rs. 1,240 + 18% GST, free freight) | same |
| `scanned_page_SYNTHETIC.pdf` | A page with no text layer, to test "OCR needed" | same |

How it stays clearly labelled:
* Names end in "(sample)". File names contain `SYNTHETIC`.
* All URLs use the reserved `.invalid` top-level domain (RFC 2606), which can never be a real website.
* Every record loaded from here has `is_synthetic = true`, which the UI and MCP output will show.

Scenarios built in (used by later phases):
1. **FAN-500:** supplier page says 75 W, manufacturer datasheet says 90 W → conflict must be flagged.
2. **FAN-500 @ ProSite:** price observed 2026-09-15 → stale price.
3. **BL-IF450:** cheapest, but 4-star and 2-year warranty → must be rejected for a 5-star / 3-year requirement.
4. **KX-600:** best specs, but ₹2,350 > ₹2,000 budget.
5. **FAN-450E:** no energy rating anywhere → compliance `unknown`, never assumed.
6. **BL-EX300:** compliant and cheap, but its supplier has no GSTIN → vendor check should flag.
7. **GeM export row 4:** missing model number → skipped with a warning (identity is never guessed).
8. **BuildMart's GSTIN** was corrected in Phase 10: the originally made-up number failed the GSTIN check-character test.
9. **Quotation:** "KX 600" spelled differently from "KX-600" → must still match the same product.
