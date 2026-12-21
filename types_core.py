"""Typed contracts shared by the planner, provider, UI and benchmark (owner: builder A).

Everything here is pure data. No network, no Streamlit, no global state.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, Optional, Protocol, Sequence, Tuple

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

UTC = timezone.utc

STRATEGIES: Tuple[str, ...] = ("direct", "whole_exact", "per_company_exact", "cortex")
STRATEGY_LABELS: Dict[str, str] = {
    "direct": "Direct (no reuse)",
    "whole_exact": "Whole-request exact",
    "per_company_exact": "Per-company exact",
    "cortex": "Cortex",
}
ALL_FIELDS: Tuple[str, ...] = ("title", "url", "date_added")
FIELD_LABELS: Dict[str, str] = {"title": "Title", "url": "URL", "date_added": "Posted"}
MODELLED_CREDITS_PER_ROW = Decimal("0.03")
FIXTURE_LIFETIME = timedelta(minutes=5)
CRUSTDATA_API_VERSION = "2025-11-01"

JobKey = Tuple[str, str, str]  # (provider, company_id, job_id)


# --------------------------------------------------------------------------- helpers
def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError("datetimes must be timezone-aware (UTC)")
    return dt.astimezone(UTC)


def _json_default(o: Any) -> Any:
    if isinstance(o, datetime):
        return iso(o)
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    raise TypeError(f"not JSON serialisable: {type(o).__name__}")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_json_default)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def filter_fingerprint(filters: Optional[Dict[str, Any]] = None) -> str:
    """Canonical fingerprint of every non-date filter. Must be identical for reuse."""
    return sha256_hex(canonical_json(filters or {}))


NO_FILTER_FP = filter_fingerprint({})


def modelled_credits(rows: int) -> Decimal:
    return (MODELLED_CREDITS_PER_ROW * rows).quantize(Decimal("0.01"))


# --------------------------------------------------------------------------- models
class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)


class Query(_Frozen):
    provider: str = "fixture"
    workspace: str = "W1"
    scope_version: str = "scope-1"
    api_version: str = CRUSTDATA_API_VERSION
    employer_ids: Tuple[str, ...]
    start: datetime  # inclusive
    end: datetime  # exclusive
    fields: Tuple[str, ...] = ALL_FIELDS
    filter_fp: str = NO_FILTER_FP
    fresh_only: bool = False
    label: str = ""

    @field_validator("employer_ids")
    @classmethod
    def _employers(cls, v: Tuple[str, ...]) -> Tuple[str, ...]:
        v = tuple(str(x).strip() for x in v)
        if not v or any(not x for x in v):
            raise ValueError("select at least one employer")
        if len(set(v)) != len(v):
            raise ValueError("duplicate employer IDs")
        return tuple(sorted(v))

    @field_validator("fields")
    @classmethod
    def _fields(cls, v: Tuple[str, ...]) -> Tuple[str, ...]:
        if not v:
            raise ValueError("select at least one field")
        unknown = set(v) - set(ALL_FIELDS)
        if unknown:
            raise ValueError(f"unknown fields: {sorted(unknown)}")
        return tuple(f for f in ALL_FIELDS if f in set(v))

    @field_validator("start", "end")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return as_utc(v)

    @model_validator(mode="after")
    def _range(self) -> "Query":
        if not self.start < self.end:
            raise ValueError("start must be before the exclusive end")
        return self

    def semantics(self) -> list:
        return [self.provider, self.workspace, self.scope_version, self.api_version, self.filter_fp]

    def fingerprint(self) -> str:
        """Exact-request identity (freshness flag excluded)."""
        return sha256_hex(canonical_json([self.semantics(), list(self.employer_ids), self.start, self.end, list(self.fields)]))

    def window_days(self) -> float:
        return (self.end - self.start).total_seconds() / 86400


class Job(_Frozen):
    provider: str
    company_id: str
    job_id: str
    title: str
    url: str
    date_added: datetime

    @field_validator("date_added")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return as_utc(v)

    def key(self) -> JobKey:
        return (self.provider, self.company_id, self.job_id)

    def projected(self, fields: Sequence[str]) -> Dict[str, str]:
        d = {"provider": self.provider, "company_id": self.company_id, "job_id": self.job_id}
        for f in fields:
            v = getattr(self, f)
            d[f] = iso(v) if isinstance(v, datetime) else str(v)
        return d


class Coverage(_Frozen):
    id: str
    strategy: str
    provider: str
    workspace: str
    scope_version: str
    api_version: str
    filter_fp: str
    employer: str
    start: datetime
    end: datetime
    fields: Tuple[str, ...]
    fetched_at: datetime
    expires_at: datetime
    generation: int
    row_refs: Tuple[JobKey, ...]
    complete: bool


class Decision(_Frozen):
    employer: str
    hit: bool
    reason: str
    coverage_id: Optional[str] = None
    coverage_start: Optional[datetime] = None
    coverage_end: Optional[datetime] = None
    generation: int = 0


class Plan(_Frozen):
    strategy: str
    query: Query
    decisions: Tuple[Decision, ...]
    missing: Tuple[str, ...]
    planned_at: datetime
    generations: Dict[str, int]
    bank_version: int

    def hits(self) -> Tuple[str, ...]:
        return tuple(d.employer for d in self.decisions if d.hit)


class ProviderResult(_Frozen):
    rows: Tuple[Job, ...]
    pages: int
    complete: bool
    credits_observed: Optional[Decimal] = None
    snapshot_id: str = "unknown"


class Receipt(_Frozen):
    strategy: str
    query_label: str
    query_fp: str
    workspace: str
    fields: Tuple[str, ...]
    decisions: Tuple[Decision, ...]
    missing: Tuple[str, ...]
    rows_purchased: int
    rows_returned: int
    requests: int
    pages: int
    credits_modelled: Decimal
    credits_observed: Optional[Decimal]
    cost_source: str  # "observed" | "modelled"
    completed: bool
    elapsed_ms: float
    executed_at: datetime
    data_age_seconds: Dict[str, float]
    sources: Dict[str, str]
    provider_snapshot: str


class Run(_Frozen):
    receipt: Receipt
    rows: Tuple[Job, ...]

    def ids(self) -> Tuple[str, ...]:
        return tuple(j.job_id for j in self.rows)


class Comparison(_Frozen):
    status: str  # "equal" | "different" | "inconclusive"
    missing: Tuple[str, ...]
    extra: Tuple[str, ...]
    duplicate: Tuple[str, ...]
    changed: Tuple[str, ...]
    fields: Tuple[str, ...]
    run_digest: str
    reference_digest: str
    compared_at: datetime
    run_snapshot: str
    reference_snapshot: str
    note: str = ""

    def differences(self) -> int:
        return len(self.missing) + len(self.extra) + len(self.duplicate) + len(self.changed)


# --------------------------------------------------------------------------- errors
class CortexError(Exception):
    code = "error"


class ProviderError(CortexError):
    code = "provider_error"


class OfflineMode(ProviderError):
    code = "offline"


class AuthDenied(ProviderError):
    code = "auth_denied"


class RateLimited(ProviderError):
    code = "rate_limited"

    def __init__(self, message: str, retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after


class MalformedResponse(ProviderError):
    code = "malformed"


class ProviderTimeout(ProviderError):
    code = "timeout"


class RepeatedCursor(ProviderError):
    code = "repeated_cursor"


class IncompletePage(ProviderError):
    code = "incomplete_page"


class MissingTime(ProviderError):
    code = "missing_time"


class ConflictingDuplicate(ProviderError):
    code = "conflicting_duplicate"


class OutOfScopeRow(ProviderError):
    code = "out_of_scope_row"


class StalePlan(CortexError):
    code = "stale_plan"


class GenerationChanged(CortexError):
    code = "generation_changed"


# --------------------------------------------------------------------------- provider interface
class Provider(Protocol):
    name: str
    snapshot_id: str

    def search(
        self,
        employer_ids: Sequence[str],
        start: datetime,
        end: datetime,
        fields: Sequence[str],
        filter_fp: str,
    ) -> ProviderResult: ...
