from __future__ import annotations

import json

import streamlit as st

from benchmark import export_metrics
from session import Session
from types_core import STRATEGIES
from views.common import credits, label


def render(sess: Session) -> None:
    st.subheader("Screen 3 — Four-strategy comparison")
    st.markdown("**MODELLED  /  interactive session**")
    if sess.history:
        t = sess.totals()
        c1, c2, c3 = st.columns(3)
        c1.metric("Direct", f"{t['direct']['rows']} rows")
        best = min(("whole_exact", "per_company_exact"), key=lambda s: t[s]["rows"])
        c2.metric("Best baseline", f"{t[best]['rows']} rows", help=label(best))
        c3.metric("Cortex", f"{t['cortex']['rows']} rows")
        st.table([{"Strategy": label(s), "Rows purchased": t[s]["rows"], "Requests": t[s]["requests"],
                   "Modelled credits": credits(t[s]["credits"]), "Observed credits": credits(t[s]["observed"]),
                   "Elapsed ms": f"{t[s]['elapsed_ms']:.2f}", "Answers": "equal" if t[s]["equal"] else "MISMATCH"}
                  for s in STRATEGIES])
        st.markdown("**Per request (rows purchased)**")
        st.table([{"Request": e.label, "Employers": "+".join(e.query.employer_ids),
                   "Start": e.query.start.strftime("%d %b"),
                   **{label(s): e.runs[s].receipt.rows_purchased for s in STRATEGIES}} for e in sess.history])
        if not all(t[s]["equal"] for s in STRATEGIES):
            st.error("An answer differs from the fresh reference — savings claims are hidden. Open screen 4.")
        st.download_button("Export session metrics (JSON, no raw postings)",
                           json.dumps(sess.export_session_metrics(), indent=2), "cortex-session-metrics.json",
                           "application/json", key="export_session")
    else:
        st.info("No requests executed in this session yet. Use screens 1–2 or One-click replay.")

    st.divider()
    st.markdown("**MODELLED  /  deterministic benchmark Q1–Q4 (separate stores)**")
    if st.button("Run deterministic benchmark Q1–Q4", key="bench"):
        sess.run_benchmark()
    b = sess.bench
    if b is None:
        st.caption("Cold start included. Modelled at 0.03 credits per row; validation calls counted separately (none in fixture).")
        return
    st.table([{"Strategy": label(s), "Rows purchased": b.rows[s], "Modelled credits": credits(b.credits[s]),
               "Requests": b.requests[s], "Elapsed ms": f"{b.elapsed_ms[s]:.2f}",
               "Answers": "4/4 equal" if all(c.status == "equal" for c in b.comparisons[s]) else "MISMATCH"}
              for s in STRATEGIES])
    if b.savings_claim_allowed:
        pct = b.reduction_vs_best_baseline * 100
        st.success(f"Cortex buys {b.rows['cortex']} rows vs {b.rows['per_company_exact']} for the per-company exact "
                   f"cache: {pct:.0f}% fewer modelled credits ({credits(b.credits['per_company_exact'])} → "
                   f"{credits(b.credits['cortex'])}). Fixture calculation, not a measured provider saving.")
    else:
        st.error("Savings claim hidden. " + " ".join(b.notes))
    st.download_button("Export benchmark metrics (JSON)", json.dumps(export_metrics(b), indent=2),
                       "cortex-benchmark-metrics.json", "application/json", key="export_bench")
