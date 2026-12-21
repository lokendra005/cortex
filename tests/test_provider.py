import json
from datetime import datetime

import httpx
import pytest

from fixture import START_7D, WINDOW_END
from provider import CrustdataProvider, FixtureProvider, collect_pages
from types_core import (ALL_FIELDS, NO_FILTER_FP, UTC, AuthDenied, MalformedResponse, OfflineMode, ProviderTimeout,
                        RateLimited, RepeatedCursor)

KEY = "sk-test-secret-value"


def listing(i, company=631):
    return {"crustdata_job_id": i, "company": {"basic_info": {"crustdata_company_id": company}},
            "job_details": {"title": f"Job {i}", "url": f"https://x.example.invalid/{i}"},
            "metadata": {"date_added": "2026-12-14T12:00:00Z"}}


def make(handler, **kw):
    return CrustdataProvider(KEY, client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)


def test_missing_key_is_offline():
    p = CrustdataProvider(None)
    with pytest.raises(OfflineMode):
        p.search(["1"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)
    assert not p.configured


def test_repr_never_contains_secret():
    assert KEY not in repr(CrustdataProvider(KEY))


def test_search_body_headers_pagination_and_credits():
    seen = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        seen.append((req, body))
        assert req.url.path == "/job/search"
        assert req.headers["authorization"] == f"Bearer {KEY}"
        assert req.headers["x-api-version"] == "2025-11-01"
        conds = body["filters"]["conditions"]
        assert body["filters"]["op"] == "and" and body["limit"] == 100
        assert conds[0] == {"field": "company.basic_info.company_id", "type": "in", "value": [631]}
        assert conds[1] == {"field": "metadata.date_added", "type": "=>", "value": "2026-12-12T00:00:00Z"}
        assert conds[2] == {"field": "metadata.date_added", "type": "<", "value": "2026-12-19T00:00:00Z"}
        assert "crustdata_job_id" in body["fields"] and "company.basic_info.crustdata_company_id" in body["fields"]
        if "cursor" not in body:
            return httpx.Response(200, json={"job_listings": [listing(1), listing(2)], "next_cursor": "c2"},
                                  headers={"x-credits-used": "0.06"})
        assert body["cursor"] == "c2"
        return httpx.Response(200, json={"job_listings": [listing(3)], "next_cursor": None},
                              headers={"x-credits-used": "0.03"})

    res = make(handler).search(["631"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)
    assert [j.job_id for j in res.rows] == ["1", "2", "3"] and res.complete and res.pages == 2
    assert str(res.credits_observed) == "0.09"


def test_unknown_cost_stays_unknown():
    res = make(lambda r: httpx.Response(200, json={"job_listings": [listing(1)]})).search(
        ["631"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)
    assert res.credits_observed is None


def test_repeated_cursor_aborts():
    h = lambda r: httpx.Response(200, json={"job_listings": [listing(1)], "next_cursor": "same"})  # noqa: E731
    with pytest.raises(RepeatedCursor):
        make(h).search(["631"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)


def test_page_ceiling_marks_incomplete():
    n = {"i": 0}

    def h(r):
        n["i"] += 1
        return httpx.Response(200, json={"job_listings": [listing(n["i"])], "next_cursor": f"c{n['i']}"})

    res = make(h, max_pages=2, row_ceiling=1000).search(["631"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)
    assert not res.complete and res.pages == 2


@pytest.mark.parametrize("status,error", [(401, AuthDenied), (403, AuthDenied), (429, RateLimited),
                                          (500, MalformedResponse)])
def test_http_errors_surface_separately(status, error):
    h = lambda r: httpx.Response(status, headers={"Retry-After": "7"}, json={})  # noqa: E731
    with pytest.raises(error) as exc:
        make(h).search(["631"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)
    if status == 429:
        assert exc.value.retry_after == 7.0
    assert KEY not in str(exc.value)


def test_malformed_payloads():
    for payload in ([1, 2], {"job_listings": "nope"}, {"job_listings": [{"no": "ids"}]}):
        with pytest.raises(MalformedResponse):
            make(lambda r, p=payload: httpx.Response(200, json=p)).search(
                ["631"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)
    with pytest.raises(MalformedResponse):
        make(lambda r: httpx.Response(200, content=b"<html>")).search(
            ["631"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)


def test_non_numeric_live_ids_rejected():
    with pytest.raises(MalformedResponse):
        CrustdataProvider.search_body(["A"], START_7D, WINDOW_END)


def test_timeout():
    def h(r):
        raise httpx.ReadTimeout("slow", request=r)

    with pytest.raises(ProviderTimeout):
        make(h).search(["631"], START_7D, WINDOW_END, ALL_FIELDS, NO_FILTER_FP)


def test_identify_matches_and_account_probe():
    def h(r):
        if r.url.path == "/account/endpoints":
            return httpx.Response(200, json={"endpoints": ["job/search"]})
        assert json.loads(r.content) == {"domains": ["stripe.com"]}
        return httpx.Response(200, json=[{"matched_on": "stripe.com", "matches": [
            {"confidence_score": 0.98, "company_data": {"crustdata_company_id": 631,
                                                        "basic_info": {"name": "Stripe"}}}]}])

    p = make(h)
    m = p.identify("stripe.com")
    assert m == [{"input": "stripe.com", "matched_on": "stripe.com", "input_matches": True,
                  "crustdata_company_id": "631", "name": "Stripe", "confidence_score": 0.98}]
    assert p.account_endpoints() == {"endpoints": ["job/search"]}


def test_fixture_pages_through_collector():
    res = FixtureProvider(page_size=2).search(("A", "B"), datetime(2026, 11, 19, tzinfo=UTC), WINDOW_END,
                                              ALL_FIELDS, NO_FILTER_FP)
    assert len(res.rows) == 10 and res.pages == 5 and res.complete and res.credits_observed is None
