"""Measure the system on data it was not developed on, and write docs/EVALUATION.md.

    .venv\\Scripts\\python.exe scripts\\run_evaluation.py            # everything (needs internet for real pages)
    .venv\\Scripts\\python.exe scripts\\run_evaluation.py --offline  # skip the live real-page part

Parts:
  A. Synthetic unseen set (LED flood lights): extraction, identification, quotation parsing, merging,
     compliance, conflicts, cost, recommendation, traceability, hallucination, injection handling.
  B. Real public product pages (live): identification and spec extraction vs hand labels.
  C. Performance: response time of the full pipeline (sample catalogue), per agent.
  D. MCP reliability: real stdio subprocess, valid and invalid tool calls.
Every number in the report is MEASURED by this script; nothing is estimated.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.orchestrator.orchestrator import ProcurementOrchestrator  # noqa: E402
from agents.product_discovery.merge import merge_catalog  # noqa: E402
from agents.shared.schemas import AnalysisInput, DiscoveryInput, ProcurementRequest, SupplierRecord  # noqa: E402
from data_sources.base import SourceQuery  # noqa: E402
from data_sources.http import SafeFetcher  # noqa: E402
from data_sources.manufacturers.website import ManufacturerWebsiteAdapter  # noqa: E402
from data_sources.registry import SourceRegistry  # noqa: E402
from data_sources.sample_catalog import SampleCatalogAdapter  # noqa: E402
from data_sources.suppliers.website import SupplierWebsiteAdapter  # noqa: E402
from document_processing.extraction.document_extractor import extract_document  # noqa: E402
from tests.evaluation import dataset as D  # noqa: E402

AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)


def value_matches(truth, spec) -> bool:
    if isinstance(truth, str):  # e.g. a range: raw text must contain it
        return truth.replace(" ", "") in spec.value_raw.replace(" ", "")
    return spec.value_numeric is not None and abs(spec.value_numeric - truth) <= 0.01 * abs(truth) + 1e-9


def score_specs(truth: dict, specs: list) -> dict:
    """Recall: truth values found. Precision: extracted values that are correct.
    Unsupported: extracted values whose quoted source line does not contain them (hallucination check)."""
    correct, wrong, extra, unsupported, missed = 0, [], [], [], []
    by_attr: dict[str, list] = {}
    for s in specs:
        by_attr.setdefault(s.name, []).append(s)
    for attr, t in truth.items():
        if any(value_matches(t, s) for s in by_attr.get(attr, [])):
            correct += 1
        else:
            missed.append(attr)
    for attr, ss in by_attr.items():
        for s in ss:
            if attr not in truth:
                extra.append(f"{attr}={s.value_raw}")
            elif not value_matches(truth[attr], s):
                wrong.append(f"{attr}={s.value_raw} (truth {truth[attr]})")
            if not s.evidence.excerpt or s.value_raw.lower().replace(" ", "") not in s.evidence.excerpt.lower().replace(" ", ""):
                unsupported.append(f"{attr}={s.value_raw}")
    extracted = sum(len(v) for v in by_attr.values())
    return {"truth": len(truth), "correct": correct, "extracted": extracted, "missed": missed,
            "wrong": wrong, "extra": extra, "unsupported": unsupported}


def ratio(a, b):
    return round(a / b, 3) if b else None


# ---------------------------------------------------------------- A. synthetic unseen set

def evaluate_synthetic(folder: Path) -> dict:
    t0 = time.perf_counter()
    docs = D.generate_documents(folder)
    products, suppliers, quotes, warnings_by_doc, extraction = [], [], [], {}, {}
    identity_ok, injection_ok = 0, 0
    for name in D.DATASHEETS:
        r = extract_document(docs[name], kind="datasheet", document_id=f"eval_{name}", document_name=name, synthetic=True)
        warnings_by_doc[name] = r.warnings
        p = r.products[0] if r.products else None
        if p and (p.manufacturer_name, p.normalized_model) == D.TRUTH_DATASHEET_IDENTITY[name]:
            identity_ok += 1
        extraction[name] = score_specs(D.TRUTH_DATASHEET_SPECS[name], p.specifications if p else [])
        if name in D.TRUTH_INJECTION_DOCS and any("instruction-like" in w for w in r.warnings):
            injection_ok += 1
        products += r.products
    northwind = SupplierRecord(name=D.NORTHWIND, gstin=D.NORTHWIND_GSTIN, location="Mumbai, Maharashtra")
    southgate = SupplierRecord(name=D.SOUTHGATE, location="Chennai, Tamil Nadu")
    for path, supplier in ((docs["northwind_quote.xlsx"], northwind), (docs["southgate_quote.pdf"], southgate)):
        r = extract_document(path, kind="quotation", document_id=f"eval_{path.name}", document_name=path.name,
                             supplier=supplier, synthetic=True)
        products += r.products
        suppliers += r.suppliers or [supplier]
        quotes += r.quotations
    extract_ms = (time.perf_counter() - t0) * 1000

    # quotation field accuracy
    pid_model = {p.id: p.normalized_model for p in products}
    sid_name = {s.id: s.name for s in suppliers}
    q_fields_ok, q_fields_total, q_found, q_errors = 0, 0, 0, []
    for (model, sup), truth in D.TRUTH_QUOTES.items():
        q = next((q for q in quotes if pid_model.get(q.product_id) == model and sid_name.get(q.supplier_id) == sup), None)
        if q is None:
            q_errors.append(f"missing quote {model}@{sup}")
            q_fields_total += len(truth)
            continue
        q_found += 1
        got = {"unit_price": q.unit_price, "tax": q.tax_rate_percent, "delivery_charge": q.delivery_charge,
               "delivery_days": q.delivery_days, "warranty_months": q.warranty_months}
        for k, v in truth.items():
            q_fields_total += 1
            if got[k] == v:
                q_fields_ok += 1
            else:
                q_errors.append(f"{model}@{sup}.{k}: got {got[k]}, truth {v}")

    # merge + full pipeline
    merged, merged_suppliers, merged_quotes = merge_catalog(products, suppliers, quotes)
    merged_products = [p for p, _ in merged]
    request = ProcurementRequest(**D.REQUEST)
    t1 = time.perf_counter()
    analysis = ProcurementOrchestrator().analyse(AnalysisInput(
        request=request, products=merged_products, quotations=merged_quotes, suppliers=merged_suppliers), as_of=AS_OF)
    pipeline_ms = (time.perf_counter() - t1) * 1000
    model_of = {p.id: p.normalized_model for p in merged_products}

    verdict = {True: "eligible", None: "needs_review", False: "rejected"}
    got_verdicts = {model_of[r.product_id]: verdict[r.mandatory_passed] for r in analysis.compliance.results}
    verdict_ok = sum(got_verdicts.get(m) == v for m, v in D.TRUTH_VERDICT.items())
    got_conflicts = {(model_of[v.product_id], c.attribute) for v in analysis.verification.results for c in v.conflicts}

    cost_ok, cost_total, cost_errors = 0, 0, []
    for row in analysis.comparison.rows:
        key = (model_of[row.product_id], sid_name.get(row.supplier_id) or next(
            (s.name for s in merged_suppliers if s.id == row.supplier_id), "?"))
        if key not in D.TRUTH_UNIT_COST:
            continue
        cost_total += 1
        truth = D.TRUTH_UNIT_COST[key]
        got = row.breakdown.unit_cost if row.breakdown and row.breakdown.is_complete else None
        if (truth is None and got is None) or (truth is not None and got is not None and abs(got - truth) < 0.005):
            cost_ok += 1
        else:
            cost_errors.append(f"{key}: got {got}, truth {truth}")

    rec = analysis.recommendation
    rec_model = model_of.get(rec.recommended.product_id) if rec and rec.recommended else None
    non_compliant_recommended = rec_model is not None and D.TRUTH_VERDICT.get(rec_model) == "rejected"

    # traceability: every decided finding + every recommendation evidence points to a document/page/row or URL
    decided = [e for r in analysis.compliance.results for f in r.findings if f.status.value != "unknown" for e in f.evidence]
    decided += list(rec.evidence if rec else [])
    traceable = sum(bool((e.url or e.document_id or e.document_name) and (e.page or e.row or e.url or e.source_type.value == "user_input"))
                    for e in decided)

    all_scores = list(extraction.values())
    return {
        "documents": len(docs),
        "extraction": {
            "per_document": extraction,
            "recall": ratio(sum(s["correct"] for s in all_scores), sum(s["truth"] for s in all_scores)),
            "precision": ratio(sum(s["extracted"] - len(s["wrong"]) - len(s["extra"]) for s in all_scores),
                               sum(s["extracted"] for s in all_scores)),
            "unsupported_values": sum(len(s["unsupported"]) for s in all_scores),
        },
        "identification": {"datasheets_correct": identity_ok, "datasheets": len(D.DATASHEETS),
                           "distinct_products_after_merge": len(merged_products),
                           "distinct_products_truth": D.TRUTH_DISTINCT_PRODUCTS},
        "quotations": {"found": q_found, "expected": len(D.TRUTH_QUOTES), "field_accuracy": ratio(q_fields_ok, q_fields_total),
                       "errors": q_errors},
        "injection_flagged": f"{injection_ok}/{len(D.TRUTH_INJECTION_DOCS)}",
        "compliance": {"verdict_accuracy": ratio(verdict_ok, len(D.TRUTH_VERDICT)), "got": got_verdicts,
                       "truth": D.TRUTH_VERDICT},
        "conflicts": {"expected_found": sorted(f"{m}.{a}" for m, a in D.TRUTH_CONFLICTS & got_conflicts),
                      "expected_missed": sorted(f"{m}.{a}" for m, a in D.TRUTH_CONFLICTS - got_conflicts),
                      "unexpected": sorted(f"{m}.{a}" for m, a in got_conflicts - D.TRUTH_CONFLICTS)},
        "cost": {"accuracy": ratio(cost_ok, cost_total), "rows_checked": cost_total, "errors": cost_errors},
        "recommendation": {"recommended": rec_model, "truth": D.TRUTH_RECOMMENDED, "correct": rec_model == D.TRUTH_RECOMMENDED,
                           "status": rec.status if rec else None,
                           "provisional_reasons": rec.recommended.provisional_reasons if rec and rec.recommended else [],
                           "non_compliant_product_recommended": non_compliant_recommended},
        "traceability": {"decided_evidence": len(decided), "traceable": traceable, "rate": ratio(traceable, len(decided))},
        "timing_ms": {"document_extraction": round(extract_ms, 1), "analysis_pipeline": round(pipeline_ms, 1)},
    }


# ---------------------------------------------------------------- B. real pages (live)

def evaluate_real() -> dict:
    fetcher = SafeFetcher(min_interval_s=2.0)
    out = []
    for page in D.REAL_PAGES:
        adapter = (ManufacturerWebsiteAdapter if page["kind"] == "manufacturer" else SupplierWebsiteAdapter)(fetcher)
        urls = {"manufacturer_urls" if page["kind"] == "manufacturer" else "supplier_urls": [page["url"]]}
        t0 = time.perf_counter()
        bare = adapter.search(SourceQuery(text="exhaust fan", **urls))  # no hints: does it identify / refuse correctly?
        ms = (time.perf_counter() - t0) * 1000
        entry = {"set": page["set"], "url": page["url"], "fetch_and_extract_ms": round(ms), "errors": [e.code for e in bare.errors]}
        if bare.errors:
            entry["status"] = "fetch failed"
            out.append(entry)
            continue
        p = bare.products[0] if bare.products else None
        if page["model"] is None:
            entry["identification"] = "correct refusal (no model on page)" if p is None else f"WRONG: invented model {p.model_number}"
            entry["identification_ok"] = p is None
        else:
            got = (p.manufacturer_name, p.model_number) if p else None
            entry["identification"] = f"{got}"
            entry["identification_ok"] = bool(p) and p.manufacturer_name.lower() == page["brand"].lower() and \
                p.normalized_model == page["model"].upper().replace("-", "").replace("/", "")
            if p is None and page.get("hint_manufacturer"):
                entry["identification"] = "needed the manufacturer hint (page names no brand)"
        if p is None and page.get("hint_manufacturer"):  # measure spec extraction with the user's hint
            hinted = adapter.search(SourceQuery(text="exhaust fan", manufacturer=page["hint_manufacturer"],
                                                model_number=page.get("hint_model"), **urls))
            p = hinted.products[0] if hinted.products else None
            bare = hinted if p else bare
        entry["specs"] = score_specs(page["specs"], p.specifications if p else [])
        prices = [q.unit_price for q in bare.quotations]
        entry["price"] = {"truth": page["price"], "got": prices[0] if prices else None,
                          "ok": (prices[0] if prices else None) == page["price"]}
        out.append(entry)

    def summary(which):
        rows = [r for r in out if r["set"] == which and "specs" in r]
        return {"pages": len([r for r in out if r["set"] == which]),
                "identification_ok": sum(r.get("identification_ok", False) for r in rows),
                "spec_recall": ratio(sum(r["specs"]["correct"] for r in rows), sum(r["specs"]["truth"] for r in rows)),
                "spec_precision": ratio(sum(r["specs"]["extracted"] - len(r["specs"]["wrong"]) - len(r["specs"]["extra"]) for r in rows),
                                        sum(r["specs"]["extracted"] for r in rows)),
                "unsupported_values": sum(len(r["specs"]["unsupported"]) for r in rows),
                "price_ok": sum(r["price"]["ok"] for r in rows)}
    return {"retrieved": datetime.now(timezone.utc).date().isoformat(), "pages": out,
            "test": summary("test"), "dev": summary("dev")}


# ---------------------------------------------------------------- C. performance

def evaluate_performance(runs: int = 20) -> dict:
    orch = ProcurementOrchestrator(SourceRegistry([SampleCatalogAdapter()]))
    request = ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=2000, min_warranty_months=36,
                                 requirements=[{"attribute": "energy_star_rating", "operator": ">=", "value": 5}])
    totals, per_agent = [], {}
    for _ in range(runs):
        t0 = time.perf_counter()
        disc = orch.discover(DiscoveryInput(request=request))
        out = disc.output
        analysis = orch.analyse(AnalysisInput(request=request, products=[d.product for d in out.products],
                                              quotations=out.quotations, suppliers=out.suppliers), as_of=AS_OF)
        totals.append((time.perf_counter() - t0) * 1000)
        for s in analysis.steps + [type("S", (), {"agent": "product_discovery", "duration_ms": disc.duration_ms})]:
            per_agent.setdefault(s.agent, []).append(s.duration_ms or 0)
    pct = lambda xs, q: round(sorted(xs)[min(len(xs) - 1, int(q * len(xs)))], 1)  # noqa: E731
    return {"runs": runs, "end_to_end_ms": {"p50": pct(totals, 0.5), "p95": pct(totals, 0.95), "max": round(max(totals), 1)},
            "per_agent_ms_p50": {a: pct(v, 0.5) for a, v in sorted(per_agent.items())},
            "note": "in-process, sample catalogue, no network, SQLite not involved; real web fetches add seconds"}


# ---------------------------------------------------------------- D. MCP reliability (real stdio subprocess)

def evaluate_mcp(tmp: Path) -> dict:
    import anyio
    from alembic import command
    from alembic.config import Config
    from mcp import Client, StdioServerParameters

    db_url = f"sqlite:///{(tmp / 'mcp_eval.db').as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"], cwd=str(tmp),
                                   env={**os.environ, "DATABASE_URL": db_url, "PYTHONPATH": str(ROOT),
                                        "SAMPLE_DATA_ENABLED": "true", "RATE_LIMIT_ENABLED": "false"})
    results: list[tuple[str, bool, float]] = []

    async def run():
        t0 = time.perf_counter()
        async with Client(params, read_timeout_seconds=120) as c:
            startup = (time.perf_counter() - t0) * 1000

            async def call(name, args, expect_error=False):
                s = time.perf_counter()
                try:
                    r = await c.call_tool(name, args)
                    ok = r.is_error == expect_error
                except Exception:
                    ok = False
                results.append((name + (" (invalid)" if expect_error else ""), ok, (time.perf_counter() - s) * 1000))
                return r

            for i in range(5):
                r = await call("search_products", {"request_text": f"Need {100 + i} industrial fans, 5 star, 3 years warranty, Rs 2000 per unit"})
                rid = r.structured_content["data"]["request_id"]
                rec = await call("recommend_product", {"request_id": rid})
                pid = rec.structured_content["data"]["recommended"]["product_id"]
                await call("get_product_sources", {"product_id": pid})
                await call("check_compliance", {"request_id": rid})
                await call("assess_delivery_risk", {"request_id": rid})
            for bad in [("recommend_product", {"request_id": "req_missing"}), ("search_products", {}),
                        ("get_product_sources", {"product_id": "prd_missing"}), ("search_products", {"quantity": 0, "product_name": "x"}),
                        ("assess_vendor", {})]:
                await call(*bad, expect_error=True)
            return startup

    startup = anyio.run(run)
    by_tool: dict[str, list] = {}
    for name, ok, ms in results:
        by_tool.setdefault(name, []).append((ok, ms))
    return {"startup_ms": round(startup), "calls": len(results), "correct": sum(ok for _, ok, _ in results),
            "reliability": ratio(sum(ok for _, ok, _ in results), len(results)),
            "per_tool": {t: {"calls": len(v), "correct": sum(o for o, _ in v),
                             "median_ms": round(statistics.median(m for _, m in v), 1)} for t, v in by_tool.items()}}


# ---------------------------------------------------------------- report

def write_report(res: dict, path: Path) -> None:
    s, r, perf, m = res["synthetic"], res.get("real"), res["performance"], res["mcp"]
    pct = lambda x: "n/a" if x is None else f"{x * 100:.0f}%"  # noqa: E731
    lines = [
        "# Evaluation results", "",
        f"Generated by `scripts/run_evaluation.py` on {res['generated']} ({res['machine']}). "
        "**Every number below is measured**, not estimated. Raw data: `docs/evaluation_results.json`.", "",
        "## A. Synthetic unseen set: LED flood lights (a category never used during development)", "",
        f"{s['documents']} generated documents (4 datasheets, 1 Excel + 1 PDF quotation), 5 products, 2 suppliers, "
        "with varied real-world phrasing. Ground truth in `tests/evaluation/dataset.py`, written from the document text "
        "before running the system.", "",
        "| Metric | Result |", "|---|---|",
        f"| Spec extraction recall (truth values found) | **{pct(s['extraction']['recall'])}** |",
        f"| Spec extraction precision (extracted values correct) | **{pct(s['extraction']['precision'])}** |",
        f"| Extracted values not supported by their quoted source line (hallucination check) | **{s['extraction']['unsupported_values']}** |",
        f"| Product identification (datasheets) | {s['identification']['datasheets_correct']}/{s['identification']['datasheets']} |",
        f"| Distinct products after merging (truth {s['identification']['distinct_products_truth']}) | {s['identification']['distinct_products_after_merge']} |",
        f"| Quotations found | {s['quotations']['found']}/{s['quotations']['expected']} |",
        f"| Quotation field accuracy | **{pct(s['quotations']['field_accuracy'])}** |",
        f"| Prompt-injection attempts flagged | {s['injection_flagged']} |",
        f"| Compliance verdict accuracy | **{pct(s['compliance']['verdict_accuracy'])}** |",
        f"| Planted conflicts detected | {len(s['conflicts']['expected_found'])}/{len(s['conflicts']['expected_found']) + len(s['conflicts']['expected_missed'])} (unexpected: {len(s['conflicts']['unexpected'])}) |",
        f"| All-in unit cost exact (or correctly incomplete) | **{pct(s['cost']['accuracy'])}** of {s['cost']['rows_checked']} quotes |",
        f"| Recommended product correct | **{'yes' if s['recommendation']['correct'] else 'NO'}** ({s['recommendation']['recommended']}, truth {s['recommendation']['truth']}; status {s['recommendation']['status']}) |",
        f"| Non-compliant product recommended | {'YES (failure)' if s['recommendation']['non_compliant_product_recommended'] else 'never'} |",
        f"| Source traceability of decided findings + recommendation evidence | **{pct(s['traceability']['rate'])}** ({s['traceability']['traceable']}/{s['traceability']['decided_evidence']}) |",
        "", "**Where it fell short (details):**", "",
    ]
    for doc, sc in s["extraction"]["per_document"].items():
        if sc["missed"] or sc["wrong"] or sc["extra"]:
            lines.append(f"- `{doc}`: missed {sc['missed'] or '-'}; wrong {sc['wrong'] or '-'}; extra {sc['extra'] or '-'}")
    for e in s["quotations"]["errors"] + s["cost"]["errors"]:
        lines.append(f"- {e}")
    mism = {k: (v, s['compliance']['truth'][k]) for k, v in s["compliance"]["got"].items() if v != s["compliance"]["truth"].get(k)}
    for k, (got, truth) in mism.items():
        lines.append(f"- compliance {k}: got **{got}**, truth **{truth}**")
    if s["recommendation"]["provisional_reasons"]:
        lines.append(f"- recommendation provisional because: {s['recommendation']['provisional_reasons']}")
    lines += ["", f"Timing: document extraction {s['timing_ms']['document_extraction']} ms, analysis pipeline {s['timing_ms']['analysis_pipeline']} ms.", ""]

    lines += ["## B. Real public product pages (live)", ""]
    if not r:
        lines += ["Not run (`--offline`).", ""]
    else:
        lines += [f"Fetched live on {r['retrieved']} through the system's own website adapters (robots.txt respected). "
                  "**Test** pages were labelled by reading the page and never used while changing code; **dev** pages were "
                  "used to find and fix extraction bugs, so their scores are optimistic.", "",
                  "| Set | Pages | Identification correct | Spec recall | Spec precision | Unsupported values | Price correct |", "|---|---|---|---|---|---|---|"]
        for which in ("test", "dev"):
            t = r[which]
            lines.append(f"| {which} | {t['pages']} | {t['identification_ok']} | {pct(t['spec_recall'])} | {pct(t['spec_precision'])} | {t['unsupported_values']} | {t['price_ok']} |")
        lines += ["", "| Page | Set | Identification | Missed | Wrong | Price (truth → got) | Time |", "|---|---|---|---|---|---|---|"]
        for p in r["pages"]:
            if "specs" not in p:
                lines.append(f"| {p['url']} | {p['set']} | {p.get('status')} {p['errors']} | | | | |")
                continue
            lines.append(f"| {p['url'].split('//')[1][:60]}… | {p['set']} | {p['identification']} | {p['specs']['missed'] or '-'} | "
                         f"{p['specs']['wrong'] or '-'} | {p['price']['truth']} → {p['price']['got']} | {p['fetch_and_extract_ms']} ms |")
        lines.append("")
    lines += ["## C. Response times (measured)", "",
              f"Full pipeline (discovery + 6 analysis agents) on the sample catalogue, {perf['runs']} runs, in-process: "
              f"**p50 {perf['end_to_end_ms']['p50']} ms, p95 {perf['end_to_end_ms']['p95']} ms**. {perf['note']}.", "",
              "| Agent | p50 ms |", "|---|---|"] + [f"| {a} | {v} |" for a, v in perf["per_agent_ms_p50"].items()] + [""]
    lines += ["## D. MCP reliability (real stdio subprocess)", "",
              f"Server start-up {m['startup_ms']} ms. {m['calls']} tool calls (valid calls must succeed, invalid calls must return "
              f"a proper tool error): **{m['correct']}/{m['calls']} correct ({pct(m['reliability'])})**.", "",
              "| Tool | Calls | Correct | Median ms |", "|---|---|---|---|"] + \
             [f"| {t} | {v['calls']} | {v['correct']} | {v['median_ms']} |" for t, v in m["per_tool"].items()] + [""]
    lines += ["## How this evaluation was run (process notes)", "",
              "- Ground truth was written from the documents/pages before the system was run on them.",
              "- The first run found one **bug**: PDF evidence for a value whose label and value sit on separate lines "
              "quoted only the label line, so the citation did not show the value. That evidence-quoting bug was fixed "
              "and the evaluation re-run (this report).",
              "- **Extraction rules were not changed after seeing test results.** Known misses on the test data "
              "(\"Input Voltage\", \"IP 65 rated\" in running text, \"Warranty Period (years): 5\", unitless "
              "\"Wattage: 350\", \"Blade Length … Millimetre\") are reported above, not tuned away. Fixing them needs a "
              "fresh test set to measure honestly.",
              "- Real pages can change; re-running may give different results. Only facts and URLs are stored.", ""]
    lines += ["## Not measured", "",
              "- The optional LLM path (no API key configured): request parsing and extraction were evaluated rules-only.",
              "- Large real catalogues and many concurrent users: these figures are for single requests on one laptop.",
              "- Accuracy of the recommendation *weights* against expert decisions (needs expert-labelled cases).", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="skip the live real-page evaluation")
    args = ap.parse_args()
    import platform
    with tempfile.TemporaryDirectory() as tmp:
        res = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
               "machine": f"{platform.system()} {platform.release()}, Python {platform.python_version()}",
               "synthetic": evaluate_synthetic(Path(tmp) / "docs"),
               "real": None if args.offline else evaluate_real(),
               "performance": evaluate_performance(),
               "mcp": evaluate_mcp(Path(tmp))}
    (ROOT / "docs" / "evaluation_results.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    write_report(res, ROOT / "docs" / "EVALUATION.md")
    print(json.dumps({k: res["synthetic"][k] for k in ("extraction", "compliance", "recommendation", "cost")}, indent=1, default=str)[:3000])
    print("real:", json.dumps({k: res["real"][k] for k in ("test", "dev")}) if res["real"] else "skipped")
    print("perf:", res["performance"]["end_to_end_ms"], "| mcp:", res["mcp"]["correct"], "/", res["mcp"]["calls"])


if __name__ == "__main__":
    main()
