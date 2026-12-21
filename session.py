"""Per-browser-session controller used by the Streamlit views (owner: builder B).

No business rules live here: it only sequences planner/provider calls and keeps the
interactive state (four strategy stores, history, frozen clock) separate from the benchmark.
A plan is consumed before it executes, so a Streamlit rerun can never purchase data twice.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from benchmark import BenchmarkResult, run_benchmark
from fixture import (FIXTURE_SNAPSHOT, START_30D, START_7D, WINDOW_END, FrozenClock, benchmark_queries,
                     fixture_jobs, make_query, reference_answer)
from planner import StoreBank, compare, execute, invalidate, plan
from provider import CrustdataProvider, FixtureProvider
from types_core import (STRATEGIES, Comparison, CortexError, Plan, ProviderError, Query, Run, StalePlan,
                        modelled_credits)


@dataclass
class Pending:
    query: Query
    plans: Dict[str, Plan]
    bank_version: int


@dataclass
class Entry:
    label: str
    query: Query
    runs: Dict[str, Run]
    comparisons: Dict[str, Comparison]


def live_reuse_allowed() -> bool:
    return os.environ.get("CORTEX_ALLOW_LIVE_REUSE") == "1"


class Session:
    def __init__(self) -> None:
        self.workspace = "W1"
        self.reset()

    # -- lifecycle
    def reset(self) -> None:
        """Clear all four stores, histories and the fixture clock for this session only."""
        self.bank = StoreBank()
        self.clock = FrozenClock()
        self.provider = FixtureProvider(fixture_jobs())
        self.history: List[Entry] = []
        self.pending: Optional[Pending] = None
        self.last: Optional[Entry] = None
        self.bench: Optional[BenchmarkResult] = None
        self.events: List[str] = []
        self.counter = 0
        self.flash: Optional[str] = None

    def advance_clock(self, minutes: float) -> datetime:
        now = self.clock.advance(timedelta(minutes=minutes))
        self.events.append(f"Fixture clock advanced {minutes:g} min")
        return now

    # -- queries
    def build_query(self, employers: Sequence[str], start: datetime, fields: Sequence[str],
                    fresh_only: bool = False, label: str = "") -> Query:
        self.counter += 1
        return make_query(employers, start, WINDOW_END, workspace=self.workspace, fields=fields,
                          fresh_only=fresh_only, label=label or f"R{self.counter}")

    def preview(self, query: Query) -> Pending:
        now = self.clock.now()
        plans = {s: plan(query, self.bank.store(query.workspace, s), now) for s in STRATEGIES}
        self.pending = Pending(query=query, plans=plans, bank_version=self.bank.version)
        return self.pending

    def is_stale(self) -> bool:
        return self.pending is not None and (
            self.pending.bank_version != self.bank.version or self.pending.query.workspace != self.workspace)

    def execute_pending(self) -> Optional[Entry]:
        """Execute the previewed plan once. Returns None when there is nothing to execute."""
        pending = self.pending
        if pending is None:
            return None
        self.pending = None  # consume first: reruns and double clicks cannot spend again
        if pending.bank_version != self.bank.version or pending.query.workspace != self.workspace:
            raise StalePlan("Coverage changed since this plan was previewed - preview a fresh plan")
        q = pending.query
        now = self.clock.now()
        runs: Dict[str, Run] = {}
        comps: Dict[str, Comparison] = {}
        reference = reference_answer(q, self.provider.jobs)
        for s in STRATEGIES:
            store = self.bank.store(q.workspace, s)
            run = execute(pending.plans[s], self.provider, store, now)
            runs[s] = run
            comps[s] = compare(run, reference, q.fields, FIXTURE_SNAPSHOT, now)
        entry = Entry(label=q.label, query=q, runs=runs, comparisons=comps)
        self.history.append(entry)
        self.last = entry
        return entry

    def replay(self) -> Entry:
        """One-click deterministic replay of Q1 -> Q4 through the interactive path."""
        ws = self.workspace
        self.reset()
        self.workspace = ws
        last = None
        for q in benchmark_queries(ws):
            self.preview(q)
            last = self.execute_pending()
        assert last is not None
        self.events.append("Replayed Q1 -> Q4")
        return last

    def invalidate(self, employer: str) -> int:
        gen = invalidate(self.bank, self.workspace, employer, self.provider.name)
        self.events.append(f"Invalidated {employer} in {self.workspace} (generation {gen})")
        return gen

    def invalidate_and_replan(self, employer: str) -> Optional[Pending]:
        self.invalidate(employer)
        if self.last is None:
            return None
        q = self.last.query
        if q.workspace != self.workspace:
            q = q.model_copy(update={"workspace": self.workspace})
        return self.preview(q)

    def run_benchmark(self) -> BenchmarkResult:
        self.bench = run_benchmark()
        return self.bench

    # -- reporting
    def totals(self) -> Dict[str, Dict[str, object]]:
        out: Dict[str, Dict[str, object]] = {}
        for s in STRATEGIES:
            rows = sum(e.runs[s].receipt.rows_purchased for e in self.history)
            obs = [e.runs[s].receipt.credits_observed for e in self.history]
            out[s] = {
                "rows": rows,
                "credits": modelled_credits(rows),
                "observed": None if any(o is None for o in obs) or not obs else sum(obs, Decimal("0")),
                "requests": sum(e.runs[s].receipt.requests for e in self.history),
                "elapsed_ms": sum(e.runs[s].receipt.elapsed_ms for e in self.history),
                "equal": all(e.comparisons[s].status == "equal" for e in self.history),
            }
        return out

    def export_session_metrics(self) -> Dict:
        return {
            "label": "Interactive FIXTURE session - modelled credits only",
            "workspace": self.workspace,
            "queries": [
                {
                    "query": e.label,
                    "employers": list(e.query.employer_ids),
                    "start": e.query.start.isoformat(), "end": e.query.end.isoformat(),
                    "strategies": {
                        s: {
                            "rows_purchased": e.runs[s].receipt.rows_purchased,
                            "rows_returned": e.runs[s].receipt.rows_returned,
                            "completed": e.runs[s].receipt.completed,
                            "cost_source": e.runs[s].receipt.cost_source,
                            "credits_modelled": str(e.runs[s].receipt.credits_modelled),
                            "data_age_seconds": e.runs[s].receipt.data_age_seconds,
                            "reasons": {d.employer: d.reason for d in e.runs[s].receipt.decisions},
                            "status": e.comparisons[s].status,
                            "digest": e.comparisons[s].run_digest,
                        } for s in STRATEGIES
                    },
                } for e in self.history
            ],
        }


def live_provider() -> CrustdataProvider:
    return CrustdataProvider.from_env()


PRESETS = {
    "30 days - from 19 Nov 2026": START_30D,
    "7 days - from 12 Dec 2026": START_7D,
}
