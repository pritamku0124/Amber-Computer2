# Pitch deck outline (9 slides)

**1. Title.** *Procurement Intelligence: Amber's specialist procurement expert.*
Tagline: "Not just which product is best: why, where the data came from, and how sure we are."

**2. The problem.** Construction buyers compare products across manufacturer sites, GeM, dealers and PDF
quotations. Specs disagree (75 W vs 90 W), sticker prices hide GST and freight, and supplier claims go unchecked.
The result is slow decisions and expensive mistakes.

**3. What it does (one flow).** Plain-English request → discovery → verification → compliance → total cost →
vendor & delivery checks → transparent recommendation. One screenshot of the recommendation page.

**4. Trust by design.** Every value carries its source (URL / document page / sheet row). Conflicts are flagged,
never auto-resolved. Missing ≠ zero. Unknown ≠ passed. Never recommends a non-compliant product. A human reviews anything uncertain.

**5. Live demo moments.**
* "Cheaper, but rejected because 4-star and 2-year warranty."
* "₹1,690 sticker, ₹2,009 all-in, over budget."
* A reviewer confirms 90 W → the recommendation updates, with the reviewer cited as evidence.

**6. Architecture.** 7 specialist agents + orchestrator; FastAPI + PostgreSQL; React UI; **MCP server with 8 tools**,
so Amber calls the same agents without the UI. Deterministic maths; AI only for interpretation, and optional.

**7. Measured results** (`docs/EVALUATION.md`). Unseen category: 100 % precision, **0 hallucinated values**,
100 % source traceability, 100 % exact costs, correct recommendation. Real web pages: 4/4 identified (including correct
refusal), 91 % spec recall, 100 % precision. MCP: 30/30 calls correct. Full analysis about 86 ms over HTTP.

**8. Honest limits & next steps.** Real-time GST status, financial/legal checks and OCR are not yet integrated.
Recall gaps are listed (e.g. "IP 65 rated" in running text). Next: web-search integration, LLM-assisted extraction with
the same evidence checks, equivalence of different models, user accounts.

**9. Ask / impact.** Pilot with one construction firm's real RFQs. Measure hours saved per purchase and
avoided non-compliant or over-budget orders.
