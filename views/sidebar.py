from __future__ import annotations

import streamlit as st

from session import Session, live_provider, live_reuse_allowed
from types_core import ProviderError


def render(sess: Session) -> str:
    st.sidebar.header("Cortex controls")
    source = st.sidebar.radio("Data source", ["Fictional replay", "Live Crustdata"], key="source",
                              help="Fictional replay is the default and the only source used by the benchmark.")
    ws = st.sidebar.selectbox("Workspace", ["W1", "W2"], key="workspace",
                              help="Each workspace has its own isolated stores. Switching forces a cold plan.")
    if ws != sess.workspace:
        sess.workspace = ws
        sess.events.append(f"Workspace switched to {ws}")
    st.sidebar.markdown(f"**Fixture clock:** {sess.clock.now().strftime('%d %b %Y %H:%M')} UTC (frozen)")
    st.sidebar.caption("Coverage lifetime in fixture mode: 5 minutes.")
    if st.sidebar.button("Advance fixture clock +6 min", key="advance"):
        sess.advance_clock(6)
    if st.sidebar.button("One-click replay Q1 -> Q4", key="replay", type="primary"):
        sess.replay()
    if st.sidebar.button("Reset session", key="reset"):
        ws_keep = sess.workspace
        sess.reset()
        sess.workspace = ws_keep
        st.sidebar.success("All four stores, history and clock cleared (this session only).")

    with st.sidebar.expander("Live Crustdata", expanded=source == "Live Crustdata"):
        prov = live_provider()
        if prov.configured:
            st.write("Key status: configured (server environment). The key is never displayed.")
        else:
            st.write("Key status: **not set** - offline mode. Set CRUSTDATA_API_KEY before launch to enable.")
        st.write("Live reuse: " + ("enabled by CORTEX_ALLOW_LIVE_REUSE=1" if live_reuse_allowed()
                                   else "disabled (every live request is strict fresh)"))
        st.number_input("Session row ceiling", min_value=100, max_value=1000, value=300, step=100, key="row_ceiling")
        if st.button("Live probe: GET /account/endpoints (may use credits)", key="probe",
                     disabled=not prov.configured):
            try:
                data = prov.account_endpoints()
                st.success("Probe succeeded. Endpoint list received.")
                st.json(data if isinstance(data, (dict, list)) else {"response": str(data)[:500]})
            except ProviderError as exc:
                st.error(f"{exc.code}: {exc}")
    if sess.events:
        st.sidebar.caption("Recent: " + " · ".join(sess.events[-3:]))
    return source
