"""Deterministic four-strategy replay of Q1 -> Q4 (owner: builder B).

Exports metrics only: never raw postings, titles, URLs, headers or account names.
Run:  python benchmark.py   or   python benchmark.py --json
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional

from fixture import FIXTURE_SNAPSHOT, FrozenClock, benchmark_queries, fixture_jobs, reference_answer
from planner import StoreBank, compare, execute, plan
from provider import FixtureProvider
from types_core import STRATEGIES, STRATEGY_LABELS, Comparison, Job, Run, modelled_credits


@dataclass
class BenchmarkResult:
    runs: Dict[str, List[Run]]
    comparisons: Dict[str, List[Comparison]]
    rows: Dict[str, int]
    credits: Dict[str, Decimal]
    elapsed_ms: Dict[str, float]
    requests: Dict[str, int]
    all_equal: bool
    all_complete: bool
    reduction_vs_best_baseline: Optional[Decimal]
    best_baseline: str = "per_company_exact"
    notes: List[str] = field(default_factory=list)

    @property
    def savings_claim_allowed(self) -> bool:
        return self.all_equal and self.all_complete and self.reduction_vs_best_baseline is not None


def incremental_reduction(baseline: Decimal, candidate: Decimal) -> Optional[Decimal]:
    """(baseline - candidate) / baseline. None ("not applicable") when the baseline costs zero."""
    if baseline == 0:
        return None
    return ((baseline - candidate) / baseline).quantize(Decimal("0.0001"))


def run_benchmark(workspace: str = "bench", provider_jobs: Optional[List[Job]] = None,
                  reference_jobs: Optional[List[Job]] = None) -> BenchmarkResult:
    clock = FrozenClock()
    bank = StoreBank()  # isolated from any interactive/sandbox session state
    provider = FixtureProvider(provider_jobs if provider_jobs is not None else fixture_jobs())
    ref_rows = reference_jobs if reference_jobs is not None else fixture_jobs()
    queries = benchmark_queries(workspace)
    runs: Dict[str, List[Run]] = {}
    comps: Dict[str, List[Comparison]] = {}
    for strategy in STRATEGIES:
        store = bank.store(workspace, strategy)
        runs[strategy], comps[strategy] = [], []
        for q in queries:
            run = execute(plan(q, store, clock.now()), provider, store, clock.now())
            runs[strategy].append(run)
            comps[strategy].append(compare(run, reference_answer(q, ref_rows), q.fields, FIXTURE_SNAPSHOT,
                                           clock.now()))
    rows = {s: sum(r.receipt.rows_purchased for r in runs[s]) for s in STRATEGIES}
    credits = {s: modelled_credits(rows[s]) for s in STRATEGIES}
    all_equal = all(c.status == "equal" for s in STRATEGIES for c in comps[s])
    all_complete = all(r.receipt.completed for s in STRATEGIES for r in runs[s])
    reduction = incremental_reduction(credits["per_company_exact"], credits["cortex"])
    notes = []
    if not all_equal:
        notes.append("Savings claim hidden: at least one answer differs from the reference.")
    if reduction is None:
        notes.append("Baseline cost is zero: reduction not applicable.")
    return BenchmarkResult(
        runs=runs, comparisons=comps, rows=rows, credits=credits,
        elapsed_ms={s: sum(r.receipt.elapsed_ms for r in runs[s]) for s in STRATEGIES},
        requests={s: sum(r.receipt.requests for r in runs[s]) for s in STRATEGIES},
        all_equal=all_equal, all_complete=all_complete, reduction_vs_best_baseline=reduction, notes=notes,
    )


def export_metrics(result: BenchmarkResult) -> Dict:
    """Sanitized metrics: strategy, counts, completion, age, duration, cost source, reasons, digest."""
    per_query = []
    for s in STRATEGIES:
        for run, comp in zip(result.runs[s], result.comparisons[s]):
            r = run.receipt
            per_query.append({
                "strategy": s, "query": r.query_label, "rows_purchased": r.rows_purchased,
                "rows_returned": r.rows_returned, "requests": r.requests, "completed": r.completed,
                "data_age_seconds": r.data_age_seconds, "elapsed_ms": round(r.elapsed_ms, 3),
                "cost_source": r.cost_source, "credits_modelled": str(r.credits_modelled),
                "credits_observed": None if r.credits_observed is None else str(r.credits_observed),
                "reasons": {d.employer: {"hit": d.hit, "reason": d.reason} for d in r.decisions},
                "status": comp.status, "digest": comp.run_digest,
            })
    return {
        "label": "MODELLED fixture replay - not a measured provider saving",
        "credits_per_row_modelled": "0.03",
        "totals": {s: {"rows_purchased": result.rows[s], "credits_modelled": str(result.credits[s]),
                       "requests": result.requests[s], "elapsed_ms": round(result.elapsed_ms[s], 3)}
                   for s in STRATEGIES},
        "all_equal": result.all_equal,
        "all_complete": result.all_complete,
        "reduction_vs_per_company_exact": (None if not result.savings_claim_allowed
                                           else str(result.reduction_vs_best_baseline)),
        "notes": result.notes,
        "per_query": per_query,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true", help="print sanitized metrics JSON")
    args = ap.parse_args()
    res = run_benchmark()
    if args.json:
        print(json.dumps(export_metrics(res), indent=2))
        return
    print("MODELLED fixture replay (0.03 credits/row)")
    for s in STRATEGIES:
        print(f"  {STRATEGY_LABELS[s]:<22} rows={res.rows[s]:>3}  credits={res.credits[s]}")
    if res.savings_claim_allowed:
        print(f"  Cortex vs per-company exact: {res.reduction_vs_best_baseline * 100:.0f}% fewer modelled credits")
    for n in res.notes:
        print("  " + n)


if __name__ == "__main__":
    main()
