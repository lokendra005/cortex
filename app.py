"""Cortex — buy only the missing rows. Streamlit entry point (owner: builder B).

Launch: python -m streamlit run app.py --server.address 127.0.0.1
"""
from __future__ import annotations

import streamlit as st

from session import Session
from views import comparison, inspector, plan_view, query_builder, sidebar

st.set_page_config(page_title="Cortex — buy only the missing rows", layout="wide")

if "cortex" not in st.session_state:
    st.session_state["cortex"] = Session()
sess: Session = st.session_state["cortex"]

source = sidebar.render(sess)
st.title("Cortex · buy only the missing rows")
st.caption("Fictional replay by default. Every number is computed from run receipts. "
           "Modelled credits (0.03/row) are not measured provider savings.")

flash = getattr(sess, "flash", None)
if flash:
    st.info(flash)
    sess.flash = None

t1, t2, t3, t4 = st.tabs(["1 · Query builder", "2 · Coverage plan", "3 · Four-strategy comparison",
                          "4 · Answer inspector"])
with t1:
    query_builder.render(sess, source)
with t2:
    plan_view.render(sess)
with t3:
    comparison.render(sess)
with t4:
    inspector.render(sess)
