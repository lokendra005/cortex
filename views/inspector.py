from __future__ import annotations

import streamlit as st

from fixture import EMPLOYERS, reference_answer
from session import Session
from types_core import STRATEGIES
from views.common import label


def render(sess: Session) -> None:
    st.subheader("Screen 4 — Answer inspector")
    entry = sess.last
    if entry is None:
        st.info("Execute a plan (or One-click replay) to inspect an answer.")
        return
    run = entry.runs["cortex"]
    comp = entry.comparisons["cortex"]
    st.markdown(f"**FIXTURE  /  {entry.label}  ·  {entry.query.workspace}**")
    c1, c2, c3 = st.columns(3)
    c1.metric("Result IDs", len(run.rows))
    c2.metric("Differences", comp.differences())
    c3.metric("Status", comp.status.capitalize())
    st.table([{"Employer": e, "Returned IDs": ", ".join(j.job_id for j in run.rows if j.company_id == e) or "(none)",
               "Source": run.receipt.sources[e],
               "Data age": f"{run.receipt.data_age_seconds[e]:.0f}s"} for e in entry.query.employer_ids])
    if comp.note:
        st.warning(comp.note)
    with st.expander("Field-level equality check (sorted by ID, canonical JSON, SHA-256)", expanded=False):
        ref = {j.job_id: j for j in reference_answer(entry.query, sess.provider.jobs)}
        rows = []
        for j in run.rows:
            r = ref.get(j.job_id)
            for f in comp.fields:
                a = j.projected([f])[f]
                b = r.projected([f])[f] if r else "(missing)"
                rows.append({"ID": j.job_id, "Field": f, "Cortex": a, "Fresh reference": b,
                             "Equal": "yes" if a == b else "NO"})
        st.dataframe(rows, hide_index=True, use_container_width=True)
        st.code(f"cortex    sha256 {comp.run_digest}\nreference sha256 {comp.reference_digest}")
        for name in ("missing", "extra", "duplicate", "changed"):
            vals = getattr(comp, name)
            if vals:
                st.error(f"{name}: {', '.join(vals)}")
    with st.expander("Why each reuse decision was allowed or refused"):
        st.table([{"Strategy": label(s), "Employer": d.employer, "Decision": "reuse" if d.hit else "fetch",
                   "Reason": d.reason} for s in STRATEGIES for d in entry.runs[s].receipt.decisions])

    st.markdown("**Challenge (sandbox — never touches the benchmark)**")
    a, b = st.columns(2)
    if a.button("Invalidate B and replan", key="invalidate_b", type="primary"):
        sess.invalidate_and_replan("B")
        sess.flash = ("B invalidated: generation bumped and coverage cleared in all four stores. "
                      "Open 2 · Coverage plan — only B is fetched.")
        st.rerun()
    with b:
        emp = st.selectbox("Invalidate another employer", EMPLOYERS, key="inv_emp")
        if st.button("Invalidate", key="invalidate_any"):
            sess.invalidate(emp)
            sess.flash = f"{emp} invalidated in {sess.workspace}. Preview a new plan to see the forced miss."
            st.rerun()
    st.caption("Switch the workspace in the sidebar to require a cold plan; advance the clock 6 minutes to expire coverage.")
