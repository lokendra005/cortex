from __future__ import annotations

from datetime import date, datetime

import streamlit as st

from fixture import EMPLOYERS, WINDOW_END, fixture_jobs
from session import PRESETS, Session, live_provider, live_reuse_allowed
from types_core import ALL_FIELDS, FIELD_LABELS, UTC, ProviderError
from views.common import banner, day


def render(sess: Session, source: str) -> None:
    st.subheader("Screen 1 — Query builder")
    banner("FIXTURE" if source == "Fictional replay" else "LIVE (fresh only)", sess.workspace)
    if source != "Fictional replay":
        _live(sess)
        return

    with st.expander("Fictional data: 12 rows, UTC, start inclusive / end exclusive", expanded=False):
        st.dataframe(
            [{"Employer": j.company_id, "ID": j.job_id, "Title": j.title, "Posted (UTC)": j.date_added.strftime("%d %b %Y %H:%M")}
             for j in fixture_jobs()],
            hide_index=True, use_container_width=True)

    with st.form("query_form"):
        st.markdown("**Companies**")
        cols = st.columns(len(EMPLOYERS))
        picked = {e: cols[i].checkbox(f"Company {e}", value=e in ("A", "B"), key=f"emp_{e}")
                  for i, e in enumerate(EMPLOYERS)}
        preset = st.radio("Lookback", list(PRESETS) + ["Custom start"], key="preset", horizontal=True)
        custom = st.date_input("Custom start (inclusive, UTC)", value=date(2026, 11, 19),
                               min_value=date(2026, 10, 1), max_value=date(2026, 12, 18), key="custom_start")
        fields = st.multiselect("Fields (all are compared)", list(ALL_FIELDS), default=list(ALL_FIELDS),
                                format_func=lambda f: FIELD_LABELS[f], key="fields")
        fresh = st.checkbox("Fresh-only (strict fresh request bypasses reusable coverage)", key="fresh")
        st.caption(f"Exclusive end = {day(WINDOW_END)} · non-date filters identical · fixture clock")
        submitted = st.form_submit_button("Preview query plan", type="primary")

    if submitted:
        employers = [e for e, on in picked.items() if on]
        if not employers:
            st.error("Preview disabled: select at least one employer.")
            return
        start = PRESETS.get(preset) or datetime(custom.year, custom.month, custom.day, tzinfo=UTC)
        try:
            q = sess.build_query(employers, start, fields, fresh)
        except ValueError as exc:
            st.error(f"Preview disabled: {exc}")
            return
        sess.preview(q)
        st.success(f"Plan {q.label} ready — open **2 · Coverage plan**. Planning made no network calls.")

    st.table([
        {"Control": "Fields", "Value": ", ".join(FIELD_LABELS[f] for f in ALL_FIELDS), "Effect": "Compare all"},
        {"Control": "Start", "Value": "19 Nov 2026 / 12 Dec 2026", "Effect": "Inclusive"},
        {"Control": "Freshness", "Value": "Fixture clock", "Effect": "Cold start on first run"},
    ])


def _live(sess: Session) -> None:
    prov = live_provider()
    prov.row_ceiling = int(st.session_state.get("row_ceiling", 300))
    if not prov.configured:
        st.warning("No CRUSTDATA_API_KEY — offline mode. Live search is disabled; use Fictional replay.")
        return
    st.info("Live mode is strict fresh: reuse is disabled unless explicitly configured. "
            "Live rows are kept in memory only and never enter the fixture benchmark.")
    with st.form("identify_form"):
        domain = st.text_input("Identify a company by domain", value="stripe.com", key="identify_domain")
        go = st.form_submit_button("Identify (may use credits)")
    if go:
        try:
            matches = prov.identify(domain.strip())
            st.dataframe(matches or [{"result": "no match"}], hide_index=True)
        except ProviderError as exc:
            st.error(f"{exc.code}: {exc}")
    with st.form("live_search"):
        ids = st.text_input("Crustdata company IDs (numeric, comma separated)", key="live_ids")
        days = st.selectbox("Lookback days", [7, 30], key="live_days")
        run = st.form_submit_button(f"Run live fresh search (spends credits, row ceiling {prov.row_ceiling})")
    if run:
        from datetime import timedelta
        try:
            employers = [x.strip() for x in ids.split(",") if x.strip()]
            end = datetime.now(tz=UTC).replace(hour=0, minute=0, second=0, microsecond=0)
            res = prov.search(employers, end - timedelta(days=int(days)), end, ALL_FIELDS, "")
            st.write(f"Rows: {len(res.rows)} · pages: {res.pages} · complete: {res.complete} · "
                     f"credits observed: {'unknown' if res.credits_observed is None else res.credits_observed}")
            if not res.complete:
                st.warning("Stopped before the final page: incomplete — not usable as coverage.")
            st.dataframe([{"job_id": j.job_id, "company": j.company_id, "title": j.title,
                           "posted": j.date_added.isoformat()} for j in res.rows], hide_index=True)
        except (ProviderError, ValueError) as exc:
            st.error(f"{getattr(exc, 'code', 'invalid')}: {exc}")
