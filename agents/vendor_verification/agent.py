"""Vendor Verification Agent.

Input : VendorInput (suppliers [+ their quotations as history evidence])
Output: VendorReport: one VendorAssessment per supplier.

Each check reports ONE of: verified / partial / failed / unavailable, never more than the
evidence supports:
  gst            GSTIN format + check character + state code vs stated location   -> partial or failed
                 (active registration needs the GST portal: not integrated, so never "verified")
  registration   listed as a GeM seller (evidence from a GeM listing)            -> verified
  experience     price history on file across products                           -> partial (count only)
  licensing, financial, safety, legal_records: no data source                    -> unavailable, with how to obtain
Review is requested only for real problems (an invalid GSTIN, or no identity check possible at all),
not merely because optional checks are unavailable. Otherwise every supplier would be flagged.
"""
from __future__ import annotations

from agents.shared.base_agent import BaseAgent, RunContext
from agents.shared.schemas import (
    ReviewReason,
    Severity,
    SourceType,
    SupplierRecord,
    VendorAssessment,
    VendorCheck,
    VendorInput,
    VendorReport,
)
from verification.source_validation.gstin import state_from_location, validate_gstin

UNAVAILABLE_HOW = {
    "licensing": "no licence registry integrated; ask the supplier for trade licence / dealership certificate",
    "financial": "no financial data source integrated; request audited statements or a credit report",
    "safety": "no safety records integrated; request ISI/BIS or safety certifications for the products",
    "legal_records": "no court/legal records search integrated; check public court records manually if needed",
}


def assess_supplier(s: SupplierRecord, quotes: list) -> VendorAssessment:
    quote_count, product_count = len(quotes), len({q.product_id for q in quotes})
    checks: list[VendorCheck] = []
    score_parts: list[float] = []
    summary: list[str] = []

    # --- GST identity
    gst_status = None
    if s.gstin:
        g = validate_gstin(s.gstin)
        stated_state = state_from_location(s.location)
        problems = list(g.problems)
        if g.state and stated_state and g.state != stated_state:
            problems.append(f"GSTIN is from {g.state} but the supplier's location is {s.location} ({stated_state})")
        evidence = [e for e in s.evidence if e.excerpt and s.gstin in e.excerpt] or s.evidence[:1]
        if problems:
            gst_status = "failed"
            checks.append(VendorCheck(check="gst", status="failed", evidence=evidence, note="; ".join(problems)))
            summary.append("GSTIN check FAILED")
        else:
            gst_status = "partial"
            entity = f", {g.entity_type}" if g.entity_type else ""
            loc = f", matches stated location ({stated_state})" if stated_state else ""
            checks.append(VendorCheck(check="gst", status="partial", evidence=evidence,
                                      note=f"GSTIN well-formed with a valid check character; issued in {g.state}{entity}{loc}. "
                                           "Active registration NOT confirmed (GST portal lookup not integrated)."))
            score_parts.append(0.7)
            summary.append("GSTIN structurally valid")
    else:
        checks.append(VendorCheck(check="gst", status="unavailable", note="no GSTIN on record; ask the supplier for it"))
        summary.append("no GSTIN")

    # --- GeM registration
    # A GeM listing by this seller (its own record or one of its GeM price observations) is evidence.
    gem_evidence = [e for e in [*s.evidence, *(q.evidence for q in quotes)] if e.source_type == SourceType.GEM]
    if gem_evidence:
        checks.append(VendorCheck(check="registration", status="verified", evidence=gem_evidence[:3],
                                  note=f"listed as a seller on the Government e-Marketplace"
                                       f"{' (seller id ' + s.gem_seller_id + ')' if s.gem_seller_id else ''}"))
        score_parts.append(0.85)
        summary.append("GeM seller")
    else:
        attest = [e for e in s.evidence if e.source_type == SourceType.USER_INPUT and (e.excerpt or "").startswith("review:")]
        if attest:
            checks.append(VendorCheck(check="registration", status="verified", evidence=attest[-1:],
                                      note=f"confirmed by a human reviewer: {attest[-1].excerpt[len('review: '):]}"))
            score_parts.append(0.8)
            summary.append("confirmed by reviewer")
        else:
            checks.append(VendorCheck(check="registration", status="unavailable",
                                      note="no marketplace or registry listing on file"))

    # --- experience (only what our own records show)
    if quote_count:
        checks.append(VendorCheck(check="experience", status="partial",
                                  note=f"{quote_count} price observation(s) across {product_count} product(s) on file; "
                                       "this shows activity, not project track record"))
    else:
        checks.append(VendorCheck(check="experience", status="unavailable", note="no history on file"))

    for check, how in UNAVAILABLE_HOW.items():
        checks.append(VendorCheck(check=check, status="unavailable", note=how))

    if gst_status == "failed":
        reliability = 0.1  # an invalid tax id is a serious red flag
    elif score_parts:
        # combine independent identity signals (noisy-OR), but cap: most checks are unavailable
        miss = 1.0
        for p in score_parts:
            miss *= 1 - p
        reliability = round(min(0.9, 1 - miss), 3)
    else:
        reliability = None  # nothing we could check: don't pretend to know

    reasons: list[ReviewReason] = []
    if gst_status == "failed" or reliability is None:
        reasons.append(ReviewReason.UNVERIFIED_SUPPLIER)
    determinate = sum(c.status != "unavailable" for c in checks)
    confidence = round(min(0.95, 0.3 + 0.2 * determinate), 3)
    return VendorAssessment(supplier_id=s.id, supplier_name=s.name, checks=checks, reliability_score=reliability,
                            confidence=confidence, review_reasons=reasons, summary="; ".join(summary))


class VendorVerificationAgent(BaseAgent[VendorInput, VendorReport]):
    name = "vendor_verification"
    input_model = VendorInput

    def execute(self, data: VendorInput, ctx: RunContext) -> VendorReport:
        results = []
        for s in data.suppliers:
            a = assess_supplier(s, [q for q in data.quotations if q.supplier_id == s.id])
            results.append(a)
            if a.needs_human_review:
                failed = [c.note for c in a.checks if c.status == "failed"]
                ctx.review(entity_type="supplier", entity_id=s.id, reason=ReviewReason.UNVERIFIED_SUPPLIER,
                           severity=Severity.HIGH if failed else Severity.MEDIUM,
                           description=f"{s.name}: " + ("; ".join(failed) if failed else
                                                         "identity could not be checked (no GSTIN and no registry listing)"),
                           details={"assessment_id": a.id})
        ctx.confidence = sum(r.confidence for r in results) / len(results)
        return VendorReport(results=results,
                            unverified_supplier_ids=[r.supplier_id for r in results if r.needs_human_review])
