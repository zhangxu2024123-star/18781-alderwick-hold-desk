# HANDOFF — 18781 Alderwick Hold Desk (FastAPI + React, expert)

## TL;DR

- **Deliverable is complete**: initial buggy workspace, reference solution + patch, one
  different correct alternative, 4 negative variants, independent 34-test API + 6-check
  real-Chromium verifier, real reports/logs/9 PNG screenshots, docs, hashes, zip.
- **Reference PASS 40/40 (API 34/34, UI 6/6); alternative PASS 40/40; initial FAIL 4/40.**
  Initial keeps its own legacy smoke green (4/4). Exact negative numbers are in
  `reports/SUMMARY.md`.
- **Only scope touched:** `b2_20261228_pm/18781/` (this folder). No ClawHunt/GitHub/Feishu
  calls, no tokens read, no other order/memory modified, no platform submission.

## Read in this order

1. `README.md` — what is in the package, evidence map, quick commands, limits.
2. `TASK.md` — full solver-facing contract (English).
3. `PROBLEM.md` — Chinese overview: scenario, real initial defects, acceptance, results.
4. `ENVIRONMENT.md` — exact versions, install, host quirks.
5. `verifier/REPORT.md` — how the gate works and the per-test matrix.
6. `reports/SUMMARY.md` — machine totals + where raw logs are.
7. `CHANGES.md` — what changed during authoring and known limitations.
8. `RIGHTS.md` / `THIRD_PARTY_NOTICES.md` — originality and licenses.

## Key paths

| path | what |
|---|---|
| `initial/workspace/` | buggy starting project (FastAPI+SQLite backend, React `web/src`, built `web/dist`, legacy smoke) |
| `solution/workspace/` | fixed project; diff is source-only in `solution/reference.patch` (apply then `npm run build` for dist) |
| `variants/alternative/workspace/` | different correct implementation — PASS 40/40 |
| `variants/{backend-only,frontend-only,idempotency-blind,capacity-blind}/workspace/` | real negative variants, each FAIL for the intended reasons |
| `verifier/run_verifier.py` | single entry: 34 pytest HTTP tests + 6 Chromium UI checks; writes report JSON/log |
| `verifier/tests/test_api.py` | 34 independent HTTP tests (A/B/C/D/E groups), fresh uvicorn+DB per test |
| `verifier/ui/run_ui.mjs` | playwright-core real Chromium; fresh candidate per check; 9 screenshots for reference |
| `reports/*.report.json` + `reports/logs/*.log` | raw runs for initial, reference, alternative, 4 negatives |
| `evidence/screenshots/reference/*.png` | 9 real 1480×1080 Chromium PNGs from reference (`ui-evidence.json` summary) |
| `tools/quick_check.py` | tiny dev smoke (starts a candidate, prints core responses) |
| `SHA256SUMS.txt` | checksums of every file in the package root |
| `../18781_alderwick_hold_desk_v1.zip` | final archive (root folder `18781/`), hash in `../18781_alderwick_hold_desk_v1.zip.sha256.txt` |

## One-command verification (from `18781/`)

```powershell
.venv\Scripts\python.exe -m pip install -r verifier\requirements.txt      # only if .venv is absent
cd verifier; npm ci --no-audit --no-fund; cd ..
.venv\Scripts\python.exe verifier\run_verifier.py --workspace solution\workspace --label reference `
    --json reports\reference.report.json --log reports\logs\reference.log --legacy
# expect: [PASS] reference: 40/40 passed (API 34/34, UI 6/6)
```

First check `.venv` exists (excluded from zip). If Chromium is not at
`%LOCALAPPDATA%\ms-playwright\chromium-1234\...`, set `$env:ALDER_CHROMIUM` to your exe.
The runner cleans its own runtime temp dirs; a full run is 70–110 s.

## What was actually verified (and what was not)

Verified by real runs on Windows:
- Python HTTP acceptance: real uvicorn processes, fresh SQLite DB per test, real sockets,
  real concurrent clients for D06/D07/E11/E12.
- UI: real headless Chromium 151 loading the candidate's served React bundle and clicking it
  against its real backend. Only UI05 drops one response after server commit (documented).
- Reference + independent alternative both 40/40; 4 negatives fail; initial 4/40; legacy 4/4
  on initial and reference.
- Screenshots are from the reference run (9 PNGs, ~260KB largest).

Not verified / not claimed:
- No Docker/Linux run, no external-model playtest, no platform submission.
- Variants were not run with `--legacy` (their reports' `legacy` is `null`; not part of gate).
- No live third-party API/integration: the target API is the original local FastAPI app.
- UI screenshots are Chromium headless at 1480×1080; no mobile/responsive screenshot set.

## If you have 5 minutes

1. Open `evidence/screenshots/reference/02-catalogue.png` and `.../06-conflict-rollback.png`.
2. Skim `reports/SUMMARY.md` → confirm reference 40/40, initial 4/40, negative fails.
3. Skim `verifier/tests/test_api.py` test names (A/B/C/D/E) — each maps to a real defect.
4. Re-run the one-command verification above.
