"""Product Verification Agent.

Input : VerificationInput (products + their price observations + optional request)
Output: VerificationReport with one VerificationResult per product.

For each product it checks:
 1. Model identity: is the exact model confirmed by an official manufacturer source?
 2. Manufacturer: does an official web page's domain belong to the named manufacturer?
 3. Variants & duplicates: similar models in the same set (FAN-450 vs FAN-450E)
 4. Specification conflicts between sources (never auto-resolved)
 5. Missing information needed by the request's mandatory requirements
 6. Price freshness (stale / expired) and price outliers
and turns problems into review reasons + human-review requests.
Deterministic: same input -> same output. No LLM.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from agents.shared.base_agent import BaseAgent, RunContext
from agents.shared.schemas import (
    ReviewReason,
    Severity,
    SourceType,
    VerificationInput,
    VerificationReport,
    VerificationResult,
    utcnow,
)
from backend.app.core.config import settings
from verification.conflict_detection.detector import detect_conflicts
from verification.identity_matching.matcher import (
    companies_match,
    domain_matches_company,
    models_are_variants,
    models_match,
)
from verification.source_validation.prices import price_outliers, stale_quotations
from verification.source_validation.reliability import OFFICIAL, all_evidence, identity_confidence

PENALTY = {Severity.CRITICAL: 0.5, Severity.HIGH: 0.7, Severity.MEDIUM: 0.85, Severity.LOW: 0.95}
LOW_CONFIDENCE = 0.5


class ProductVerificationAgent(BaseAgent[VerificationInput, VerificationReport]):
    name = "product_verification"
    input_model = VerificationInput

    def execute(self, data: VerificationInput, ctx: RunContext) -> VerificationReport:
        as_of = data.as_of or utcnow()
        stale_days = data.stale_after_days or settings.price_stale_after_days
        request = data.request
        requirements = request.requirements if request else []
        mandatory_attrs = {r.attribute for r in requirements if r.mandatory}
        if request and request.min_warranty_months is not None:
            mandatory_attrs.add("warranty_months")

        results: list[VerificationResult] = []
        for idx, product in enumerate(data.products):
            notes: list[str] = []
            reasons: list[ReviewReason] = []
            evidence = all_evidence(product)
            official = [e for e in evidence if e.source_type in OFFICIAL]
            base_conf, source_types, _ = identity_confidence(product)
            confidence = base_conf

            # 1-2. identity and manufacturer
            model_match = "variant" if product.variant else ("exact" if official else "unknown")
            manufacturer_verified: bool | None = None
            web_pages = [e for e in official if e.source_type == SourceType.MANUFACTURER_WEBSITE and e.url]
            doc_urls = [e for e in official if e.url and e.source_type != SourceType.MANUFACTURER_WEBSITE]
            checkable = web_pages + doc_urls
            if checkable:
                foreign = [e for e in checkable if not domain_matches_company(urlsplit(e.url).hostname or "", product.manufacturer_name)]
                manufacturer_verified = not foreign
                for e in foreign[:3]:
                    notes.append(f"'official' source {urlsplit(e.url).hostname} does not look like "
                                 f"{product.manufacturer_name}'s own domain")
            elif official:
                notes.append("official source is an uploaded document; manufacturer not independently verifiable")
            else:
                notes.append(f"no official manufacturer source; found only in {[t.value for t in source_types]}")
            if manufacturer_verified is False:
                confidence *= 0.6
            identity_verified = model_match == "exact" and manufacturer_verified is not False
            if not identity_verified:
                reasons.append(ReviewReason.UNKNOWN_MODEL)

            # 3. variants and duplicates within this set
            duplicate_of = None
            for other in data.products[:idx]:
                if models_match(other.model_number, product.model_number):
                    if companies_match(other.manufacturer_name, product.manufacturer_name):
                        duplicate_of = other.id
                        notes.append(f"duplicate of {other.manufacturer_name} {other.model_number} ({other.id})")
                    else:
                        notes.append(f"model number {product.model_number} is also listed under "
                                     f"{other.manufacturer_name}; confirm the manufacturer")
            for other in data.products:
                if other.id != product.id and models_are_variants(other.model_number, product.model_number):
                    notes.append(f"possible variant of {other.manufacturer_name} {other.model_number}; "
                                 "variants can differ in specs, so don't mix their data")

            # 4. conflicts
            conflicts = detect_conflicts(product, requirements)
            for c in conflicts:
                confidence *= PENALTY[c.severity]
            if any(c.severity != Severity.LOW for c in conflicts):
                reasons.append(ReviewReason.CONFLICTING_SPECIFICATIONS)

            # 5. missing information
            present = {s.name for s in product.specifications}
            missing = sorted(a for a in mandatory_attrs if a not in present)
            quotes = [q for q in data.quotations if q.product_id == product.id]
            if not quotes:
                missing.append("price")
            for _ in [a for a in missing if a != "price"]:
                confidence *= 0.75
            if any(a != "price" for a in missing):
                reasons.append(ReviewReason.MISSING_MANDATORY_INFO)

            # 6. prices
            stale = stale_quotations(quotes, as_of, stale_days)
            notes += [f"quotation {qid}: {why}" for qid, why in stale.items()]
            notes += [f"quotation {qid}: {why}" for qid, why in price_outliers(quotes).items()]
            if stale:
                confidence *= 0.9
                reasons.append(ReviewReason.STALE_PRICE)

            confidence = round(max(0.0, min(1.0, confidence)), 3)
            if confidence < LOW_CONFIDENCE:
                reasons.append(ReviewReason.LOW_CONFIDENCE)

            result = VerificationResult(
                product_id=product.id, model_match=model_match, manufacturer_verified=manufacturer_verified,
                identity_verified=identity_verified, conflicts=conflicts, missing_fields=missing,
                stale_quotation_ids=list(stale), duplicate_of=duplicate_of, evidence=official[:10],
                notes=notes, confidence=confidence, review_reasons=list(dict.fromkeys(reasons)),
            )
            results.append(result)
            self._raise_reviews(ctx, product, result)

        verified = sum(1 for r in results if r.identity_verified and not r.needs_human_review)
        ctx.confidence = sum(r.confidence for r in results) / len(results)
        return VerificationReport(
            request_id=request.id if request else None, as_of=as_of, results=results,
            verified_count=verified, needs_review_count=sum(r.needs_human_review for r in results),
        )

    @staticmethod
    def _raise_reviews(ctx: RunContext, product, result: VerificationResult) -> None:
        label = f"{product.manufacturer_name} {product.model_number}"
        for c in result.conflicts:
            if c.severity == Severity.LOW:
                continue
            ctx.review(entity_type="product", entity_id=product.id, reason=ReviewReason.CONFLICTING_SPECIFICATIONS,
                       severity=c.severity, description=f"{label}: {c.note}",
                       details={"attribute": c.attribute, "verification_id": result.id,
                                "values": [{"value": s.value_raw, "source": s.evidence.source_type.value,
                                            "url": s.evidence.url, "document": s.evidence.document_name,
                                            "page": s.evidence.page} for s in c.values]})
        simple = {
            ReviewReason.UNKNOWN_MODEL: (Severity.MEDIUM, f"{label}: exact model/manufacturer not confirmed by an official source"),
            ReviewReason.MISSING_MANDATORY_INFO: (Severity.HIGH, f"{label}: missing {[m for m in result.missing_fields if m != 'price']}"),
            ReviewReason.STALE_PRICE: (Severity.MEDIUM, f"{label}: {len(result.stale_quotation_ids)} stale/expired price(s)"),
        }
        for reason in result.review_reasons:
            if reason in simple:
                severity, text = simple[reason]
                ctx.review(entity_type="product", entity_id=product.id, reason=reason, severity=severity,
                           description=text, details={"verification_id": result.id})
