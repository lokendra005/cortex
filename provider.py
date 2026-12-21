"""Provider adapters (owner: builder A).

* FixtureProvider  - offline replay of the twelve fictional rows, shaped like Crustdata pages.
* CrustdataProvider - live HTTPX client for Company Identify and indexed Job Search.

Both feed the same page collector, so cursor loops, incomplete pages, missing times and
conflicting duplicates are detected identically. External text is treated as data only.
"""
from __future__ import annotations

import os
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import httpx

from fixture import FIXTURE_PROVIDER, FIXTURE_SNAPSHOT, fixture_jobs
from types_core import (
    CRUSTDATA_API_VERSION,
    AuthDenied,
    ConflictingDuplicate,
    IncompletePage,
    Job,
    MalformedResponse,
    MissingTime,
    OfflineMode,
    ProviderResult,
    ProviderTimeout,
    RateLimited,
    RepeatedCursor,
    iso,
)

CRUSTDATA_BASE_URL = "https://api.crustdata.com"
PAGE_LIMIT = 100
TIMEOUT_SECONDS = 5.0

PageFetcher = Callable[[Optional[str]], Tuple[Any, Optional[Decimal]]]


# --------------------------------------------------------------------------- parsing
def _dig(obj: Any, *path: str) -> Any:
    cur = obj
    for p in path:
        if not isinstance(cur, dict) or p not in cur:
            return None
        cur = cur[p]
    return cur


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise MissingTime("job listing has no metadata.date_added")
    text = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise MissingTime(f"unparseable metadata.date_added: {value[:40]!r}") from exc
    if dt.tzinfo is None:
        raise MissingTime("metadata.date_added has no timezone")
    return dt


def parse_listing(raw: Any, provider: str) -> Job:
    if not isinstance(raw, dict):
        raise MalformedResponse("job listing is not an object")
    job_id = raw.get("crustdata_job_id")
    company_id = _dig(raw, "company", "basic_info", "crustdata_company_id")
    if job_id is None or company_id is None:
        raise MalformedResponse("job listing lacks crustdata_job_id or company.basic_info.crustdata_company_id")
    date_added = _parse_time(_dig(raw, "metadata", "date_added"))
    title = _dig(raw, "job_details", "title")
    url = _dig(raw, "job_details", "url")
    return Job(
        provider=provider,
        company_id=str(company_id),
        job_id=str(job_id),
        title="" if title is None else str(title),
        url="" if url is None else str(url),
        date_added=date_added,
    )


def collect_pages(fetch_page: PageFetcher, provider: str, max_pages: int, snapshot_id: str) -> ProviderResult:
    """Read every page until next_cursor is exhausted.

    Stopping early (page ceiling) yields complete=False: such a read must never become coverage.
    """
    seen_cursors: Set[str] = set()
    rows: Dict[Tuple[str, str, str], Job] = {}
    order: List[Tuple[str, str, str]] = []
    credits: Optional[Decimal] = Decimal("0")
    credits_known = True
    cursor: Optional[str] = None
    pages = 0
    while True:
        if pages >= max_pages:
            return ProviderResult(rows=tuple(rows[k] for k in order), pages=pages, complete=False,
                                  credits_observed=credits if credits_known else None, snapshot_id=snapshot_id)
        payload, page_credits = fetch_page(cursor)
        pages += 1
        if page_credits is None:
            credits_known = False
        elif credits is not None:
            credits += page_credits
        if not isinstance(payload, dict):
            raise MalformedResponse("job search response is not an object")
        listings = payload.get("job_listings")
        next_cursor = payload.get("next_cursor")
        if listings is None:
            raise IncompletePage("page has no job_listings array")
        if not isinstance(listings, list):
            raise MalformedResponse("job_listings is not an array")
        for raw in listings:
            job = parse_listing(raw, provider)
            k = job.key()
            if k in rows:
                if rows[k] != job:
                    raise ConflictingDuplicate(f"conflicting duplicate for job {job.job_id}")
                continue
            rows[k] = job
            order.append(k)
        if next_cursor in (None, ""):
            break
        if not isinstance(next_cursor, str):
            raise MalformedResponse("next_cursor is not a string")
        if next_cursor in seen_cursors or next_cursor == cursor:
            raise RepeatedCursor(f"cursor repeated after {pages} pages")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    return ProviderResult(rows=tuple(rows[k] for k in order), pages=pages, complete=True,
                          credits_observed=credits if credits_known else None, snapshot_id=snapshot_id)


# --------------------------------------------------------------------------- fixture
FIXTURE_FAULTS = ("repeat_cursor", "incomplete_page", "missing_time", "conflict_dup", "truncate")


def _to_listing(job: Job) -> Dict[str, Any]:
    return {
        "crustdata_job_id": job.job_id,
        "company": {"basic_info": {"crustdata_company_id": job.company_id}},
        "job_details": {"title": job.title, "url": job.url},
        "metadata": {"date_added": iso(job.date_added)},
    }


class FixtureProvider:
    """Offline provider over fictional rows. Observed credits are unknown (None)."""

    name = FIXTURE_PROVIDER

    def __init__(self, jobs: Optional[List[Job]] = None, page_size: int = 4, faults: Sequence[str] = (),
                 snapshot_id: str = FIXTURE_SNAPSHOT, max_pages: int = 50,
                 on_search: Optional[Callable[[Sequence[str]], None]] = None):
        self.jobs = list(jobs) if jobs is not None else fixture_jobs()
        self.page_size = page_size
        self.faults = set(faults)
        unknown = self.faults - set(FIXTURE_FAULTS)
        if unknown:
            raise ValueError(f"unknown faults {sorted(unknown)}")
        self.snapshot_id = snapshot_id
        self.max_pages = 1 if "truncate" in self.faults else max_pages
        self.calls: List[Tuple[Tuple[str, ...], datetime, datetime]] = []
        self.on_search = on_search

    def search(self, employer_ids, start, end, fields, filter_fp) -> ProviderResult:
        employers = tuple(sorted(employer_ids))
        self.calls.append((employers, start, end))
        wanted = set(employers)
        matched = sorted((j for j in self.jobs if j.company_id in wanted and start <= j.date_added < end),
                         key=lambda j: j.key())
        listings = [_to_listing(j) for j in matched]
        if "missing_time" in self.faults and listings:
            listings[0] = dict(listings[0], metadata={})
        if "conflict_dup" in self.faults and listings:
            dup = _to_listing(matched[0])
            dup["job_details"] = dict(dup["job_details"], title=dup["job_details"]["title"] + " (edited)")
            listings.append(dup)
        size = max(1, self.page_size)
        chunks = [listings[i:i + size] for i in range(0, len(listings), size)] or [[]]

        def fetch(cursor: Optional[str]):
            idx = 0 if cursor is None else int(cursor.split("-")[1])
            payload: Dict[str, Any] = {"job_listings": chunks[idx]}
            if "incomplete_page" in self.faults and idx == 1:
                payload = {"next_cursor": None}
            if idx + 1 < len(chunks):
                payload["next_cursor"] = "page-1" if "repeat_cursor" in self.faults else f"page-{idx + 1}"
            if "repeat_cursor" in self.faults:
                payload["next_cursor"] = "page-1"
            return payload, None

        result = collect_pages(fetch, self.name, self.max_pages, self.snapshot_id)
        if self.on_search is not None:
            self.on_search(employers)
        return result


# --------------------------------------------------------------------------- live
class CrustdataProvider:
    """Live client. The key stays server-side and is never printed, logged or exported."""

    name = "crustdata"

    def __init__(self, api_key: Optional[str], client: Optional[httpx.Client] = None,
                 base_url: str = CRUSTDATA_BASE_URL, timeout: float = TIMEOUT_SECONDS,
                 max_pages: int = 5, row_ceiling: int = 300):
        self._api_key = api_key or None
        self._client = client
        self.base_url = base_url
        self.timeout = timeout
        self.max_pages = max_pages
        self.row_ceiling = row_ceiling
        self.snapshot_id = "crustdata-live"
        self.last_credits: Optional[Decimal] = None

    @classmethod
    def from_env(cls, **kwargs) -> "CrustdataProvider":
        return cls(os.environ.get("CRUSTDATA_API_KEY"), **kwargs)

    @property
    def configured(self) -> bool:
        return self._api_key is not None

    def __repr__(self) -> str:  # never reveal the secret
        return f"CrustdataProvider(configured={self.configured}, base_url={self.base_url!r})"

    # -- transport
    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "x-api-version": CRUSTDATA_API_VERSION,
            "Content-Type": "application/json",
        }

    def _request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Tuple[Any, Optional[Decimal]]:
        if not self.configured:
            raise OfflineMode("no CRUSTDATA_API_KEY in the server environment - offline mode")
        client = self._client or httpx.Client(timeout=self.timeout)
        try:
            resp = client.request(method, self.base_url + path, json=body, headers=self._headers(),
                                  timeout=self.timeout)
        except httpx.TimeoutException as exc:
            raise ProviderTimeout(f"{path} timed out after {self.timeout:.0f}s") from exc
        except httpx.HTTPError as exc:
            raise MalformedResponse(f"{path} transport error: {type(exc).__name__}") from exc
        finally:
            if self._client is None:
                client.close()
        if resp.status_code in (401, 403):
            raise AuthDenied(f"{path} denied ({resp.status_code}) - check key scope and endpoint access")
        if resp.status_code == 429:
            retry = resp.headers.get("Retry-After")
            try:
                retry_after = float(retry) if retry is not None else None
            except ValueError:
                retry_after = None
            raise RateLimited(f"{path} rate limited; retry after {retry or 'unknown'}s", retry_after)
        if resp.status_code >= 400:
            raise MalformedResponse(f"{path} returned HTTP {resp.status_code}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise MalformedResponse(f"{path} returned non-JSON") from exc
        credits: Optional[Decimal] = None
        raw = resp.headers.get("x-credits-used")
        if raw is not None:
            try:
                credits = Decimal(raw)
            except InvalidOperation:
                credits = None
        self.last_credits = credits
        return payload, credits

    # -- endpoints
    def account_endpoints(self) -> Any:
        payload, _ = self._request("GET", "/account/endpoints")
        return payload

    def identify(self, domain: str) -> List[Dict[str, Any]]:
        payload, _ = self._request("POST", "/company/identify", {"domains": [domain]})
        items = payload if isinstance(payload, list) else [payload]
        out: List[Dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                raise MalformedResponse("identify item is not an object")
            matched_on = item.get("matched_on")
            for m in item.get("matches") or []:
                cid = _dig(m, "company_data", "crustdata_company_id")
                if cid is None:
                    continue
                out.append({
                    "input": domain,
                    "matched_on": matched_on,
                    "input_matches": str(matched_on).lower() == domain.lower() if matched_on else False,
                    "crustdata_company_id": str(cid),
                    "name": str(_dig(m, "company_data", "basic_info", "name") or ""),
                    "confidence_score": m.get("confidence_score"),
                })
        return out

    @staticmethod
    def search_body(employer_ids: Sequence[str], start: datetime, end: datetime,
                    cursor: Optional[str] = None) -> Dict[str, Any]:
        try:
            ids = [int(x) for x in employer_ids]
        except ValueError as exc:
            raise MalformedResponse("live company IDs must be numeric Crustdata IDs") from exc
        body: Dict[str, Any] = {
            "filters": {
                "op": "and",
                "conditions": [
                    {"field": "company.basic_info.company_id", "type": "in", "value": ids},
                    {"field": "metadata.date_added", "type": "=>", "value": iso(start)},
                    {"field": "metadata.date_added", "type": "<", "value": iso(end)},
                ],
            },
            "fields": [
                "crustdata_job_id",
                "company.basic_info.crustdata_company_id",
                "job_details.title",
                "job_details.url",
                "metadata.date_added",
            ],
            "limit": PAGE_LIMIT,
        }
        if cursor:
            body["cursor"] = cursor
        return body

    def search(self, employer_ids, start, end, fields, filter_fp) -> ProviderResult:
        if not self.configured:
            raise OfflineMode("no CRUSTDATA_API_KEY in the server environment - offline mode")
        state = {"rows_seen": 0}
        page_cap = max(1, min(self.max_pages, self.row_ceiling // PAGE_LIMIT or 1))

        def fetch(cursor: Optional[str]):
            payload, credits = self._request("POST", "/job/search", self.search_body(employer_ids, start, end, cursor))
            if isinstance(payload, dict) and isinstance(payload.get("job_listings"), list):
                state["rows_seen"] += len(payload["job_listings"])
            return payload, credits

        return collect_pages(fetch, self.name, page_cap, self.snapshot_id)
