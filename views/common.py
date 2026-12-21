from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

import streamlit as st

from types_core import STRATEGY_LABELS


def day(dt: Optional[datetime]) -> str:
    return "-" if dt is None else dt.strftime("%d %b %Y")


def interval(start: Optional[datetime], end: Optional[datetime]) -> str:
    if start is None or end is None:
        return "None"
    return f"{start.strftime('%b %d')} - {end.strftime('%b %d')}"


def credits(value: Optional[Decimal]) -> str:
    return "unknown" if value is None else f"{value:.2f}"


def label(strategy: str) -> str:
    return STRATEGY_LABELS[strategy]


def banner(source: str, scope: str) -> None:
    st.markdown(f"**{source}  /  {scope}**")
