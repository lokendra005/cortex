from __future__ import annotations

import streamlit as st

from session import Session
from types_core import STRATEGIES, CortexError, ProviderError, StalePlan
from views.common import banner, day, interval, label


def render(sess: Session) -> None:
    st.subheader("Screen 2 — Coverage plan")
    p = sess.pending
    if p is None:
        if sess.last is not None:
            st.info(f"Plan {sess.last.label} was executed. Preview a new query on screen 1 to plan again.")
        else:
            st.info("No plan yet. Preview a query on screen 1.")
        return
    q = p.query
    plan = p.plans["cortex"]
    banner("FIXTURE", f"{q.label} · {q.workspace}")
    c1, c2, c3 = st.columns(3)
    c1.metric("Reused", f"{len(plan.hits())} employers")
    c2.metric("Fetch", ", ".join(plan.missing) + " only" if plan.missing else "nothing")
    c3.metric("Output window", f"{q.window_days():g} days")
    st.table([
        {"Company": d.employer,
         "Coverage": interval(d.coverage_start, d.coverage_end) if d.hit else "None" if d.coverage_id is None
         else f"{interval(d.coverage_start, d.coverage_end)} (refused)",
         "Reason": d.reason}
        for d in plan.decisions
    ])
    with st.expander("Reuse details: scope, fields, generation, completion, expiry"):
        store = sess.bank.store(q.workspace, "cortex")
        for d in plan.decisions:
            cov = store.entries.get(d.coverage_id or "")
            if cov is None:
                st.write(f"**{d.employer}** — no stored coverage · generation {d.generation}")
            else:
                st.write(f"**{d.employer}** — `{cov.id}` · workspace {cov.workspace} · scope {cov.scope_version} · "
                         f"fields {', '.join(cov.fields)} · generation {cov.generation} · "
                         f"complete {cov.complete} · fetched {cov.fetched_at:%H:%M} · expires {cov.expires_at:%H:%M} UTC")
    st.markdown("**What each strategy would fetch**")
    st.table([{"Strategy": label(s), "Employers to fetch": ", ".join(p.plans[s].missing) or "none (all reused)"}
              for s in STRATEGIES])
    st.caption("No price is shown before the response: rows purchased are only known once the provider answers.")
    stale = sess.is_stale()
    if stale:
        st.warning("This plan is stale — coverage or workspace changed after preview. Preview a fresh plan.")
    if st.button("Execute missing lookup and verify", type="primary", key="execute", disabled=stale):
        try:
            entry = sess.execute_pending()
            if entry is not None:
                comp = entry.comparisons["cortex"]
                st.success(f"{entry.label}: Cortex bought {entry.runs['cortex'].receipt.rows_purchased} rows · "
                           f"answer {comp.status} to the fresh reference. See screens 3 and 4.")
        except StalePlan as exc:
            st.error(f"{exc} ")
        except (ProviderError, CortexError) as exc:
            st.error(f"{exc.code}: {exc}. Nothing partial was committed — preview a fresh plan.")
