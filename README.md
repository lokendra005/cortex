# Cortex — buy only the missing rows

Safe reuse of paid job-search results for AI research agents. Every request gets a visible plan, a cost receipt and a field-by-field comparison against a fresh answer.

Built for the **ContextCon** hackathon. Python · Streamlit · Pydantic · HTTPX · pytest · 56 offline tests passing.

## Demo

| | |
|---|---|
| 🎬 **Demo video** (~50 s, narrated) | [https://claude.ai/artifact/5ZkwtsahazBV6WayGAqX1b](https://claude.ai/artifact/5ZkwtsahazBV6WayGAqX1b) |
| 🌐 **Interactive web demo** (sample data) | [https://claude.ai/artifact/Na1uqxy3nbP4ZrD6dc9mKn](https://claude.ai/artifact/Na1uqxy3nbP4ZrD6dc9mKn) |

> The demo links are hosted on claude.ai. If one asks you to sign in, the owner hasn't shared it publicly yet.

### Highlights
- Rows purchased over the 4-query fixture: Direct **21** · whole-request cache **18** · per-company cache **15** · **Cortex 12**
- **20%** fewer rows than the best baseline (modelled at 0.03 credits/row — a fixture calculation, not a measured provider saving)
- Every answer is proven equal to a fresh query (canonical JSON + SHA-256); invalidation, expiry, workspace and field changes force a miss

---

An engineer tests whether an AI research agent can reuse previous job-search results safely.
Each request gets a visible plan, a cost receipt and a comparison against a fresh filtered answer.


> On the fixed example Cortex buys **12** rows across four requests; a per-company exact cache buys **15**.
> The **20%** reduction is a fixture calculation, not a measured provider saving.

## Setup (macOS / Linux, Python 3.10+)
```bash
cd cortex
rm -rf .venv                      # the bundled .venv was built on Linux; recreate it on your machine
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Run
```bash
python -m pytest -q                                   # 56 offline tests
python -m streamlit run app.py --server.address 127.0.0.1
python benchmark.py            # or: python benchmark.py --json  (sanitized metrics)
```
Reset: sidebar **Reset session** clears all four stores, history and the fixture clock for this browser session only.
Demo path: see `DEMO.md`.

## Live mode (off by default)
```bash
export CRUSTDATA_API_KEY=...         # server environment only; never shown in the UI or exports
# optional, only if retention/scope permit: export CORTEX_ALLOW_LIVE_REUSE=1
```
Without a key the app is offline. Live calls (Identify, Job Search, account probe) only run on an explicit click,
use a 5 s timeout, a row ceiling, and surface 401/403, 429 (Retry-After), timeouts and malformed payloads separately.
Failed live results are never replaced with sample rows.

## Layout
| File | Role |
| --- | --- |
| `types_core.py` | Query, Job, Coverage, Plan, Receipt, Run, Comparison, errors, provider interface |
| `fixture.py` | 12 fictional rows, Q1–Q4, independent reference, frozen clock |
| `planner.py` | `plan` / `execute` / `compare` / `invalidate`, four independent strategy stores |
| `provider.py` | Fixture pages + Crustdata HTTPX client, shared cursor/page validation |
| `session.py` | Per-session controller (consumes a plan before executing) |
| `app.py`, `views/` | Four Streamlit screens + sidebar |
| `benchmark.py` | Deterministic replay, sanitized export |
| `live/index.html` | Self-contained web replay (same engine in JS; digests match Python) |

## Failure recovery
- Port busy: add `--server.port 8502`.
- Tests fail: `python -m pytest -q -x` and read the first failure; never edit expected values.
- App will not start on stage: open the hosted web replay link above.

## Open-source credits
Streamlit (Apache-2.0), Pydantic (MIT), HTTPX (BSD-3), pytest (MIT), Schibsted Grotesk via Google Fonts (OFL).
No code reused from other projects. Built with Claude.
