"""Procurement Orchestrator: coordinates the specialist agents. It does no specialist work itself.

    discovery -> verification -> compliance -> bid comparison -> vendor verification
              -> delivery risk -> recommendation

Responsibilities (from the brief):
* decide which agents run, and pass each agent's structured output to the next
* keep execution state: a StepSummary per agent with run ids, status, timings
* handle failures: retry ONCE when an agent reports a retryable error; continue
  without OPTIONAL steps (verification), stop when a REQUIRED step fails
* collect every human-review request raised along the way
The same orchestrator serves the HTTP API and the MCP server.
"""
from __future__ import annotations

from datetime import datetime

from agents.bid_comparison.agent import BidComparisonAgent
from agents.compliance.agent import ComplianceAgent
from agents.delivery_risk.agent import DeliveryRiskAgent
from agents.product_discovery.agent import ProductDiscoveryAgent
from agents.product_verification.agent import ProductVerificationAgent
from agents.recommendation.agent import RecommendationAgent
from agents.vendor_verification.agent import VendorVerificationAgent
from agents.shared.base_agent import BaseAgent, RunLogger
from agents.shared.schemas import (
    AgentExecutionResult,
    AnalysisInput,
    AnalysisResult,
    ComparisonResult,
    DiscoveryInput,
    StepSummary,
)
from data_sources.registry import SourceRegistry


class ProcurementOrchestrator:
    def __init__(self, registry: SourceRegistry | None = None, run_logger: RunLogger | None = None, max_retries: int = 1):
        self.registry = registry
        self.max_retries = max_retries
        self.discovery = ProductDiscoveryAgent(registry, run_logger) if registry else None
        self.verification = ProductVerificationAgent(run_logger)
        self.compliance = ComplianceAgent(run_logger)
        self.comparison = BidComparisonAgent(run_logger)
        self.vendor = VendorVerificationAgent(run_logger)
        self.delivery = DeliveryRiskAgent(run_logger)
        self.recommendation = RecommendationAgent(run_logger)

    # ------------------------------------------------------------------ plumbing

    def _call(self, agent: BaseAgent, payload, request_id: str, steps: list[StepSummary]) -> AgentExecutionResult:
        attempts = 0
        while True:
            attempts += 1
            result = agent.run(payload, request_id=request_id)
            retryable = result.status == "failed" and any(e.retryable for e in result.errors)
            if not retryable or attempts > self.max_retries:
                break
        steps.append(StepSummary(agent=agent.name, run_id=result.run_id, status=result.status, attempts=attempts,
                                 confidence=result.confidence, duration_ms=result.duration_ms,
                                 error_codes=[e.code for e in result.errors]))
        return result

    # ------------------------------------------------------------------ public API

    def discover(self, data: DiscoveryInput) -> AgentExecutionResult:
        if self.discovery is None:
            raise RuntimeError("orchestrator was created without a source registry")
        steps: list[StepSummary] = []
        return self._call(self.discovery, data, data.request.id, steps)

    def analyse(self, data: AnalysisInput, as_of: datetime | None = None) -> AnalysisResult:
        req = data.request
        steps: list[StepSummary] = []
        runs: list[AgentExecutionResult] = []

        # 1. verification: optional. Recommendation can work without it, but notes the gap.
        ver = self._call(self.verification, {"products": data.products, "quotations": data.quotations,
                                             "request": req, "as_of": as_of}, req.id, steps)
        runs.append(ver)

        # 2. compliance: REQUIRED (we never recommend without checking requirements).
        comp = self._call(self.compliance, {"request": req, "products": data.products,
                                            "quotations": data.quotations}, req.id, steps)
        runs.append(comp)
        if comp.output is None:
            return self._finish(req.id, "failed", steps, runs, ver, comp)

        # 3. comparison over ALL quotes (the recommender shows rejected-but-cheaper options too).
        if data.quotations:
            cmp_ = self._call(self.comparison, {"request": req, "quotations": data.quotations, "as_of": as_of}, req.id, steps)
            runs.append(cmp_)
            comparison = cmp_.output
        else:
            cmp_ = None
            steps.append(StepSummary(agent=self.comparison.name, status="skipped", note="no price observations"))
            comparison = None
        if comparison is None:  # no prices at all: the recommender will reject every option for "no comparable price"
            comparison = ComparisonResult(request_id=req.id, currency=req.currency, quantity=req.quantity,
                                          rows=[], confidence=0.0)

        # 4-5. vendor checks and delivery risk: optional (the recommender works without them, with less confidence).
        quoted_suppliers = {q.supplier_id for q in data.quotations}
        suppliers = [s for s in data.suppliers if s.id in quoted_suppliers]
        ven = dlv = None
        if suppliers:
            ven = self._call(self.vendor, {"suppliers": suppliers, "quotations": data.quotations}, req.id, steps)
            runs.append(ven)
        if data.quotations:
            dlv = self._call(self.delivery, {"request": req, "quotations": data.quotations, "as_of": as_of,
                                             "updates": data.delivery_updates}, req.id, steps)
            runs.append(dlv)

        # 6. recommendation: REQUIRED.
        rec = self._call(self.recommendation, {
            "request": req, "products": data.products, "compliance": comp.output, "comparison": comparison,
            "verification": ver.output, "suppliers": data.suppliers, "budget_is_hard_limit": data.budget_is_hard_limit,
            "vendor_assessments": ven.output.results if ven and ven.output else [],
            "delivery_risks": dlv.output.results if dlv and dlv.output else [],
        }, req.id, steps)
        runs.append(rec)
        if rec.output is None:
            return self._finish(req.id, "failed", steps, runs, ver, comp, cmp_, ven=ven, dlv=dlv)

        needs_review = any(r.human_reviews for r in runs) or rec.output.status != "recommended"
        return self._finish(req.id, "completed_with_review" if needs_review else "completed",
                            steps, runs, ver, comp, cmp_, rec, ven, dlv)

    @staticmethod
    def _finish(request_id, status, steps, runs, ver=None, comp=None, cmp_=None, rec=None, ven=None, dlv=None) -> AnalysisResult:
        return AnalysisResult(
            request_id=request_id, status=status, steps=steps,
            verification=ver.output if ver else None, compliance=comp.output if comp else None,
            comparison=cmp_.output if cmp_ else None, recommendation=rec.output if rec else None,
            vendors=ven.output if ven else None, delivery=dlv.output if dlv else None,
            human_reviews=[h for r in runs for h in r.human_reviews],
            run_ids={r.agent_name: r.run_id for r in runs},
        )
