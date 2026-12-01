"""Product Discovery Agent.

Input : DiscoveryInput (a validated ProcurementRequest + optional URLs)
Output: DiscoveryResult (de-duplicated products, suppliers, price observations,
        per-source summary), wrapped in AgentExecutionResult.

Responsibilities: find candidate products and where they came from.
NOT its job: judging compliance, resolving spec conflicts or ranking. Later
agents do that, using exactly this output.
"""
from __future__ import annotations

from agents.shared.base_agent import AgentFailure, BaseAgent, RunContext
from agents.shared.schemas import (
    DiscoveredProduct,
    DiscoveryInput,
    DiscoveryResult,
    ReviewReason,
    SearchLead,
    Severity,
    SourceRunSummary,
)
from data_sources.base import SourceQuery
from data_sources.registry import SourceRegistry

from .merge import identity_confidence, merge_catalog

LOW_IDENTITY_CONFIDENCE = 0.6


class ProductDiscoveryAgent(BaseAgent[DiscoveryInput, DiscoveryResult]):
    name = "product_discovery"
    input_model = DiscoveryInput

    def __init__(self, registry: SourceRegistry, run_logger=None):
        super().__init__(run_logger)
        self.registry = registry

    def build_query(self, data: DiscoveryInput) -> SourceQuery:
        req = data.request
        return SourceQuery(
            text=req.product_name,
            category=req.category,
            manufacturer_urls=data.manufacturer_urls,
            supplier_urls=data.supplier_urls,
            max_results=data.max_results,
        )

    def execute(self, data: DiscoveryInput, ctx: RunContext) -> DiscoveryResult:
        results = self.registry.search_all(self.build_query(data), only=set(data.sources) if data.sources else None)
        if not results:
            raise AgentFailure("NO_SOURCES", "no data sources are available for this search")

        summaries, products, suppliers, quotations, leads = [], [], [], [], []
        failed_sources = 0
        for r in results:
            summaries.append(SourceRunSummary(
                adapter=r.adapter, products=len(r.products), quotations=len(r.quotations), leads=len(r.leads),
                warnings=r.warnings[:20], error_codes=[e.code for e in r.errors], duration_ms=r.duration_ms))
            for e in r.errors:
                ctx.error(e.code, f"{r.adapter}: {e.message}", e.retryable)
            for w in r.warnings:
                ctx.warn(f"{r.adapter}: {w}")
            if r.errors and not (r.products or r.leads):
                failed_sources += 1
            products += r.products
            suppliers += r.suppliers
            quotations += r.quotations
            leads += [SearchLead(**lead.model_dump()) for lead in r.leads]

        if failed_sources == len(results):
            raise AgentFailure("ALL_SOURCES_FAILED", "every data source failed; see source summaries", retryable=True)

        merged, merged_suppliers, merged_quotes = merge_catalog(products, suppliers, quotations)
        discovered: list[DiscoveredProduct] = []
        for product, n_merged in merged:
            conf, types, official = identity_confidence(product)
            quotes = [q for q in merged_quotes if q.product_id == product.id]
            discovered.append(DiscoveredProduct(
                product=product, identity_confidence=conf, source_types=types, has_official_source=official,
                quotation_ids=[q.id for q in quotes],
                lowest_unit_price=min((q.unit_price for q in quotes), default=None),
                merged_from=n_merged,
            ))
            if conf < LOW_IDENTITY_CONFIDENCE:
                ctx.review(entity_type="product", entity_id=product.id, reason=ReviewReason.UNKNOWN_MODEL,
                           severity=Severity.MEDIUM,
                           description=f"{product.manufacturer_name} {product.model_number}: identity confidence "
                                       f"{conf} from {[t.value for t in types]}; confirm the model exists.")

        # Most trustworthy identities first, then cheapest known price.
        discovered.sort(key=lambda d: (-d.identity_confidence, d.lowest_unit_price or float("inf")))
        discovered = discovered[: data.max_results]

        if not discovered:
            ctx.partial = True
            ctx.warn("no matching products found; try supplying manufacturer/supplier URLs or a quotation")
            ctx.review(entity_type="agent_run", entity_id=data.request.id, reason=ReviewReason.LOW_CONFIDENCE,
                       severity=Severity.HIGH, description=f"No products found for '{data.request.product_name}'.")

        # Confidence: how trustworthy the identities are x how many sources actually worked.
        working = (len(results) - failed_sources) / len(results)
        mean_identity = sum(d.identity_confidence for d in discovered) / len(discovered) if discovered else 0.0
        ctx.confidence = mean_identity * working

        synthetic = any(d.product.is_synthetic for d in discovered)
        if synthetic:
            ctx.warn("results include SYNTHETIC sample data; do not use for real purchasing")

        return DiscoveryResult(
            request_id=data.request.id,
            products=discovered,
            suppliers=[s for s in merged_suppliers if any(q.supplier_id == s.id for q in merged_quotes)],
            quotations=[q for q in merged_quotes if any(q.product_id == d.product.id for d in discovered)],
            leads=leads,
            sources=summaries,
            contains_synthetic_data=synthetic,
        )
