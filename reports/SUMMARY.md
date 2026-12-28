# reports/SUMMARY — final measured runs (2026-12-28, Asia/Shanghai)

Host: Windows 10 19045 x64 · Python 3.12.5 (venv) · Node v22.22.1 · playwright-core 1.66.1 ·
Chromium 151.0.7922.34 (chromium-1234). Every row below was produced by
`verifier/run_verifier.py` against the named workspace — 34 independent HTTP tests (fresh
uvicorn + fresh seeded SQLite each) + 6 real-browser checks (fresh server each). See
`logs/<label>.log` for the raw stdout of that run and `<label>.report.json` for machine data.

| candidate | verdict | passed / evaluated | API | UI | total ms | legacy (optional) | failed ids |
|---|---|---:|---:|---:|---:|---|---|
| `initial/workspace` | **FAIL** | 4 / 40 | 4 / 34 | 0 / 6 | 105317 | exit 0 · `4 passed in 2.04s` | A02 A03 B01–B07 C01 C03 D01–D07 E01–E12 · UI01 UI02 UI03 UI04 UI05 UI06 |
| `solution/workspace` (reference) | **PASS** | **40 / 40** | 34 / 34 | 6 / 6 | 70860 | exit 0 · `4 passed in 2.03s` | — |
| `variants/alternative/workspace` | **PASS** | **40 / 40** | 34 / 34 | 6 / 6 | 70818 | exit 0 · `4 passed in 2.15s` | — |
| `variants/backend-only/workspace` | **FAIL** | 35 / 40 | **34 / 34** | 1 / 6 | 92816 | not run | UI02 UI03 UI04 UI05 UI06 |
| `variants/frontend-only/workspace` | **FAIL** | 7 / 40 | 4 / 34 | 3 / 6 | 83747 | not run | A02 A03 B01–B07 C01 C03 D01–D07 E01–E12 · UI01 UI04 UI05 |
| `variants/idempotency-blind/workspace` | **FAIL** | 35 / 40 | 30 / 34 | 5 / 6 | 75422 | not run | D03 D04 D06 E10 · UI05 |
| `variants/capacity-blind/workspace` | **FAIL** | 37 / 40 | 31 / 34 | 6 / 6 | 66946 | not run | E06 E07 E12 |

Additional numbers: API durations were 54.5s (initial), 52.6s (reference), 53.0s (alternative),
54.5s (backend-only), 52.2s (frontend-only), 52.6s (idempotency-blind), 52.1s (capacity-blind).
UI durations: 47.7s (initial, failing checks wait their timeouts), 15.2s (reference), 14.6s
(alternative), 38.2s (backend-only), 31.5s (frontend-only), 22.8s (idempotency-blind), 14.8s
(capacity-blind). All exit codes: PASS=0, FAIL=1.

## Why each negative fails (intended reason, not noise)

- **backend-only** = reference backend + initial React: API is fully green (34/34), but the
  four frontend defects remain → UI02 (no cache refresh after create), UI03 (counters stale
  after cancel-approved), UI04 (optimistic state not rolled back / no conflict banner), UI05
  (no stable retry / key drift), UI06 (stale search response). UI01 happy path passes.
- **frontend-only** = initial backend + reference React: member/validation/idempotency/
  version/capacity APIs still fail (30 API tests) and the UI cannot paper over the server:
  UI01 fails because initial `total` meta leaves Next disabled; UI04/UI05 fail because the
  initial backend has no version conflict and no idempotency.
- **idempotency-blind** = reference with only `_lookup_idempotent`/`_store_idempotent`
  disabled: D03 (failed key must not be consumed), D04 (replay/mismatch), D06 (concurrent
  same-key), E10 (issue replay) + UI05 (lost-response retry hits ALREADY_ACTIVE instead of
  replay) fail. Everything else (including capacity/UI) remains green.
- **capacity-blind** = reference with the approve check using
  `total − on_loan − in_repair < quantity` (forgets `reserved`): E06, E07, E12 fail; UI still
  6/6 because none of the UI checks approves a hold that would oversubscribe. Shows the API
  gate catches a subtle server-only regression.

## Evidence inventory

- `reports/<label>.report.json` — combined verdict, api/ui objects, failedIds, timings,
  commands, node/python versions; `reports/logs/<label>.log` — raw pytest/node stdout.
- `reports/logs/pip_install.log` — the successful aliyun mirror install log (authoring).
- `reports/SUMMARY.md` — this file.
- `evidence/screenshots/reference/` — 9 PNGs + `ui-evidence.json` (real Chromium, reference;
  6/6 checks, all 6 checks `pageErrors=0`, `consoleErrors=0` in the UI JSON). The 9 files:
  `01-login.png`, `02-catalogue.png`, `03-catalogue-search.png`, `04-hold-created.png`,
  `05-cancel-refreshes-availability.png`, `06-conflict-rollback.png`, `07-lost-response.png`,
  `08-retry-recovered.png`, `09-search-latest-wins.png`.
- `evidence/screenshots/reference/ui-evidence.json` — standalone UI report (browser version,
  per-check durations, errors, screenshot names).

## Reproduce

```powershell
cd 18781
.venv\Scripts\python.exe verifier\run_verifier.py --workspace solution\workspace --label reference `
    --json reports\reference.report.json --log reports\logs\reference.log --legacy `
    --screenshots evidence\screenshots\reference
```

See `ENVIRONMENT.md` for install from the zip (venv/node_modules are excluded). The runner
deletes its own runtime temp dirs; full run took 70–105 s here.
