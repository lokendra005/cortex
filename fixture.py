"""The twelve-row fictional reference workload (section 3) and a frozen clock."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable, List, Optional, Union

from types_core import ALL_FIELDS, NO_FILTER_FP, UTC, Job, Query, as_utc

FIXTURE_PROVIDER = "fixture"
FIXTURE_SNAPSHOT = "fixture-v1"
FIXTURE_NOW = datetime(2026, 12, 19, 0, 0, tzinfo=UTC)  # frozen replay clock
WINDOW_END = datetime(2026, 12, 19, 0, 0, tzinfo=UTC)  # exclusive end of every query
START_30D = datetime(2026, 11, 19, 0, 0, tzinfo=UTC)
START_7D = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)
EMPLOYERS = ("A", "B", "C")

_ROWS = [
    ("A", "A1", 11, 20, "Data Engineer"),
    ("A", "A2", 11, 25, "Backend Engineer"),
    ("A", "A3", 12, 1, "Product Analyst"),
    ("A", "A4", 12, 11, "Site Reliability Engineer"),
    ("A", "A5", 12, 12, "Machine Learning Engineer"),
    ("A", "A6", 12, 18, "Frontend Engineer"),
    ("B", "B1", 11, 21, "Account Executive"),
    ("B", "B2", 11, 28, "Support Lead"),
    ("B", "B3", 12, 6, "Data Scientist"),
    ("B", "B4", 12, 15, "Platform Engineer"),
    ("C", "C1", 12, 13, "Security Engineer"),
    ("C", "C2", 12, 16, "Research Scientist"),
]


def fixture_jobs() -> List[Job]:
    """Twelve fictional postings. All at noon UTC in 2026, unique example.invalid URLs."""
    return [
        Job(
            provider=FIXTURE_PROVIDER,
            company_id=company,
            job_id=job_id,
            title=f"{title} ({job_id})",
            url=f"https://jobs-{company.lower()}.example.invalid/postings/{job_id.lower()}",
            date_added=datetime(2026, month, day, 12, 0, tzinfo=UTC),
        )
        for company, job_id, month, day, title in _ROWS
    ]


def make_query(
    employers: Iterable[str],
    start: datetime,
    end: datetime = WINDOW_END,
    workspace: str = "W1",
    label: str = "",
    fields=ALL_FIELDS,
    fresh_only: bool = False,
    provider: str = FIXTURE_PROVIDER,
    filter_fp: str = NO_FILTER_FP,
    scope_version: str = "scope-1",
) -> Query:
    return Query(
        provider=provider,
        workspace=workspace,
        employer_ids=tuple(employers),
        start=start,
        end=end,
        fields=tuple(fields),
        fresh_only=fresh_only,
        label=label,
        filter_fp=filter_fp,
        scope_version=scope_version,
    )


def benchmark_queries(workspace: str = "bench") -> List[Query]:
    """Q1 -> Q4 from section 3. Expected returned row counts: 10, 3, 3, 5."""
    return [
        make_query(("A", "B"), START_30D, workspace=workspace, label="Q1"),
        make_query(("A", "B"), START_7D, workspace=workspace, label="Q2"),
        make_query(("A", "B"), START_7D, workspace=workspace, label="Q3"),
        make_query(("A", "B", "C"), START_7D, workspace=workspace, label="Q4"),
    ]


def reference_answer(query: Query, jobs: Optional[List[Job]] = None) -> List[Job]:
    """Independent direct filter over the fixture rows (no cache, no provider code)."""
    rows = jobs if jobs is not None else fixture_jobs()
    wanted = set(query.employer_ids)
    out = [j for j in rows if j.company_id in wanted and query.start <= j.date_added < query.end]
    return sorted(out, key=lambda j: j.key())


class FrozenClock:
    """Deterministic clock. Only moves when told to."""

    def __init__(self, now: datetime = FIXTURE_NOW):
        self._now = as_utc(now)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: Union[timedelta, float]) -> datetime:
        if not isinstance(delta, timedelta):
            delta = timedelta(seconds=float(delta))
        self._now = self._now + delta
        return self._now

    def set(self, now: datetime) -> None:
        self._now = as_utc(now)
