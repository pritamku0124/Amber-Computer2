"""Scoring, the Recommendation Agent and the Procurement Orchestrator."""
from datetime import datetime, timezone

import pytest

from agents.orchestrator.orchestrator import ProcurementOrchestrator
from agents.recommendation.agent import RecommendationAgent
from agents.recommendation.scoring import combine_weights, delivery_score, performance_score, price_score
from agents.shared.base_agent import AgentFailure, BaseAgent
from agents.shared.schemas import (
    AnalysisInput,
    Priority,
    ProcurementRequest,
    ProductRecord,
    ProductSpecification,
    Requirement,
    SourceEvidence,
)
from data_sources.base import SourceQuery
from data_sources.sample_catalog import SampleCatalogAdapter

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
STAR_5 = Requirement(attribute="energy_star_rating", operator=">=", value=5, unit="star")
POWER_80 = Requirement(attribute="power", operator=">=", value=80, unit="W")


def sample():
    return SampleCatalogAdapter().search(SourceQuery(text="industrial fan"))


def fan_request(*extra, priorities=None, budget=2000):
    return ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=budget, min_warranty_months=36,
                              requirements=[STAR_5, *extra], priorities=priorities or [Priority.BEST_VALUE])


def analyse(req, found=None, **kw):
    found = found or sample()
    data = AnalysisInput(request=req, products=found.products, quotations=found.quotations, suppliers=found.suppliers, **kw)
    return ProcurementOrchestrator().analyse(data, as_of=NOW), found


def model_of(found):
    return {p.id: p.normalized_model for p in found.products}


# ------------------------------------------------------------ scoring building blocks


def test_weights_follow_priorities_and_sum_to_one():
    w = combine_weights([Priority.LOWEST_PRICE])
    assert max(w, key=w.get) == "price" and abs(sum(w.values()) - 1) < 1e-3
    mixed = combine_weights([Priority.FASTEST_DELIVERY, Priority.LOWEST_PRICE])
    assert max(mixed, key=mixed.get) == "delivery"
    assert combine_weights([]) == combine_weights([Priority.BEST_VALUE])


def test_relative_scores():
    assert price_score(1000, 1000) == 1 and price_score(2000, 1000) == 0.5
    assert delivery_score(5, 5) == 1 and delivery_score(None, 5) == 0  # unknown never helps


def test_performance_uses_least_favourable_value():
    ev = SourceEvidence(source_type="sample_data")
    p = ProductRecord(manufacturer_name="A", model_number="X", product_name="x", specifications=[
        ProductSpecification(name="power", value_raw="120 W", value_numeric=120, evidence=ev),
        ProductSpecification(name="power", value_raw="90 W", value_numeric=90, evidence=ev)])
    # conservative value 90 vs requirement 80 -> 12.5% headroom -> 0.25
    assert performance_score(p, [POWER_80]) == pytest.approx(0.25)
    assert performance_score(p, []) is None


# ------------------------------------------------------------ recommendation outcomes on sample data


def test_never_recommends_cheaper_non_compliant_product():
    result, found = analyse(fan_request())
    rec = result.recommendation
    m = model_of(found)
    # Provisional ONLY because QuickAir has no GSTIN (sample scenario 6, flagged by vendor verification).
    assert rec.status == "provisional" and m[rec.recommended.product_id] == "BLEX300"
    assert rec.recommended.provisional_reasons == ["supplier not verified (no GSTIN)"]
    assert rec.recommended.unit_cost == 1475 and rec.recommended.supplier_name.startswith("QuickAir")
    assert rec.recommended.compliance == "eligible" and rec.recommended.cost_is_complete
    rejected = {m[r.product_id]: r for r in rec.rejected}
    assert rejected["BLIF450"].unit_cost == 1450 < rec.recommended.unit_cost  # cheaper...
    assert any("energy_star_rating" in x for x in rejected["BLIF450"].reasons)  # ...but non-compliant
    assert "BL-IF450 is cheaper" in rec.explanation and "No purchase has been made" in rec.explanation
    assert rec.evidence and abs(sum(rec.weights.values()) - 1) < 1e-3


def test_no_eligible_product_with_helpful_hint():
    result, found = analyse(fan_request(POWER_80))
    rec = result.recommendation
    assert rec.status == "no_eligible_product" and rec.recommended is None
    assert len(rec.rejected) == 5 and rec.needs_human_review
    assert "If the budget can be raised: Galeon Demo Air Systems (sample) KX-600 meets every mandatory requirement" in rec.explanation
    assert result.status == "completed_with_review"


def test_soft_budget_gives_provisional_when_winner_is_unconfirmed():
    result, found = analyse(fan_request(POWER_80), budget_is_hard_limit=False)
    rec = result.recommendation
    m = model_of(found)
    ranked = [m[rec.recommended.product_id]] + [m[a.product_id] for a in rec.alternatives]
    assert set(ranked) == {"KX600", "FAN500"}
    fan = rec.recommended if m[rec.recommended.product_id] == "FAN500" else rec.alternatives[0]
    assert fan.compliance == "needs_review" and any("compliance unconfirmed" in r for r in fan.provisional_reasons)
    assert any("over budget" in d for d in fan.disadvantages)


def test_priority_changes_the_winner():
    req = fan_request(budget=3000)  # roomy budget: FAN-500, KX-600, BL-EX300 all eligible on price
    cheap = analyse(req.model_copy(update={"priorities": [Priority.LOWEST_PRICE]}))
    warranty = analyse(req.model_copy(update={"priorities": [Priority.LONGEST_WARRANTY]}))
    m = model_of(cheap[1])
    assert m[cheap[0].recommendation.recommended.product_id] == "BLEX300"
    m2 = model_of(warranty[1])
    assert m2[warranty[0].recommendation.recommended.product_id] == "KX600"  # 60-month warranty
    assert warranty[0].recommendation.recommended.warranty_months == 60


def test_missing_prices_mean_no_recommendation():
    found = sample()
    found.quotations = []
    result, _ = analyse(fan_request(), found)
    assert result.recommendation.status == "no_eligible_product"
    assert any(s.agent == "bid_comparison" and s.status == "skipped" for s in result.steps)
    assert all("no comparable price" in r.reasons for r in result.recommendation.rejected)


def test_deterministic():
    a, _ = analyse(fan_request())
    b, _ = analyse(fan_request())
    assert a.recommendation.explanation.split("Prices")[0].replace(a.recommendation.recommended.product_id, "") \
        == b.recommendation.explanation.split("Prices")[0].replace(b.recommendation.recommended.product_id, "")
    assert a.recommendation.recommended.total_score == b.recommendation.recommended.total_score


# ------------------------------------------------------------ orchestrator behaviour


def test_orchestrator_records_every_step_and_collects_reviews():
    result, _ = analyse(fan_request())
    assert [s.agent for s in result.steps] == ["product_verification", "specification_compliance", "bid_comparison",
                                               "vendor_verification", "delivery_risk", "product_recommendation"]
    assert result.vendors and result.delivery
    assert all(s.status in ("success", "partial") and s.run_id for s in result.steps)
    assert set(result.run_ids) == {s.agent for s in result.steps}
    assert result.human_reviews  # sample data has conflicts / stale prices -> reviews collected


class Flaky(BaseAgent):
    """Fails with a retryable error the first time, succeeds the second time."""
    name = "specification_compliance"

    def __init__(self, real):
        super().__init__()
        self.real, self.calls, self.input_model = real, 0, real.input_model

    def run(self, data, *, request_id=None):
        self.calls += 1
        if self.calls == 1:
            class Boom(BaseAgent):
                name, input_model = "specification_compliance", self.input_model

                def execute(self, d, ctx):
                    raise AgentFailure("SOURCE_TIMEOUT", "temporary", retryable=True)
            return Boom().run(data, request_id=request_id)
        return self.real.run(data, request_id=request_id)


def test_retryable_failure_is_retried_once():
    orch = ProcurementOrchestrator()
    orch.compliance = Flaky(orch.compliance)
    found = sample()
    result = orch.analyse(AnalysisInput(request=fan_request(), products=found.products, quotations=found.quotations), as_of=NOW)
    step = next(s for s in result.steps if s.agent == "specification_compliance")
    assert step.attempts == 2 and step.status == "success" and result.recommendation is not None


def test_required_step_failure_stops_the_pipeline():
    class Broken(BaseAgent):
        name, input_model = "specification_compliance", ProcurementOrchestrator().compliance.input_model

        def execute(self, d, ctx):
            raise AgentFailure("BUG", "not retryable")

    orch = ProcurementOrchestrator()
    orch.compliance = Broken()
    found = sample()
    result = orch.analyse(AnalysisInput(request=fan_request(), products=found.products, quotations=found.quotations), as_of=NOW)
    assert result.status == "failed" and result.recommendation is None
    assert [s.agent for s in result.steps] == ["product_verification", "specification_compliance"]
