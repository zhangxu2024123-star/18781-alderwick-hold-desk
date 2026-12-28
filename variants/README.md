# variants — one independent correct implementation and four real negatives

All five `workspace/` directories are complete candidate workspaces (backend + `web/src` +
`web/dist`), copied from `solution/workspace` and then deliberately changed. They contain no
`node_modules` / `.venv`. Run any of them with the same runner:

```powershell
.venv\Scripts\python.exe verifier\run_verifier.py --workspace variants\<name>\workspace --label <name> `
    --json reports\<name>.report.json --log reports\logs\<name>.log
```

| variant | change | expected / measured (40 total) | failed ids |
|---|---|---:|---|
| `alternative` | **correct, different implementation**: process-wide `threading.RLock` + deferred `BEGIN` for all writes; catalogue & holds filter/sort/paginate in Python (no SQL LIKE/ORDER BY); frontend request-sequence guard without AbortController; `crypto.getRandomValues` keys; after successful actions refetches authoritative catalogue/holds instead of applying `tool` from response | **PASS 40/40** (API 34/34, UI 6/6) | — |
| `backend-only` | reference backend + **initial React** (buggy front-end) | FAIL 35/40 (API 34/34, UI 1/6) | UI02 UI03 UI04 UI05 UI06 |
| `frontend-only` | **initial backend** + reference React | FAIL 7/40 (API 4/34, UI 3/6) | A02 A03 B01–B07 C01 C03 D01–D07 E01–E12 · UI01 UI04 UI05 |
| `idempotency-blind` | reference with `_lookup_idempotent` / `_store_idempotent` disabled (key validated, never stored/read) | FAIL 35/40 (API 30/34, UI 5/6) | D03 D04 D06 E10 · UI05 |
| `capacity-blind` | reference with approve capacity check using `total − on_loan − in_repair` (forgets reserved) | FAIL 37/40 (API 31/34, UI 6/6) | E06 E07 E12 |

`alternative` demonstrates the gate is behavioral (it uses entirely different mechanics), not
a fingerprint of the reference. The four negatives demonstrate the gate rejects partial
fixes: only-backend, only-frontend, idempotency removed, capacity rule subtly weakened. None
of these variants special-cases tests; each is a plausible implementation/omission.

Source differences (not stored as patch files; the workspaces are authoritative):

- `alternative/workspace/backend/domain.py` — RLock + Python-side list functions + `_tx` uses `BEGIN`.
- `alternative/workspace/web/src/App.jsx` + rebuilt `dist/app.js` — seq guard, getRandomValues keys, refetch after success.
- `backend-only/workspace/web/src/*` + `web/dist/*` — copied from `initial/workspace/web`.
- `frontend-only/workspace/backend/*.py` — copied from `initial/workspace/backend`.
- `idempotency-blind/workspace/backend/domain.py` — two helpers made no-ops.
- `capacity-blind/workspace/backend/domain.py` — one condition in `approve_hold`.
