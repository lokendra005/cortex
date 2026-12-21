"""Decision engine (owner: builder A).

plan()       - pure: per-employer hit/miss with a reason. No network, no writes.
execute()    - fetch every missing employer in one request, commit only complete reads.
compare()    - field-level equality against an independent reference, SHA-256 digests.
invalidate() - bump an employer's generation and clear its coverage in every strategy store.

Each of the four strategies owns an independent StrategyStore, partitioned by workspace.
"""
from __future__ import annotations

import itertools
import time
from collections import Counter
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from types_core import (
    FIXTURE_LIFETIME,
    STRATEGIES,
    Comparison,
    ConflictingDuplicate,
    Coverage,
    Decision,
    GenerationChanged,
    Job,
    JobKey,
    OutOfScopeRow,
    Plan,
    Provider,
    Query,
    Receipt,
    Run,
    StalePlan,
    canonical_json,
    modelled_credits,
    sha256_hex,
)


# --------------------------------------------------------------------------- state
class StoreBank:
    """All strategy stores for one browser session, plus per-employer generations."""

    def __init__(self) -> None:
        self._stores: Dict[Tuple[str, str], "StrategyStore"] = {}
        self._generations: Dict[Tuple[str, str, str], int] = {}
        self._ids = itertools.count(1)
        self.version = 0  # bumps on every commit/invalidation; used to detect stale plans

    def store(self, workspace: str, strategy: str) -> "StrategyStore":
        if strategy not in STRATEGIES:
            raise ValueError(f"unknown strategy {strategy!r}")
        key = (workspace, strategy)
        if key not in self._stores:
            self._stores[key] = StrategyStore(self, workspace, strategy)
        return self._stores[key]

    def stores_in(self, workspace: str) -> List["StrategyStore"]:
        return [s for (ws, _), s in self._stores.items() if ws == workspace]

    def generation(self, workspace: str, provider: str, employer: str) -> int:
        return self._generations.get((workspace, provider, employer), 0)

    def next_id(self) -> int:
        return next(self._ids)

    def entry_count(self) -> int:
        return sum(len(s.entries) for s in self._stores.values())

    def bump(self) -> None:
        self.version += 1


class StrategyStore:
    def __init__(self, bank: StoreBank, workspace: str, strategy: str) -> None:
        self.bank = bank
        self.workspace = workspace
        self.strategy = strategy
        self.entries: Dict[str, Coverage] = {}
        self.rows: Dict[JobKey, Job] = {}

    def generation(self, provider: str, employer: str) -> int:
        return self.bank.generation(self.workspace, provider, employer)

    def coverages_for(self, employer: str) -> List[Coverage]:
        found = [c for c in self.entries.values() if c.employer == employer]
        return sorted(found, key=lambda c: (c.fetched_at, c.id), reverse=True)

    def drop_employer(self, employer: str) -> int:
        doomed = [cid for cid, c in self.entries.items() if c.employer == employer]
        for cid in doomed:
            del self.entries[cid]
        for k in [k for k, j in self.rows.items() if j.company_id == employer]:
            del self.rows[k]
        return len(doomed)


# --------------------------------------------------------------------------- ids
def whole_coverage_id(q: Query, employer: str) -> str:
    return f"whole:{q.fingerprint()[:16]}:{employer}"


def exact_employer_fp(q: Query, employer: str) -> str:
    return sha256_hex(canonical_json([q.semantics(), employer, q.start, q.end, list(q.fields)]))


def per_company_coverage_id(q: Query, employer: str) -> str:
    return f"pce:{exact_employer_fp(q, employer)[:16]}:{employer}"


# --------------------------------------------------------------------------- validity
def check_coverage(cov: Coverage, q: Query, now: datetime, generation: int, exact: bool = False) -> Optional[str]:
    """Return None when reuse is safe, otherwise the refusal reason."""
    if (cov.workspace, cov.provider, cov.scope_version, cov.api_version) != (
            q.workspace, q.provider, q.scope_version, q.api_version):
        return "Scope, workspace or API version changed"
    if cov.filter_fp != q.filter_fp:
        return "Non-date filters differ"
    if not cov.complete:
        return "Coverage incomplete"
    if cov.generation != generation:
        return "Invalidated (generation changed)"
    if now >= cov.expires_at:
        return "Expired"
    missing_fields = [f for f in q.fields if f not in cov.fields]
    if missing_fields:
        return "Missing fields: " + ", ".join(missing_fields)
    if exact:
        if (cov.start, cov.end) != (q.start, q.end) or tuple(cov.fields) != tuple(q.fields):
            return "Not an identical request"
        return None
    if not (cov.start <= q.start and q.end <= cov.end):
        return "Interval not contained"
    return None


def _decision(employer: str, hit: bool, reason: str, gen: int, cov: Optional[Coverage] = None) -> Decision:
    return Decision(
        employer=employer, hit=hit, reason=reason, generation=gen,
        coverage_id=cov.id if cov else None,
        coverage_start=cov.start if cov else None,
        coverage_end=cov.end if cov else None,
    )


def _no_coverage_reason(store: StrategyStore, q: Query, employer: str, default: str) -> str:
    gen = store.generation(q.provider, employer)
    return f"Invalidated (generation {gen})" if gen > 0 else default


# --------------------------------------------------------------------------- plan
def plan(query: Query, store: StrategyStore, now: datetime) -> Plan:
    """Pure planning step: no network calls and no writes."""
    if store.workspace != query.workspace:
        raise ValueError("store workspace does not match query workspace")
    gens = {e: store.generation(query.provider, e) for e in query.employer_ids}
    decisions: List[Decision] = []
    strategy = store.strategy

    if query.fresh_only:
        decisions = [_decision(e, False, "Fresh-only request bypasses reusable coverage", gens[e])
                     for e in query.employer_ids]
    elif strategy == "direct":
        decisions = [_decision(e, False, "Direct strategy never reuses", gens[e]) for e in query.employer_ids]
    elif strategy == "whole_exact":
        found: Dict[str, Tuple[Optional[Coverage], Optional[str]]] = {}
        for e in query.employer_ids:
            cov = store.entries.get(whole_coverage_id(query, e))
            if cov is None:
                found[e] = (None, _no_coverage_reason(store, query, e, "No identical prior request"))
            else:
                found[e] = (cov, check_coverage(cov, query, now, gens[e], exact=True))
        if all(reason is None for _, reason in found.values()):
            decisions = [_decision(e, True, "Identical whole request cached", gens[e], found[e][0])
                         for e in query.employer_ids]
        else:
            first_refusal = next(r for _, r in found.values() if r is not None)
            for e in query.employer_ids:
                own = found[e][1]
                decisions.append(_decision(e, False, own or f"Whole request not reusable ({first_refusal})", gens[e]))
    elif strategy == "per_company_exact":
        for e in query.employer_ids:
            cov = store.entries.get(per_company_coverage_id(query, e))
            if cov is None:
                decisions.append(_decision(e, False, _no_coverage_reason(
                    store, query, e, "No identical request for this employer"), gens[e]))
                continue
            reason = check_coverage(cov, query, now, gens[e], exact=True)
            decisions.append(_decision(e, reason is None, reason or "Identical employer request cached", gens[e], cov))
    else:  # cortex
        for e in query.employer_ids:
            candidates = store.coverages_for(e)
            chosen: Optional[Coverage] = None
            first_reason: Optional[str] = None
            for cov in candidates:
                reason = check_coverage(cov, query, now, gens[e])
                if reason is None:
                    chosen = cov
                    break
                first_reason = first_reason or reason
            if chosen is not None:
                decisions.append(_decision(e, True, "Contains request", gens[e], chosen))
            elif candidates:
                decisions.append(_decision(e, False, first_reason or "Refused", gens[e], candidates[0]))
            else:
                decisions.append(_decision(e, False, _no_coverage_reason(store, query, e, "New employer"), gens[e]))

    missing = tuple(d.employer for d in decisions if not d.hit)
    return Plan(strategy=strategy, query=query, decisions=tuple(decisions), missing=missing,
                planned_at=now, generations=gens, bank_version=store.bank.version)


# --------------------------------------------------------------------------- execute
def dedupe(rows: Iterable[Job]) -> List[Job]:
    seen: Dict[JobKey, Job] = {}
    for job in rows:
        k = job.key()
        if k in seen:
            if seen[k] != job:
                raise ConflictingDuplicate(f"conflicting duplicate for job {job.job_id}")
            continue
        seen[k] = job
    return [seen[k] for k in sorted(seen)]


def _coverage_id(store: StrategyStore, q: Query, employer: str) -> str:
    if store.strategy == "whole_exact":
        return whole_coverage_id(q, employer)
    if store.strategy == "per_company_exact":
        return per_company_coverage_id(q, employer)
    return f"cov:{employer}:{store.bank.next_id()}"


def execute(p: Plan, provider: Provider, store: StrategyStore, now: datetime) -> Run:
    """Run a plan. Only complete reads become coverage; partial pages are never stitched."""
    t0 = time.perf_counter()
    q = p.query
    if store.strategy != p.strategy or store.workspace != q.workspace:
        raise ValueError("plan does not belong to this store")

    # Recheck permissions, expiry and generation for every reused employer before publication.
    reused: Dict[str, Coverage] = {}
    for d in p.decisions:
        if not d.hit:
            continue
        cov = store.entries.get(d.coverage_id or "")
        gen = store.generation(q.provider, d.employer)
        if cov is None or gen != p.generations[d.employer] or check_coverage(
                cov, q, now, gen, exact=store.strategy != "cortex") is not None:
            raise StalePlan(f"Reuse for {d.employer} is no longer valid - preview a fresh plan")
        reused[d.employer] = cov

    new_rows: List[Job] = []
    rows_purchased = pages = requests = 0
    credits_observed = None
    completed = True
    snapshot = getattr(provider, "snapshot_id", "unknown")
    if p.missing:
        result = provider.search(p.missing, q.start, q.end, q.fields, q.filter_fp)
        requests, pages = 1, result.pages
        credits_observed = result.credits_observed
        completed = result.complete
        snapshot = result.snapshot_id
        rows_purchased = len(result.rows)
        wanted = set(p.missing)
        for r in result.rows:
            if r.company_id not in wanted or not (q.start <= r.date_added < q.end):
                raise OutOfScopeRow(f"provider returned {r.job_id} outside the requested scope")
        # A changed generation discards the in-flight response.
        for e in p.missing:
            if store.generation(q.provider, e) != p.generations[e]:
                raise GenerationChanged(f"{e} was invalidated during the fetch - response discarded")
        new_rows = dedupe(result.rows)
        if completed:
            for e in p.missing:
                emp_rows = [r for r in new_rows if r.company_id == e]
                cov = Coverage(
                    id=_coverage_id(store, q, e), strategy=store.strategy, provider=q.provider,
                    workspace=q.workspace, scope_version=q.scope_version, api_version=q.api_version,
                    filter_fp=q.filter_fp, employer=e, start=q.start, end=q.end, fields=q.fields,
                    fetched_at=now, expires_at=now + FIXTURE_LIFETIME, generation=p.generations[e],
                    row_refs=tuple(r.key() for r in emp_rows), complete=True,
                )
                if store.strategy == "cortex":  # drop older coverage the new one contains
                    for old in store.coverages_for(e):
                        if cov.start <= old.start and old.end <= cov.end:
                            del store.entries[old.id]
                store.entries[cov.id] = cov
                for r in emp_rows:
                    store.rows[r.key()] = r
            store.bank.bump()

    reused_rows: List[Job] = []
    for e, cov in reused.items():
        for k in cov.row_refs:
            job = store.rows.get(k)
            if job is None:
                raise StalePlan(f"row {k[2]} for {e} missing from the store - preview a fresh plan")
            if q.start <= job.date_added < q.end:
                reused_rows.append(job)
    rows = dedupe(reused_rows + new_rows)

    sources = {e: ("Prior coverage" if e in reused else "New lookup") for e in q.employer_ids}
    age = {e: (now - reused[e].fetched_at).total_seconds() if e in reused else 0.0 for e in q.employer_ids}
    receipt = Receipt(
        strategy=store.strategy, query_label=q.label, query_fp=q.fingerprint(), workspace=q.workspace,
        fields=q.fields, decisions=p.decisions, missing=p.missing, rows_purchased=rows_purchased,
        rows_returned=len(rows), requests=requests, pages=pages,
        credits_modelled=modelled_credits(rows_purchased), credits_observed=credits_observed,
        cost_source="observed" if credits_observed is not None else "modelled",
        completed=completed, elapsed_ms=(time.perf_counter() - t0) * 1000, executed_at=now,
        data_age_seconds=age, sources=sources, provider_snapshot=snapshot,
    )
    return Run(receipt=receipt, rows=tuple(rows))


# --------------------------------------------------------------------------- compare
def digest_rows(rows: Sequence[Job], fields: Sequence[str]) -> str:
    ordered = sorted(rows, key=lambda j: j.key())
    return sha256_hex(canonical_json([j.projected(fields) for j in ordered]))


def compare(run: Run, reference: Sequence[Job], fields: Optional[Sequence[str]] = None,
            reference_snapshot: Optional[str] = None, now: Optional[datetime] = None) -> Comparison:
    fields = tuple(fields or run.receipt.fields)
    counts = Counter(j.key() for j in run.rows)
    run_map = {j.key(): j for j in run.rows}
    ref_map = {j.key(): j for j in reference}
    missing = sorted(set(ref_map) - set(run_map))
    extra = sorted(set(run_map) - set(ref_map))
    duplicate = sorted(k for k, n in counts.items() if n > 1)
    changed = sorted(k for k in set(run_map) & set(ref_map)
                     if run_map[k].projected(fields) != ref_map[k].projected(fields))
    ref_snapshot = reference_snapshot or run.receipt.provider_snapshot
    note = ""
    if ref_snapshot != run.receipt.provider_snapshot:
        status = "inconclusive"
        note = (f"Provider data changed between comparisons ({run.receipt.provider_snapshot} vs {ref_snapshot}); "
                f"run at {run.receipt.executed_at.isoformat()}")
    elif not run.receipt.completed:
        status = "inconclusive"
        note = "Read stopped before the final page - incomplete"
    elif missing or extra or duplicate or changed:
        status = "different"
    else:
        status = "equal"
    ids = lambda keys: tuple(k[2] for k in keys)  # noqa: E731
    return Comparison(
        status=status, missing=ids(missing), extra=ids(extra), duplicate=ids(duplicate), changed=ids(changed),
        fields=fields, run_digest=digest_rows(list(run_map.values()), fields),
        reference_digest=digest_rows(list(reference), fields),
        compared_at=now or run.receipt.executed_at, run_snapshot=run.receipt.provider_snapshot,
        reference_snapshot=ref_snapshot, note=note,
    )


# --------------------------------------------------------------------------- invalidate
def invalidate(bank: StoreBank, workspace: str, employer: str, provider: str = "fixture") -> int:
    """Increment the employer's generation and clear its coverage for all strategies in scope."""
    key = (workspace, provider, employer)
    bank._generations[key] = bank._generations.get(key, 0) + 1
    for store in bank.stores_in(workspace):
        store.drop_employer(employer)
    bank.bump()
    return bank._generations[key]
