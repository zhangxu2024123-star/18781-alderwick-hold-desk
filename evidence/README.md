# evidence — real Chromium screenshots for the reference solution

All PNGs here were captured by `verifier/ui/run_ui.mjs` driving the **reference**
`solution/workspace` through headless **Chromium 151.0.7922.34** (playwright-core 1.66.1),
viewport **1480×1080**, deviceScaleFactor 1, on 2026-12-28. They are real page screenshots
(`page.screenshot({ fullPage: false })`), not renderings or mock-ups.

`reference/ui-evidence.json` is the matching UI report: `allOk: true`, 6/6 checks, 9 captured
screenshots, `pageErrors: []` and `consoleErrors: []` for every check, browser version and
durations. `reports/reference.report.json` is the same run inside the combined 40-check gate
(API 34/34 + UI 6/6); the standalone UI JSON was written by a direct re-run after cleanup
(same candidate, same checks).

| file | when it was taken | what it shows |
|---|---|---|
| `01-login.png` | before sign-in | Hold Desk login card, 4 demo identity buttons, fictional-demo notice |
| `02-catalogue.png` | staff signed in, page 1 | 14 tools, Name asc, 8 cards (first TL-012 Bench grinder), holds queue with 10 seeded rows and action buttons |
| `03-catalogue-search.png` | after typing `drill` | one result "Cordless drill kit"; filtered catalogue state |
| `04-hold-created.png` | Petra requested TL-007 "balcony herbs" | form closed, H-1011 now present in the **open** holds table without reload (UI02) |
| `05-cancel-refreshes-availability.png` | staff cancelled approved H-1001 | H-1001 cancelled; TL-001 card free count changed 2 → 3 without reload (UI03) |
| `06-conflict-rollback.png` | desk B clicked Approve after desk A cancelled H-1005 | conflict banner visible; B's optimistic row rolled back to server state `cancelled` v2 (UI04) |
| `07-lost-response.png` | first create POST response was dropped after server commit | form still open, network message, `Retry request` control, note "lost response retry" (UI05) |
| `08-retry-recovered.png` | after clicking Retry (same Idempotency-Key) | replay succeeded, form closed, exactly one H-1011 visible with the note (UI05) |
| `09-search-latest-wins.png` | after typing `la` then `w` with a 1300 ms delay on the old `la` response | only "Lawn aerator" remains in the catalogue (stale "la" response did not overwrite) (UI06) |

The only network intervention in these runs: UI05 drops the first create *response* after
`route.fetch()` committed on the real server; UI06 delays the older `/api/tools?search=la`
response with `page.route`. Everything else is untouched real HTTP. The standalone UI report's
`checks[].consoleErrors` is `[]` for all checks (the dropped fetch produced no console error
line in Chromium 151 with this setup).

Re-run / regenerate with:

```powershell
cd 18781\verifier
node ui\run_ui.mjs --workspace ..\solution\workspace --python ..\.venv\Scripts\python.exe `
  --json ..\evidence\screenshots\reference\ui-evidence.json `
  --screenshots ..\evidence\screenshots\reference --label reference
```

Screenshots are excluded from the `initial` and negative reports by design (only the
reference run was captured to keep the zip small; UI check JSON/logs exist for all).
