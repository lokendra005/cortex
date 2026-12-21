"""Click-path test through the real Streamlit script (streamlit.testing.v1.AppTest)."""
import os

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")


def sess(at):
    return at.session_state["cortex"]


def preview(at, employers, preset):
    for e in "ABC":
        at.checkbox(key=f"emp_{e}").set_value(e in employers)
    at.radio(key="preset").set_value(preset)
    at.button[[b.label for b in at.button].index("Preview query plan")].click().run()


def test_full_click_path():
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    p30, p7 = "30 days - from 19 Nov 2026", "7 days - from 12 Dec 2026"

    preview(at, "AB", p30)
    assert sess(at).pending.plans["cortex"].missing == ("A", "B")
    at.button(key="execute").click().run()
    assert sess(at).history[-1].runs["cortex"].receipt.rows_purchased == 10
    at.run()  # rerun must not purchase again
    assert len(sess(at).history) == 1

    preview(at, "AB", p7)
    assert sess(at).pending.plans["cortex"].missing == ()
    at.button(key="execute").click().run()
    preview(at, "AB", p7)
    at.button(key="execute").click().run()
    preview(at, "ABC", p7)
    assert sess(at).pending.plans["cortex"].missing == ("C",)
    at.button(key="execute").click().run()
    assert not at.exception
    totals = {k: v["rows"] for k, v in sess(at).totals().items()}
    assert totals == {"direct": 21, "whole_exact": 18, "per_company_exact": 15, "cortex": 12}
    assert sess(at).last.runs["cortex"].ids() == ("A5", "A6", "B4", "C1", "C2")
    assert any(m.value == "Equal" for m in at.metric)

    at.button(key="invalidate_b").click().run()
    assert sess(at).pending.plans["cortex"].missing == ("B",)
    at.button(key="execute").click().run()
    assert sess(at).last.runs["cortex"].receipt.rows_purchased == 1

    at.button(key="bench").click().run()
    assert sess(at).bench.savings_claim_allowed
    assert any("20% fewer modelled credits" in s.value for s in at.success)

    at.selectbox(key="workspace").set_value("W2").run()
    preview(at, "AB", p7)
    assert sess(at).pending.plans["cortex"].missing == ("A", "B")

    at.button(key="reset").click().run()
    assert sess(at).history == [] and not at.exception


def test_empty_employer_set_is_rejected():
    at = AppTest.from_file(APP, default_timeout=30).run()
    preview(at, "", "30 days - from 19 Nov 2026")
    assert any("select at least one employer" in e.value for e in at.error)
    assert sess(at).pending is None


def test_one_click_replay_button():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.button(key="replay").click().run()
    assert not at.exception
    assert sess(at).totals()["cortex"]["rows"] == 12
