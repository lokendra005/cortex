# Cortex — 60-second demo script

Start: `python -m streamlit run app.py --server.address 127.0.0.1` → open the printed URL.
Sidebar → **Reset session** before each run.

1. **Choose data (screen 1).** Expand the 12 fictional rows. Companies A+B, Lookback 30 days → *Preview query plan*.
2. **Buy once (screen 2).** Both A and B: "New employer". *Execute missing lookup and verify* → every strategy buys 10 rows.
3. **Narrow.** Screen 1: 7 days → Preview. Screen 2: A and B "Contains request", Fetch = nothing. Execute → Cortex buys 0; answer A5, A6, B4 is *Equal*. Preview + Execute again unchanged (ordinary caching: whole exact also 0).
4. **Add C.** Tick C → Preview. Screen 2: "Fetch = C only". Execute. Screen 3: Direct 21 · Whole exact 18 · Per-company 15 · Cortex 12.
5. **Evidence (screen 4).** Result IDs 5 · Differences 0 · Status Equal. Open *Field-level equality check* → SHA-256 digests match.
6. **Challenge.** Click *Invalidate B and replan* → screen 2 shows only B fetched → Execute → 1 row. Sidebar workspace → W2 → Preview → both A and B miss (cold). Sidebar *Advance clock +6 min* → Preview → "Expired".
7. **Close (screen 3).** *Run deterministic benchmark Q1–Q4* → 0.63 / 0.54 / 0.45 / 0.36 and the 20% line — labelled modelled, not measured.

Shortcut: sidebar **One-click replay Q1 → Q4** runs steps 2–4 instantly.

## Recovery
- Anything odd → sidebar *Reset session* (this browser session only).
- Port busy → `python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8502`.
- App will not start → `python -m pytest -q` to locate the failure; the hosted web replay (README link) is the offline fallback.
- Live errors (401/403, 429, timeout) are shown verbatim and never replaced with sample rows. Switch the sidebar back to *Fictional replay*.
