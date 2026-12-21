import pytest

from fixture import START_7D
from session import Session
from types_core import StalePlan


def test_replay_totals_and_rerun_cannot_spend():
    s = Session()
    e = s.replay()
    assert {k: v["rows"] for k, v in s.totals().items()} == {"direct": 21, "whole_exact": 18,
                                                             "per_company_exact": 15, "cortex": 12}
    calls = len(s.provider.calls)
    assert s.execute_pending() is None  # rerun after execution: nothing to buy
    assert len(s.provider.calls) == calls
    assert e.runs["cortex"].ids() == ("A5", "A6", "B4", "C1", "C2")


def test_stale_plan_is_refused_after_invalidation():
    s = Session()
    s.replay()
    s.preview(s.build_query(["A", "B"], START_7D, ["title", "url", "date_added"]))
    s.invalidate("A")
    assert s.is_stale()
    with pytest.raises(StalePlan):
        s.execute_pending()
    assert s.pending is None


def test_invalidate_b_replans_only_b_and_workspace_change_is_cold():
    s = Session()
    s.replay()
    p = s.invalidate_and_replan("B")
    assert p.plans["cortex"].missing == ("B",)
    e = s.execute_pending()
    assert e.runs["cortex"].receipt.rows_purchased == 1 and e.comparisons["cortex"].status == "equal"
    s.workspace = "W2"
    p = s.preview(s.build_query(["A", "B"], START_7D, ["title", "url", "date_added"]))
    assert p.plans["cortex"].missing == ("A", "B")


def test_reset_clears_everything():
    s = Session()
    s.replay()
    s.advance_clock(6)
    s.reset()
    assert s.history == [] and s.bank.entry_count() == 0 and s.pending is None
    assert s.clock.now().isoformat().startswith("2026-12-19T00:00")
