"""Find attributes where sources disagree. NEVER pick a winner, only report.

Example from the brief: supplier page FAN-500 = 75 W, manufacturer datasheet = 90 W
  -> SpecConflict(attribute="power", values=[75 W @ supplier, 90 W @ datasheet], severity=HIGH)

Severity:
  CRITICAL  the disagreement changes whether a requirement is met (75 W fails ">= 80 W", 90 W passes)
  HIGH      >= 10% apart, or the attribute is a mandatory requirement
  MEDIUM    outside tolerance but < 10% apart
  LOW       text-only differences
"""
from __future__ import annotations

from collections import defaultdict

from agents.shared.schemas import ProductRecord, ProductSpecification, Requirement, Severity, SpecConflict
from verification.source_validation.reliability import reliability
from verification.specification_validation.requirements import evaluate, values_agree


def _describe(s: ProductSpecification) -> str:
    e = s.evidence
    where = e.source_type.value + (f" p.{e.page}" if e.page else "") + (f" row {e.row}" if e.row else "")
    return f"{s.value_raw} ({where})"


def _clusters(attribute: str, specs: list[ProductSpecification]) -> list[list[ProductSpecification]]:
    numeric = sorted((s for s in specs if s.value_numeric is not None), key=lambda s: s.value_numeric)
    groups: list[list[ProductSpecification]] = []
    for s in numeric:
        if groups and values_agree(attribute, groups[-1][0].value_numeric, s.value_numeric):
            groups[-1].append(s)
        else:
            groups.append([s])
    if not numeric:  # text attribute: group by normalised text
        by_text: dict[str, list[ProductSpecification]] = defaultdict(list)
        for s in specs:
            by_text[" ".join(s.value_raw.lower().split())].append(s)
        groups = list(by_text.values())
    return groups


def detect_conflicts(product: ProductRecord, requirements: list[Requirement] | None = None) -> list[SpecConflict]:
    requirements = requirements or []
    by_attr: dict[str, list[ProductSpecification]] = defaultdict(list)
    for s in product.specifications:
        by_attr[s.name].append(s)

    conflicts: list[SpecConflict] = []
    for attribute, specs in by_attr.items():
        groups = _clusters(attribute, specs)
        if len(groups) < 2:
            continue
        reqs = [r for r in requirements if r.attribute == attribute]
        outcomes = {evaluate(r, g[0]) for r in reqs for g in groups} - {None}
        numbers = [s.value_numeric for s in specs if s.value_numeric is not None]
        spread = (max(numbers) - min(numbers)) / max(abs(max(numbers)), 1e-9) if len(numbers) >= 2 else 0.0

        if len(outcomes) > 1:
            severity = Severity.CRITICAL
        elif spread >= 0.10 or any(r.mandatory for r in reqs):
            severity = Severity.HIGH
        elif numbers:
            severity = Severity.MEDIUM
        else:
            severity = Severity.LOW

        most_trusted = max(specs, key=lambda s: reliability(s.evidence))
        note = (f"Sources disagree on {attribute}: " + "; ".join(_describe(s) for s in specs)
                + f". Most authoritative source ({most_trusted.evidence.source_type.value}) says {most_trusted.value_raw}"
                + " (not applied automatically; needs review).")
        if severity == Severity.CRITICAL:
            note += " The disagreement decides whether a requirement is met."
        conflicts.append(SpecConflict(attribute=attribute, values=specs, severity=severity, note=note[:2000]))

    order = [Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM, Severity.LOW]
    return sorted(conflicts, key=lambda c: order.index(c.severity))
