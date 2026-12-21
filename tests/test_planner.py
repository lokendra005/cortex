from datetime import datetime, timedelta

import pytest

from fixture import (FIXTURE_NOW, START_30D, START_7D, WINDOW_END, FrozenClock, benchmark_queries, fixture_jobs,
                     make_query, reference_answer)
from planner import StoreBank, compare, execute, invalidate, plan
from provider import FixtureProvider
from types_core import (STRATEGIES, UTC, ConflictingDuplicate, GenerationChanged, IncompletePage, Job,
                        MissingTime, RepeatedCursor, StalePlan, filter_fingerprint)

EXPECTED = {"direct": [10, 3, 3, 5], "whole_exact": [10, 3, 0, 5], "per_company_exact": [10, 3, 0, 2],
            "cortex": [10, 0, 0, 2]}


def run_sequence(strategy, queries=None, provider=None, bank=None, now=FIXTURE_NOW):
    bank = bank or StoreBank()
    provider = provider or FixtureProvider()
    queries = queries or benchmark_queries()
    store = bank.store(queries[0].workspace, strategy)
    runs = []
    for q in queries:
        runs.append(execute(plan(q, store, now), provider, store, now))
    return runs, bank, provider


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_four_sequences_match_section_3(strategy):
    runs, _, _ = run_sequence(strategy)
    assert [r.receipt.rows_purchased for r in runs] == EXPECTED[strategy]
    for r, q in zip(runs, benchmark_queries()):
        assert compare(r, reference_answer(q)).status == "equal"
    assert runs[3].ids() == ("A5", "A6", "B4", "C1", "C2")


def test_totals_21_18_15_12():
    totals = {s: sum(r.receipt.rows_purchased for r in run_sequence(s)[0]) for s in STRATEGIES}
    assert totals == {"direct": 21, "whole_exact": 18, "per_company_exact": 15, "cortex": 12}


def test_cortex_reasons_and_sources():
    bank, now = StoreBank(), FIXTURE_NOW
    store = bank.store("bench", "cortex")
    q1, q2, q3, q4 = benchmark_queries()
    execute(plan(q1, store, now), FixtureProvider(), store, now)
    p2 = plan(q2, store, now)
    assert p2.missing == () and [d.reason for d in p2.decisions] == ["Contains request"] * 2
    p4 = plan(q4, store, now)
    assert p4.missing == ("C",)
    assert {d.employer: d.reason for d in p4.decisions}["C"] == "New employer"
    run4 = execute(p4, FixtureProvider(), store, now)
    assert run4.receipt.sources == {"A": "Prior coverage", "B": "Prior coverage", "C": "New lookup"}
    assert run4.receipt.rows_purchased == 2


def test_planning_has_no_side_effects():
    bank = StoreBank()
    store = bank.store("bench", "cortex")
    prov = FixtureProvider()
    plan(benchmark_queries()[0], store, FIXTURE_NOW)
    assert prov.calls == [] and bank.entry_count() == 0 and bank.version == 0


def test_change_one_title_requires_mismatch():
    runs, _, _ = run_sequence("cortex")
    q4 = benchmark_queries()[3]
    mutated = [j.model_copy(update={"title": j.title + " X"}) if j.job_id == "B4" else j for j in fixture_jobs()]
    comp = compare(runs[3], reference_answer(q4, mutated))
    assert comp.status == "different" and comp.changed == ("B4",)


def test_invalidate_b_refetches_only_b():
    runs, bank, prov = run_sequence("cortex")
    q4 = benchmark_queries()[3]
    store = bank.store("bench", "cortex")
    assert invalidate(bank, "bench", "B") == 1
    p = plan(q4, store, FIXTURE_NOW)
    assert p.missing == ("B",)
    run = execute(p, prov, store, FIXTURE_NOW)
    assert run.receipt.rows_purchased == 1 and run.ids() == ("A5", "A6", "B4", "C1", "C2")
    assert prov.calls[-1][0] == ("B",)


def test_invalidate_clears_all_strategies_in_workspace_only():
    bank = StoreBank()
    for s in STRATEGIES:
        run_sequence(s, bank=bank)
    run_sequence("cortex", queries=benchmark_queries("other"), bank=bank)
    invalidate(bank, "bench", "A")
    for s in STRATEGIES:
        assert not any(c.employer == "A" for c in bank.store("bench", s).entries.values())
    assert any(c.employer == "A" for c in bank.store("other", "cortex").entries.values())


def test_expiry_prevents_reuse():
    bank = StoreBank()
    store = bank.store("bench", "cortex")
    q1, q2 = benchmark_queries()[:2]
    clock = FrozenClock()
    execute(plan(q1, store, clock.now()), FixtureProvider(), store, clock.now())
    clock.advance(timedelta(minutes=6))
    p = plan(q2, store, clock.now())
    assert p.missing == ("A", "B") and {d.reason for d in p.decisions} == {"Expired"}


def test_new_fields_prevent_reuse():
    bank = StoreBank()
    store = bank.store("W1", "cortex")
    narrow = make_query(("A",), START_30D, fields=("title",))
    execute(plan(narrow, store, FIXTURE_NOW), FixtureProvider(), store, FIXTURE_NOW)
    wide = make_query(("A",), START_7D)
    p = plan(wide, store, FIXTURE_NOW)
    assert p.missing == ("A",) and p.decisions[0].reason.startswith("Missing fields")


def test_different_workspace_forces_miss():
    bank = StoreBank()
    run_sequence("cortex", bank=bank)
    q = make_query(("A", "B"), START_7D, workspace="W2")
    p = plan(q, bank.store("W2", "cortex"), FIXTURE_NOW)
    assert p.missing == ("A", "B")


def test_scope_or_filter_change_forces_miss():
    bank = StoreBank()
    store = bank.store("W1", "cortex")
    execute(plan(make_query(("A",), START_30D), store, FIXTURE_NOW), FixtureProvider(), store, FIXTURE_NOW)
    p = plan(make_query(("A",), START_7D, scope_version="scope-2"), store, FIXTURE_NOW)
    assert p.missing == ("A",) and "Scope" in p.decisions[0].reason
    p = plan(make_query(("A",), START_7D, filter_fp=filter_fingerprint({"remote": True})), store, FIXTURE_NOW)
    assert p.missing == ("A",) and p.decisions[0].reason == "Non-date filters differ"


def test_fresh_only_bypasses_reuse():
    bank = StoreBank()
    run_sequence("cortex", bank=bank)
    q = make_query(("A", "B"), START_7D, workspace="bench", fresh_only=True)
    p = plan(q, bank.store("bench", "cortex"), FIXTURE_NOW)
    assert p.missing == ("A", "B")


def test_generation_change_during_fetch_discards_response():
    bank = StoreBank()
    store = bank.store("bench", "cortex")
    prov = FixtureProvider(on_search=lambda emps: invalidate(bank, "bench", "A"))
    with pytest.raises(GenerationChanged):
        execute(plan(benchmark_queries()[0], store, FIXTURE_NOW), prov, store, FIXTURE_NOW)
    assert store.entries == {}


def test_stale_plan_after_invalidation():
    bank = StoreBank()
    store = bank.store("bench", "cortex")
    q1, q2 = benchmark_queries()[:2]
    execute(plan(q1, store, FIXTURE_NOW), FixtureProvider(), store, FIXTURE_NOW)
    p2 = plan(q2, store, FIXTURE_NOW)
    invalidate(bank, "bench", "A")
    with pytest.raises(StalePlan):
        execute(p2, FixtureProvider(), store, FIXTURE_NOW)


def test_complete_empty_coverage_is_reusable():
    bank = StoreBank()
    store = bank.store("W1", "cortex")
    q = make_query(("Z",), START_30D)
    run = execute(plan(q, store, FIXTURE_NOW), FixtureProvider(), store, FIXTURE_NOW)
    assert run.rows == () and run.receipt.completed
    p = plan(make_query(("Z",), START_7D), store, FIXTURE_NOW)
    assert p.missing == () and p.decisions[0].reason == "Contains request"


def test_incomplete_read_never_becomes_coverage():
    bank = StoreBank()
    store = bank.store("bench", "cortex")
    prov = FixtureProvider(faults=["truncate"])
    run = execute(plan(benchmark_queries()[0], store, FIXTURE_NOW), prov, store, FIXTURE_NOW)
    assert not run.receipt.completed and store.entries == {}
    assert compare(run, reference_answer(benchmark_queries()[0])).status == "inconclusive"


def test_disjoint_intervals_save_zero():
    early = make_query(("A", "B"), datetime(2026, 11, 19, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC))
    late = make_query(("A", "B"), datetime(2026, 12, 1, tzinfo=UTC), WINDOW_END)
    rows = {s: sum(r.receipt.rows_purchased for r in run_sequence(s, queries=[early, late])[0]) for s in STRATEGIES}
    assert rows["cortex"] == rows["direct"]
    bank = StoreBank()
    store = bank.store("W1", "cortex")
    execute(plan(early, store, FIXTURE_NOW), FixtureProvider(), store, FIXTURE_NOW)
    p = plan(late, store, FIXTURE_NOW)
    assert {d.reason for d in p.decisions} == {"Interval not contained"}


def test_query_outside_stored_interval_misses():
    bank = StoreBank()
    store = bank.store("W1", "cortex")
    execute(plan(make_query(("A",), START_7D), store, FIXTURE_NOW), FixtureProvider(), store, FIXTURE_NOW)
    p = plan(make_query(("A",), START_30D), store, FIXTURE_NOW)
    assert p.missing == ("A",) and p.decisions[0].reason == "Interval not contained"


def test_exact_boundaries_start_inclusive_end_exclusive():
    t = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    jobs = [Job(provider="fixture", company_id="A", job_id="S", title="s", url="https://s.example.invalid",
                date_added=t),
            Job(provider="fixture", company_id="A", job_id="E", title="e", url="https://e.example.invalid",
                date_added=WINDOW_END)]
    q = make_query(("A",), t, WINDOW_END)
    bank = StoreBank()
    store = bank.store("W1", "cortex")
    run = execute(plan(q, store, FIXTURE_NOW), FixtureProvider(jobs), store, FIXTURE_NOW)
    assert run.ids() == ("S",)
    narrower = make_query(("A",), t + timedelta(seconds=1), WINDOW_END)
    assert execute(plan(narrower, store, FIXTURE_NOW), FixtureProvider(jobs), store, FIXTURE_NOW).ids() == ()


@pytest.mark.parametrize("fault,error", [("repeat_cursor", RepeatedCursor), ("incomplete_page", IncompletePage),
                                         ("missing_time", MissingTime), ("conflict_dup", ConflictingDuplicate)])
def test_failure_states_commit_nothing(fault, error):
    bank = StoreBank()
    store = bank.store("bench", "cortex")
    with pytest.raises(error):
        execute(plan(benchmark_queries()[0], store, FIXTURE_NOW), FixtureProvider(faults=[fault]), store, FIXTURE_NOW)
    assert store.entries == {} and bank.version == 0


def test_inconclusive_when_provider_snapshot_changed():
    runs, _, _ = run_sequence("cortex")
    comp = compare(runs[0], reference_answer(benchmark_queries()[0]), reference_snapshot="fixture-v2")
    assert comp.status == "inconclusive" and "changed" in comp.note


def test_duplicate_rows_in_run_are_reported():
    runs, _, _ = run_sequence("direct")
    r = runs[1]
    dup = r.model_copy(update={"rows": r.rows + (r.rows[0],)})
    comp = compare(dup, reference_answer(benchmark_queries()[1]))
    assert comp.status == "different" and comp.duplicate == ("A5",)
