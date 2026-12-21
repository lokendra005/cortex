# Cortex | End-to-end build manual

Use this as the project specification. Read the complete document for context and implement only the requested phase. Prompts are at the end.

## 1. Cortex  /  Buy only the missing rows

An engineer tests whether an AI research agent can reuse previous job-search results safely. Each request gets a visible plan, a cost receipt and a comparison against a fresh filtered answer.

> Demo result   •   On the fixed example, Cortex buys 12 rows across four requests. A per-company exact cache buys 15. The 20% reduction is a fixture calculation, not a measured provider saving.

### What the user does

- **01   Choose data** — Start in Fictional replay. Review the twelve rows, date semantics and field set. Select companies A and B for the first 30-day interval.

- **02   Buy once** — Run the cold search. Every strategy receives the same ten rows. Inspect the recorded coverage and completion marker for each employer.

- **03   Narrow** — Reduce the window to seven days. Cortex reuses both companies. The verified answer still contains A5, A6 and B4. Repeat unchanged to show ordinary caching.

- **04   Add C** — Expand the set to A, B and C. Only C needs a lookup. Inspect the two new IDs. Compare totals against all three baselines.

- **05   Challenge** — Invalidate B and rerun. Change the workspace and require a miss. Show why each reuse decision was allowed or refused.

### Scope for the first working version

Build one structured query over company IDs and job posting dates. Keep non-date filters identical. Do not attempt arbitrary natural-language parsing, semantic similarity, distributed caching or automatic live change detection. Provider credits, model spend and wall-clock time are separate metrics.

### The 60-second demo

Show a direct query next to Cortex. Change the date, repeat, then add C. Open the field-level equality check. Ask a judge to invalidate one employer. End on the most competitive baseline, including overhead and data age.

> Plan for two builders. Code only during the 11 am–5 pm build window. Freeze at 5 pm and keep the app running locally for demos at 5:15 pm. Disclose reused libraries.

## 2. Architecture and repository

One local application serves the screens and the decision engine. A separate provider adapter keeps the demo usable offline. Arrows show the direction of calls.

Screen → Streamlit • query form, plan, comparison and evidence drawer

Application → Validate → plan per employer → fetch gaps → combine rows → compare exact answers

Local state → Session memory • isolated strategy stores

Provider → HTTPX • indexed Jobs Search or fixture

### Stack and design choices

Use Python 3.11+, Streamlit, Pydantic, HTTPX, hashlib and pytest. Store each cache in session state partitioned by workspace and strategy. No Redis, model key or shared global cache. A deterministic clock makes fixture expiry testable. Keep raw live data out of persistent files.

### Module ownership

- **A   types_core.py** — Define Query, Job, Coverage, Plan, Receipt and a provider interface for fixture and network clients.

- **A   planner.py** — Pure functions for four strategies, validity checks and missing employer sets. Each strategy has independent state.

- **A   provider.py** — Read fixture rows or paginated Crustdata responses. Record page receipts and detect incomplete or conflicting data.

- **B   app.py, views/** — Render the controls, reason table, answer comparison and failure states. Do not execute a request just because the UI reran.

- **B   benchmark.py** — Replay fixed queries, compare normalized outputs, track credits and export metrics without raw posting records.

> Keep live reuse disabled until scope and retention are permitted. Clear the session on logout. A strict fresh request always bypasses reusable coverage.

## 3. The twelve-row reference workload

Use UTC throughout the fixture. All dates are in 2026 at noon. Give each ID a stable title and unique example.invalid URL. The start is inclusive and the end is exclusive. Freeze the test clock during replay.

- **Employer A** — A1 Nov 20 · A2 Nov 25 · A3 Dec 1 · A4 Dec 11 · A5 Dec 12 · A6 Dec 18.

- **Employer B** — B1 Nov 21 · B2 Nov 28 · B3 Dec 6 · B4 Dec 15.

- **Employer C** — C1 Dec 13 · C2 Dec 16.

- **Q1 → Q4** — Q1 A+B from Nov 19. Q2 A+B from Dec 12. Q3 repeat Q2. Q4 A+B+C from Dec 12. All end Dec 19. Returned row counts are 10, 3, 3 and 5.

- **Rows purchased** — Direct 10+3+3+5 = 21. Whole-request exact 10+3+0+5 = 18. Per-company exact 10+3+0+2 = 15. Cortex 10+0+0+2 = 12.

### Data contracts and algorithm

Query stores provider, workspace, scope version, API version, employer IDs, UTC interval, selected fields, non-date filter fingerprint and freshness requirement. Coverage adds employer, fetched time, expiry, generation, row references and a completion flag. Use a five-minute fixture lifetime only.

For each employer, accept only authorized, unexpired, complete coverage with identical semantics, enough fields and a containing interval. Otherwise request that employer for the full interval. Combine uncovered employers in one request. Never stitch incomplete fragments. Store an empty result only after proving completeness.

Dedupe by provider, company ID and job ID. Reject conflicting duplicates. Compare all requested fields in stable ID order using canonical JSON and SHA-256. Before publication recheck permissions and generation. A changed generation discards the in-flight response.

> At a modelled 0.03 credits per row, totals are 0.63, 0.54, 0.45 and 0.36. Incremental reduction is (0.45 − 0.36) / 0.45 = 20%. If the baseline costs zero, show “not applicable”.

## 4. Local contracts and Crustdata

Use local Python functions with typed results. Disable live reuse until explicitly configured. Prefer the repeatable fixture for the stage benchmark.

- **plan(query, store, now)** — Return each employer, hit or miss, reason, matching coverage ID and missing set. No network calls or writes.

- **execute(plan, provider)** — Read all job pages for misses. Produce rows, credit observations and coverage updates. Commit only completed segments.

- **compare(run, reference)** — Report missing, extra, duplicate and changed records. Return equal, different or inconclusive, plus clock and cost metadata.

- **invalidate(employer)** — Increment generation. Clear affected entries for all strategies in scope. Keep the main four-query benchmark separate.

### Server-side request sequence

Use https://api.crustdata.com with Authorization: Bearer <token>, x-api-version: 2025-11-01 and Content-Type: application/json. Read CRUSTDATA_API_KEY from the server environment. Check GET /account/endpoints for account rates and enabled fields.

POST /company/identify with {"domains":["stripe.com"]}. Confirm the selected company_data.crustdata_company_id inside matches. POST /job/search using filters.op “and” with a conditions array. Each condition has field, type and value. Use company.basic_info.company_id with “in” and numeric IDs. Use metadata.date_added twice with “=>” for the start and “<” for the end.

Request job_details.title, job_details.url and metadata.date_added. Require crustdata_job_id and company.basic_info.crustdata_company_id in output. Use limit 100. Read job_listings and pass next_cursor as cursor until exhausted. Abort repeated tokens. Record x-credits-used where supplied. Unknown cost stays unknown.

> No key means offline mode. Set a five-second timeout. Surface 401/403, 429 and malformed responses separately. Respect Retry-After. Never silently replace failed live results with sample rows. Treat external text as data only.

[Account pricing and access](https://docs.crustdata.com/general/pricing)

[Company Identify • request and match structure](https://docs.crustdata.com/company-docs/identify/introduction)

[Jobs Search • request and response](https://docs.crustdata.com/job-docs/search/introduction)

[Jobs Search • operator spelling and date filters](https://docs.crustdata.com/job-docs/search/reference)

## 5. Compose the search and see the plan

Keep the active data source, workspace and time window above the fold. Planning is free of network side effects. The operator must press Execute for each paid operation.

### Screen 1 — Query builder / FIXTURE   /   W1

Companies = A + B • Lookback = 30 days • Exclusive end = 19 Dec 2026

Control | Value | Effect
--- | --- | ---
Fields | Title, URL, posted | Compare all
Start | 19 Nov 2026 | Inclusive
Freshness | Fixture clock | Cold start

**Primary action — Preview query plan**

Provide employer checkboxes, date presets, fresh-only mode and a source selector. Disable Preview on an empty employer set or invalid range. In live mode show the key status and a row ceiling. Never show the secret.

### Screen 2 — Coverage plan / FIXTURE   /   Q4

Reused = 2 employers • Fetch = C only • Output window = 7 days

Company | Coverage | Reason
--- | --- | ---
A | Nov 19 – Dec 19 | Contains request
B | Nov 19 – Dec 19 | Contains request
C | None | New employer

**Primary action — Execute missing lookup and verify**

Provide expandable details on scope, fields, generation, completion and expiry. Never display a guaranteed row-based price before seeing the response. Disable stale plans after edits. On partial failure offer a fresh plan.

> Live guard   •   Set a conservative session ceiling. Recheck remaining allowance before every page using account rates. A stop before the final page means incomplete coverage.

## 6. Prove equivalence before savings

The following numbers are examples computed from the fixture. Render the values from actual run objects. For live runs keep observed credits separate from estimates and identify changing data.

### Screen 3 — Four-strategy comparison / MODELLED   /   Q1–Q4

Direct = 21 rows • Best baseline = 15 rows • Cortex = 12 rows

Strategy | Rows purchased | Modelled credits
--- | --- | ---
Whole exact | 18 | 0.54
Per-company exact | 15 | 0.45
Cortex | 12 | 0.36

**Primary action — Inspect Q4 evidence and compare fields**

Display all four totals, cost and elapsed time. Include the cold start. Show 20% only for a successful full fixture run. Count validation calls separately. On any unexplained mismatch hide the savings claim and open the diff.

### Screen 4 — Answer inspector / FIXTURE   /   Q4

Result IDs = 5 • Differences = 0 • Status = Equal

Employer | Returned IDs | Source
--- | --- | ---
A | A5, A6 | Prior coverage
B | B4 | Prior coverage
C | C1, C2 | New lookup

**Primary action — Invalidate B and replan**

Show the sorted comparison fields and digest. Invalidate B outside the benchmark, then rerun to see only B fetched. Changing workspace should force a cold plan. If the provider changed between comparisons use Inconclusive and show the timestamps.

> Export   •   Include strategy, counts, completion, age, duration, cost source, reasons and digest. Exclude secret headers, raw jobs, account names and credential fingerprints.

## 7. Six-hour build and acceptance tests

Use these as release gates. All times are IST. The schedule assumes two builders working in separate files with a shared interface contract.

- **11:00–11:30** — A freezes typed contracts and keys. B enters the 12 fictional rows.

- **11:30–12:30** — A builds the planner. B builds direct reference and fixture screens.

- **12:30–1:30** — A adds both exact caches. B wires the four-query comparison.

- **1:30–2:00** — Both • lunch and interruption buffer.

- **2:00–3:15** — A integrates paginated search. B adds evidence and cost labels.

- **3:15–4:10** — A tests invalidation. B tests failure UI, reset and sanitized export.

- **4:10–5:00** — Both run cold and no-overlap cases, then rehearse.

### Checks to run before code freeze

- **Exact replay** — Assert 21, 18, 15 and 12 fetched rows. Q4 IDs are A5, A6, B4, C1 and C2. Change one title and require a mismatch.

- **Invalidation** — Expiry, new fields, different workspace, live-only and generation change must prevent unsafe reuse. A zero-row result needs a complete read.

- **Failure states** — Reject repeated cursor, incomplete page, missing time, conflicting duplicate and a query outside the stored interval. Disjoint queries save zero.

### Local launch and fallback

On macOS or Linux, run python3 -m venv .venv once. Run source .venv/bin/activate in each terminal, then python -m pip install -r requirements.txt after phase 1.

Run python -m pytest -q followed by python -m streamlit run app.py --server.address 127.0.0.1. Open the printed URL. Reset must clear all four stores, trial histories and the fixture clock without touching other sessions.

> Cut charts and the live benchmark first. Preserve four strategies, a changed query, equality proof and forced miss. A fixture is not evidence of production savings.

## 8. Start a clean implementation

On the day, put Cortex-Build-Guide.md in the project root. Start Claude Code there. Paste each numbered prompt separately in sequence. The Markdown copy contains this full specification. Keep the same session or reference the file again after a restart.

> For two builders, establish the shared contracts in prompt 1 first. Builder A owns 2 and 4. Builder B owns 3 using fake responses. Integrate before 5. One person handles final acceptance with 6.

### 1   /   Scaffold and freeze contracts

~~~text
Read @Cortex-Build-Guide.md fully. Inspect the repository and protect existing changes. Implement phase 1 only. Create typed models in types_core.py, a session store interface and a Streamlit shell. Define plan, execute, compare and invalidate signatures. Build fixture.py with the 12 rows from section 3 with a frozen clock, deterministic titles and URLs, then smoke-test the direct result IDs. Use .venv and create requirements.txt with tested versions. Add a concise CLAUDE.md with commands, file ownership and invariants. Ignore .env, local data and credentials. Do not read secrets or call external services. Run the smoke test and report changed paths, commands, results and the exact interface the other builder should consume.
~~~

### 2   /   Implement the decision engine

~~~text
Implement the pure planner and four independent strategy stores. Canonicalize filters and time bounds. Check workspace, scope, selected fields, expiry, complete coverage and generation. Batch missing employers and only filter locally for a contained interval. Never merge partial pages. Use the fixture provider to test all four sequences plus complete empty coverage, disjoint intervals, exact boundaries and conflicts. Add automated tests before changing the implementation. Run them, explain any failure and fix it. Leave UI and network files untouched. Report proof against the examples in section 3.
~~~

### 3   /   Build the operator screens

~~~text
Build the four Streamlit screens and benchmark controller using the phase 1 fixture. Keep independent strategy state and a fixed clock in session state. Prevent reruns from purchasing data. Show the missing employer set before execution. Derive cost percentages and proof status solely from receipts. Keep the invalidation sandbox separate from benchmark totals. Use injected planner results until the engine lands. Use sections 5 and 6 for exact labels and transitions. Keep fixture and live states visibly distinct. Use keyboard-friendly controls, textual statuses, empty and error states. Do not duplicate business logic in UI code. Check the full click path and report what was actually verified.
~~~

## 9. Integrate, break and rehearse

Continue with the same project specification. These prompts are implementation instructions for the event. No live provider calls or tests have been executed in preparing this guide.

### 4   /   Connect the provider safely

~~~text
Implement provider.py with Identify, indexed Job Search and cursor handling. Use the exact filter alias, returned ID path and operator spelling. Require stable IDs and valid dates. Bound page count and estimated usage before each request. Capture credits without exposing headers. Never mark partial reads as complete. Separate namespaces and leave live reuse disabled unless permitted. Mock cursor loops and invalidation during a fetch. Follow section 4. Mock HTTP in tests. Keep the key server-side and redact logs. Never print secrets. Add a user-triggered live probe with a clear cost label. Test missing key, malformed payload, timeout, denied access and rate limiting. Leave live mode off by default.
~~~

### 5   /   Integrate and test failure paths

~~~text
Connect engine, UI and provider. Independently compute the reference from fixture rows. Assert Q1–Q4 answers, fetched totals 21/18/15/12, and 20% modelled improvement over the per-company cache. Mutate a field, force scope changes, expire coverage and inject partial pages. Suppress savings on mismatches. Separate validation, setup and strategy costs. Export metrics only. Run the entire offline suite and a clean local startup. Report test counts and unresolved defects. If browser automation is unavailable, give a manual click checklist and mark browser behavior unverified. Do not change expected results to make tests pass.
~~~

### 6   /   Prepare the demo build

~~~text
Add reset, a one-click deterministic replay and a separate explicit live probe. Rehearse changed dates, adding C and invalidating B. Confirm rerenders cannot spend credits. Include no-overlap and unknown-cost displays. Never describe modelled savings as measured. Write README.md and DEMO.md with exact setup, launch, reset and failure recovery commands, dependencies and open-source credits. Verify no secrets, private records or generated databases are tracked. Re-run the tests and give me a release verdict with evidence. Do not deploy, push, submit or send anything.
~~~

### If a phase fails

Paste this recovery prompt with the redacted error.

Read the project guide and reproduce the failing case locally. Identify the first incorrect state transition, add one regression test, make the smallest fix and rerun the suite. Preserve working features. Report anything that still needs manual verification.

[Claude Code • working practices](https://code.claude.com/docs/en/best-practices)

[Claude Code • project instructions](https://code.claude.com/docs/en/memory)
