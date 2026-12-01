"""Shared schemas: valid data is accepted, bad data is rejected, outputs chain between agents."""
import pytest
from pydantic import ValidationError

from agents.shared.schemas import (
    AgentExecutionResult,
    ComplianceStatus,
    CostBreakdown,
    HumanReviewRequest,
    ProcurementRequest,
    ProductRecord,
    ProductSpecification,
    RankedProduct,
    RecommendationResult,
    Requirement,
    RequirementFinding,
    ReviewReason,
    SourceEvidence,
    SpecConflict,
    SupplierQuotation,
    SupplierRecord,
    VerificationResult,
    normalize_model_number,
)


def ev(source_type="manufacturer_datasheet", **kw):
    kw.setdefault("url", "https://maker.example/fan500.pdf")
    return SourceEvidence(source_type=source_type, **kw)


def fan_request(**overrides):
    data = dict(
        product_name="Industrial fan",
        quantity=100,
        budget_per_unit=2000,
        min_warranty_months=36,
        requirements=[Requirement(attribute="Energy Star Rating", operator=">=", value=5)],
    )
    data.update(overrides)
    return ProcurementRequest(**data)


# ------------------------------------------------------------ ProcurementRequest


def test_brief_example_request_is_valid():
    req = fan_request()
    assert req.id.startswith("req_")
    assert req.requirements[0].attribute == "energy_star_rating"  # normalised
    assert req.effective_unit_budget == 2000
    assert req.priorities[0].value == "best_value"


@pytest.mark.parametrize("bad", [{"quantity": 0}, {"quantity": -5}, {"budget_per_unit": 0}, {"currency": "rupees"}])
def test_request_rejects_invalid_numbers(bad):
    with pytest.raises(ValidationError):
        fan_request(**bad)


def test_request_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        fan_request(quantitty=5)  # typo must not be silently ignored


def test_request_rejects_contradictory_budgets():
    with pytest.raises(ValidationError, match="disagree"):
        fan_request(budget_per_unit=2000, total_budget=100_000)  # 100 × 2000 = 200,000


def test_total_budget_gives_unit_budget():
    req = fan_request(budget_per_unit=None, total_budget=150_000)
    assert req.effective_unit_budget == 1500


def test_numeric_operator_needs_number():
    with pytest.raises(ValidationError, match="numeric"):
        Requirement(attribute="power", operator=">=", value="high")


# ------------------------------------------------------------ evidence


def test_evidence_must_be_traceable():
    with pytest.raises(ValidationError, match="url, document_id or document_name"):
        SourceEvidence(source_type="supplier_website")


def test_evidence_rejects_non_http_url():
    with pytest.raises(ValidationError):
        ev(url="javascript:alert(1)")


def test_evidence_gets_default_reliability():
    assert ev().reliability == 0.95
    assert ev("web_search").reliability == 0.4


def test_sample_data_is_always_marked_synthetic():
    assert SourceEvidence(source_type="sample_data").is_synthetic is True


# ------------------------------------------------------------ products


@pytest.mark.parametrize("raw", ["FAN-500", "fan 500", "Fan_500", "fan.500"])
def test_model_numbers_normalise_to_same_key(raw):
    assert normalize_model_number(raw) == "FAN500"


def test_product_keeps_conflicting_specs_with_their_own_evidence():
    supplier = ProductSpecification(name="power", value_raw="75W", value_numeric=75, unit="W",
                                    evidence=ev("supplier_website", url="https://shop.example/fan500"))
    datasheet = ProductSpecification(name="Power", value_raw="90 W", value_numeric=90, unit="W", evidence=ev())
    product = ProductRecord(manufacturer_name="Acme", model_number="FAN-500",
                            product_name="Acme FAN-500", specifications=[supplier, datasheet])
    powers = product.specs_named("power")
    assert [s.value_numeric for s in powers] == [75, 90]
    assert {s.evidence.source_type.value for s in powers} == {"supplier_website", "manufacturer_datasheet"}
    assert all(s.product_id == product.id for s in powers)


def test_product_output_feeds_next_agent_unchanged():
    """Round-trip through JSON (what agents/MCP exchange) loses nothing."""
    product = ProductRecord(manufacturer_name="Acme", model_number="FAN-500", product_name="Fan",
                            specifications=[ProductSpecification(name="power", value_raw="90 W", evidence=ev())])
    again = ProductRecord.model_validate_json(product.model_dump_json())
    assert again == product


def test_invalid_gstin_rejected():
    with pytest.raises(ValidationError):
        SupplierRecord(name="Shop", gstin="NOT-A-GSTIN")
    assert SupplierRecord(name="Shop", gstin="27AAPFU0939F1ZV").gstin


def test_quotation_missing_charges_stay_unknown_not_zero():
    q = SupplierQuotation(product_id="prd_x", supplier_id="sup_x", unit_price=1850,
                          evidence=ev("supplier_quotation"))
    assert q.delivery_charge is None
    assert q.tax_rate_percent is None


def test_cost_breakdown_reports_missing_parts():
    cb = CostBreakdown(quantity=100, base_price=185000, total_known_cost=185000, unit_cost=1850,
                       missing_components=["tax", "delivery_charge"])
    assert cb.is_complete is False


# ------------------------------------------------------------ results


def test_conflict_needs_at_least_two_values():
    one = ProductSpecification(name="power", value_raw="90 W", evidence=ev())
    with pytest.raises(ValidationError):
        SpecConflict(attribute="power", values=[one])


def test_review_reasons_force_human_review():
    v = VerificationResult(product_id="prd_x", model_match="exact", identity_verified=True,
                           confidence=0.6, review_reasons=[ReviewReason.CONFLICTING_SPECIFICATIONS])
    assert v.needs_human_review is True


def test_finding_without_evidence_must_be_unknown():
    with pytest.raises(ValidationError, match="evidence"):
        RequirementFinding(attribute="power", requirement=">= 80 W", mandatory=True,
                           status=ComplianceStatus.COMPLIANT)
    unknown = RequirementFinding(attribute="power", requirement=">= 80 W", mandatory=True,
                                 status=ComplianceStatus.UNKNOWN)
    assert unknown.status == ComplianceStatus.UNKNOWN


def test_provisional_recommendation_requires_review():
    rec = RecommendationResult(
        request_id="req_x", status="provisional", priorities=["best_value"], confidence=0.55,
        recommended=RankedProduct(rank=1, product_id="prd_x", total_score=72), explanation="...",
    )
    assert rec.needs_human_review is True


def test_no_eligible_product_cannot_recommend_one():
    with pytest.raises(ValidationError):
        RecommendationResult(
            request_id="req_x", status="no_eligible_product", priorities=["best_value"], confidence=0.9,
            recommended=RankedProduct(rank=1, product_id="prd_x", total_score=50), explanation="...",
        )


def test_confidence_must_be_between_0_and_1():
    with pytest.raises(ValidationError):
        VerificationResult(product_id="p", model_match="exact", identity_verified=True, confidence=1.5)


# ------------------------------------------------------------ agent envelope


def test_failed_run_must_report_errors():
    with pytest.raises(ValidationError):
        AgentExecutionResult[ProductRecord](agent_name="product_discovery", status="failed")


def test_agent_envelope_round_trips_typed_output():
    product = ProductRecord(manufacturer_name="Acme", model_number="FAN-500", product_name="Fan")
    review = HumanReviewRequest(entity_type="product", entity_id=product.id,
                                reason="unknown_model", description="Model not on maker site")
    run = AgentExecutionResult[ProductRecord](agent_name="product_discovery", status="partial",
                                              output=product, confidence=0.5, human_reviews=[review])
    again = AgentExecutionResult[ProductRecord].model_validate_json(run.model_dump_json())
    assert isinstance(again.output, ProductRecord)
    assert again.human_reviews[0].reason == ReviewReason.UNKNOWN_MODEL
