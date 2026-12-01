# Demo workflow (about 7 minutes)

**Setup (before the demo):**

```powershell
cd D:\project\procurement-intelligence
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app
# second terminal
cd frontend; npm run dev        # http://localhost:5173
```

Use a fresh database for a clean demo (delete `procurement.db`, then run `alembic upgrade head`).
Every sample brand ends in "(sample)", and the app shows a purple "synthetic sample data" banner. Say so out loud.

## 1. The problem (30 s)
"Prices, specs and supplier claims are scattered across manufacturer sites, GeM, dealer pages and PDF quotations,
and they often disagree. Buyers compare sticker prices and miss GST, freight and non-compliance."

## 2. Ask in plain English (1 min): **New request**
Paste: *"I need 100 industrial fans with a minimum 5-star energy rating, at least 3 years of warranty and a budget of
₹2,000 per unit."* → **Parse**. Point out each field and that everything is editable. → **Save & analyse**.

## 3. The recommendation (1.5 min): **AI recommendation** tab
* **Provisional**: BL-EX300 at ₹1,475/unit, all charges known. Reason: *supplier not verified (no GSTIN)*.
* Score bars: every weight and score is visible.
* **"BL-IF450 is cheaper (₹1,450) but was rejected"**: 4-star and 2-year warranty. Cheap never beats compliant.

## 4. Why we trust it (1.5 min): **Sources & verification** tab
* **Conflict**: FAN-500 power, 75 W (supplier site) vs 90 W (datasheet p.2) vs 90 W (GeM row 2), each with its source.
  "We flag it; we never silently pick one."
* Supplier checks: GSTIN check character, state vs location, GeM seller. "Unavailable" is never shown as "passed".
* Delivery risk from each supplier's stated lead time.

## 5. The real cost (45 s): **Comparison** tab
Open BL-EX300: base + 18 % GST + delivery. Then FAN-450E: ₹1,690 sticker price, ₹2,009 all-in, so **over budget**.

## 6. A human closes the loop (1 min): **Human review**
* Approve the QuickAir supplier item ("GST certificate seen"). Back on the request → **Re-run analysis** →
  the status becomes **Recommended**, and the supplier check shows "confirmed by reviewer".
* (Optional) On the FAN-500 power conflict, pick **90 W** and approve. After re-running, the power requirement is
  compliant, with "Confirmed by …" as evidence.

## 7. Amber uses the same brain (1 min): **MCP & tools**
Show the 8 tools and the client config. From an MCP client (or `tests/mcp`), call `search_products` with the same sentence,
then `recommend_product`. The result and evidence are the same as in the UI, and every call shows up in "Recent tool calls".

## 8. Honest numbers (30 s): `docs/EVALUATION.md`
Unseen LED-flood-light set: 100 % precision, 0 hallucinated values, 100 % traceability, exact costs; recall 79 %
(misses listed). Real pages: 4/4 identified, including a correct *refusal* on a page with no model number.
