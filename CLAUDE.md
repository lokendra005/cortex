# Cortex — project instructions

Spec: `Cortex-Build-Guide.md` (source of truth). Fixture is the default; live is opt-in.

## Commands
- Setup: `python3 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements.txt`
- Tests: `python -m pytest -q`
- App: `python -m streamlit run app.py --server.address 127.0.0.1`
- Benchmark CLI: `python benchmark.py` / `python benchmark.py --json`

## File ownership
- A: `types_core.py` (contracts), `planner.py` (plan/execute/compare/invalidate), `provider.py` (fixture + Crustdata), `fixture.py`
- B: `app.py`, `views/`, `session.py` (UI controller), `benchmark.py`, `live/index.html` (hosted web replay)

## Invariants (never break)
- Expected fixture results: rows 21/18/15/12; Q4 IDs A5,A6,B4,C1,C2; 20% vs per-company exact. Never edit expectations to pass.
- `plan()` makes no network calls and no writes.
- Only complete reads become coverage; never stitch partial pages; empty coverage only after a complete read.
- Reuse requires: same workspace/provider/scope/API version, same filter fingerprint, complete, same generation, unexpired, enough fields, containing interval. Fresh-only bypasses reuse.
- A generation change during a fetch discards the response. Stale plans are refused.
- Each strategy has its own store; benchmark uses its own `StoreBank`; invalidation sandbox never touches it.
- A pending plan is consumed before executing: reruns never purchase.
- Savings claims only when every answer is `equal` and complete. Modelled ≠ measured.
- `CRUSTDATA_API_KEY` is read server-side only; never printed, logged or exported. Live reuse off unless `CORTEX_ALLOW_LIVE_REUSE=1`.
- Exports contain metrics only: no raw postings, headers, account names or credential fingerprints.
