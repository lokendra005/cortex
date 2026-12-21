import json
from decimal import Decimal

from benchmark import export_metrics, incremental_reduction, run_benchmark
from fixture import fixture_jobs


def test_benchmark_totals_credits_and_reduction():
    b = run_benchmark()
    assert b.rows == {"direct": 21, "whole_exact": 18, "per_company_exact": 15, "cortex": 12}
    assert {k: str(v) for k, v in b.credits.items()} == {"direct": "0.63", "whole_exact": "0.54",
                                                         "per_company_exact": "0.45", "cortex": "0.36"}
    assert b.all_equal and b.all_complete
    assert b.reduction_vs_best_baseline == Decimal("0.2000")
    assert b.savings_claim_allowed
    assert [j.job_id for j in b.runs["cortex"][3].rows] == ["A5", "A6", "B4", "C1", "C2"]


def test_mismatch_hides_savings_claim():
    mutated = [j.model_copy(update={"title": "changed"}) if j.job_id == "A5" else j for j in fixture_jobs()]
    b = run_benchmark(reference_jobs=mutated)
    assert not b.all_equal and not b.savings_claim_allowed
    assert export_metrics(b)["reduction_vs_per_company_exact"] is None


def test_zero_baseline_not_applicable():
    assert incremental_reduction(Decimal("0"), Decimal("0")) is None


def test_export_contains_no_raw_postings():
    text = json.dumps(export_metrics(run_benchmark()))
    for j in fixture_jobs():
        assert j.title not in text and j.url not in text
    assert "Authorization" not in text and "Bearer" not in text
