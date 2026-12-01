"""How much do we trust a product's identity, given WHERE it was found?"""
from __future__ import annotations

from agents.shared.schemas import DEFAULT_RELIABILITY, ProductRecord, SourceEvidence, SourceType

OFFICIAL = {SourceType.MANUFACTURER_WEBSITE, SourceType.MANUFACTURER_DATASHEET, SourceType.CERTIFICATION}


def all_evidence(product: ProductRecord) -> list[SourceEvidence]:
    return [*product.sources, *(s.evidence for s in product.specifications)]


def reliability(e: SourceEvidence) -> float:
    return e.reliability if e.reliability is not None else DEFAULT_RELIABILITY[e.source_type]


def identity_confidence(product: ProductRecord) -> tuple[float, list[SourceType], bool]:
    """Noisy-OR over DISTINCT source types: independent sources agreeing raises confidence.

    P(identity wrong) = product of (1 - best reliability of each source type).
    Two listings on the same kind of site count once (they may copy each other).
    Without any official manufacturer source, confidence is capped at 0.8.
    """
    best_by_type: dict[SourceType, float] = {}
    for e in all_evidence(product):
        best_by_type[e.source_type] = max(best_by_type.get(e.source_type, 0.0), reliability(e))
    miss = 1.0
    for r in best_by_type.values():
        miss *= 1 - r
    confidence = min(0.99, 1 - miss)
    official = bool(OFFICIAL & best_by_type.keys())
    if not official:
        confidence = min(confidence, 0.8)
    return round(confidence, 3), sorted(best_by_type, key=lambda t: t.value), official
