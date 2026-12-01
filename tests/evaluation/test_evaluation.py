"""Regression guard for the evaluation (offline part).

Two kinds of checks:
* GUARANTEES that must always hold (no hallucinated values, full traceability, exact costs,
  never recommending a non-compliant product).
* FLOORS at the last measured accuracy (docs/EVALUATION.md): a change may improve them, not lower them.
"""
import pytest

from scripts.run_evaluation import evaluate_synthetic


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    return evaluate_synthetic(tmp_path_factory.mktemp("eval_docs"))


def test_guarantees(result):
    assert result["extraction"]["unsupported_values"] == 0  # every value is in its quoted source line
    assert result["extraction"]["precision"] == 1.0  # nothing extracted wrongly
    assert result["traceability"]["rate"] == 1.0
    assert result["cost"]["accuracy"] == 1.0
    assert result["recommendation"]["non_compliant_product_recommended"] is False
    assert result["injection_flagged"] == "1/1"
    assert result["identification"]["distinct_products_after_merge"] == result["identification"]["distinct_products_truth"]
    assert result["conflicts"]["expected_missed"] == [] and result["conflicts"]["unexpected"] == []


def test_accuracy_floors(result):
    assert result["extraction"]["recall"] >= 0.786
    assert result["quotations"]["field_accuracy"] == 1.0
    assert result["compliance"]["verdict_accuracy"] >= 0.8
    assert result["recommendation"]["correct"] is True
