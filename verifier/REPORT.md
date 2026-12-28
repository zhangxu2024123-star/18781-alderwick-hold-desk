# verifier/REPORT — independent acceptance design and measured results

## Files

| file | role |
|---|---|
| `run_verifier.py` | single entry point; runs API pytest, then Chromium UI, parses both, combines verdict, writes JSON/log; `--legacy` optionally runs candidate tests |
| `tests/conftest.py` | per-test fixture `live`: fresh temp SQLite, fresh candidate uvicorn on a free loopback port, health poll; server output to a file (never an unread pipe) |
| `tests/alder_support.py` | auth tokens, HTTP helpers, fresh idempotency keys, `parallel_posts` (threading.Barrier + separate httpx clients per thread), tools/holds fetchers |
| `tests/test_api.py` | 34 independent acceptance tests (A/B/C/D/E) |
| `ui/run_ui.mjs` | 6 real-browser checks in headless Chromium through playwright-core; boots candidate server itself per check; screenshots optional |
| `requirements.txt` | pytest==8.3.5, httpx==0.28.1 |
| `package.json` / `package-lock.json` | playwright-core 1.66.1 (not vendored in zip: run `npm ci`) |

The verifier **never imports candidate code**. It does not read or trust candidate test files
(the optional `--legacy` run only records them, not part of the gate). Candidate workspace is
passed by `CANDIDATE_WORKSPACE`; HTTP base urls are ephemeral `http://127.0.0.1:<port>`.

## PASS definition

- API: child exit 0, exactly 34 tests, passed 34, failed 0, errors 0, skipped 0.
- UI: child exit 0, `evaluated == 6`, `failed == 0`, `allOk == true`.
- Combined verdict PASS iff both hold. Report exit 0 iff PASS. Full run currently 70–105 s.

## API test matrix (34)

Group A — auth & envelopes (4)

| id | what it proves |
|---|---|
| A01 | health 200; no/garbage/wrong-scheme bearer → 401 `UNAUTHENTICATED`; valid staff/member identities |
| A02 | 422 envelope `VALIDATION_ERROR` + field loc for `page=0`, `page_size=51`, non-int page, bad `sort`/`order`/`category`, bad `state`; JSON field names preserved |
| A03 | unknown route → 404 safe envelope `NOT_FOUND` |
| A04 | `/api/members` staff-only (403 member), returns exactly 3 members {id,name}; no auth 401 |

Group B — catalogue (7)

| id | what it proves |
|---|---|
| B01 | 3-page traversal page_size 5: total 14, total_pages 3, has_* flags, exact stable name order incl. ties, no duplicate/missing ids |
| B02 | `available=true` filters before pagination (13 total, page 3 has 3), `available=false` → TL-009 only; retired TL-010 still has `available` by its copies (filter does not imply active) |
| B03 | `status=retired` (1), Home sorted by `total desc` with id tiebreak ([TL-005,TL-006,TL-009]), combined category+status+available |
| B04 | `sort=available desc` exact id sequence with id-asc tiebreak; `copies_available` formula checked for all 14 |
| B05 | search "dr" 2 names, case-insens, trims whitespace; blank search = all |
| B06 | `%`, `_`, `dr_ll`, `%drill%`, `\` are literal (0 results); "drill" still 1 |
| B07 | page 99 → 200, empty items, truthful page/total/total_pages/has_prev=true |

Group C — holds reads (4)

| id | what it proves |
|---|---|
| C01 | each member sees only own seeded ids (4/3/3 holds), other member's `member_id` → 403 FORBIDDEN; own explicit id allowed |
| C02 | staff filter by state/tool/member; approved order; hold shape fields incl. names, version 2, note, returned_condition=null |
| C03 | `sort=updated asc`, `sort=tool asc` (lower name, id tie), `sort=created desc` exact id sequences |
| C04 | holds page_size 4 across 3 pages: total 10, union exact, no repeats; has_prev/next |

Group D — create + idempotency (7)

| id | what it proves |
|---|---|
| D01 | member creating for someone else 403; staff without member_id 422 field `member_id`; unknown tool 404; qty>copies_total 422 field `quantity`; retired 409 `TOOL_RETIRED`; unknown member 404; rejected attempts create nothing |
| D02 | note outer whitespace trimmed (inner preserved); 141 chars → 422 field `note`, no hold created |
| D03 | active uniqueness 409 `ALREADY_ACTIVE` + `details.hold_id=H-1005`; cancel requested frees; same key that got 409 works after cancel (only success consumes); replay same id |
| D04 | create 201, same key/body → 201 + `Idempotent-Replayed: true` + identical body; changed note or quantity → 409 `IDEMPOTENCY_MISMATCH`; only one extra hold exists |
| D05 | missing key → 400 `IDEMPOTENCY_KEY_REQUIRED`; 4 malformed keys (short, space, punctuation, >80) → 400 `INVALID_IDEMPOTENCY_KEY`; valid 8-char key 201; missing key on issue → 400 and H-1007 still approved |
| D06 | 2 simultaneous same-key creates (Barrier) → both 201, same hold id, identical body, exactly one response has replay header, exactly one hold in DB |
| D07 | 2 simultaneous different-key creates for same member/tool → one 201 + one 409 `ALREADY_ACTIVE`, total one |

Group E — commands, permissions, versions, capacity, concurrency (12)

| id | what it proves |
|---|---|
| E01 | member approve/issue/return all 403 FORBIDDEN; H-1003 stays requested v1, H-1002 issued v3 |
| E02 | Jonas cannot cancel Petra's H-1005 (403); Petra cancels requested v1→v2 cancelled, no counter change; cancelling issued H-1002 → 409 INVALID_TRANSITION; Idris cancels approved H-1009 releases reservation (TL-005 reserved 0, available 2) |
| E03 | approve stale v2 → 409 VERSION_CONFLICT details current 1/requested; approve v1 → 200 v2, reserved 1, available 1; replay v1 → VERSION_CONFLICT current 2/approved; matching v2 repeat → 409 INVALID_TRANSITION |
| E04 | issue/return requested, approve/cancel issued all 409 INVALID_TRANSITION with action/from; counters and versions untouched |
| E05 | missing/0/extra-field bodies and invalid condition → 422 envelope; qty 4 create → 422 field quantity |
| E06 | Petra cannot approve TL-001 qty 3: available 2 (4−loan1−reserve1), details 2/3; no reservation change; hold stays requested v1 |
| E07 | TL-003 (2 copies, 1 reserved) first approval leaves 0 free; second is 409 INSUFFICIENT_COPIES details 0/1 |
| E08 | full lifecycle on TL-012: versions 1→2→3→4, timestamps/actors, counts reserved 1→0, on_loan 1→0, available 1→2 |
| E09 | qty 2 TL-013 issue then damaged return: returned_condition `damaged`, on_loan 0, in_repair 2, reserved 0, available 0 |
| E10 | issue key: first 200 no replay header; same key+body → 200 replay identical body; same key different version → 409 `IDEMPOTENCY_MISMATCH`; counters moved once (on_loan 1) |
| E11 | 2 simultaneous issues (different keys, same expected version) → exactly one 200 and one 409 VERSION_CONFLICT current version+1; final issued, on_loan 1 |
| E12 | 2 simultaneous approvals of different holds for the single-copy TL-008 → [200, 409 INSUFFICIENT_COPIES details 0/1]; exactly one approved, one requested; reserved 1, available 0 |

Every test uses a fresh server/DB so order never matters. No test asserts private code
structure, only public JSON/status/headers/counters. Concurrency tests use separate HTTP
clients and a shared `threading.Barrier` so the requests actually race at the server.

## UI test matrix (6, real Chromium 151 headless, viewport 1480×1080)

| id | what it proves (reference passes) | initial failure |
|---|---|---|
| UI01 | staff login, 8 cards page 1 first TL-012, Next → 6 cards first TL-008, Prev, search "drill" → 1 "Cordless drill kit", holds table has 10 seeded rows | initial Next is disabled because `total_pages` from page-local total is 1 |
| UI02 | Petra requests TL-007 note "balcony herbs" → form closes, new H-1011 appears in the open queue (`requested`, note shown) **without reload/refresh** | initial never refetches holds after create |
| UI03 | staff cancels approved H-1001 (TL-001 free 2) → row becomes cancelled and `tool-available-TL-001` becomes 3 without reload | initial ignores the response `tool` and does not refetch |
| UI04 | two staff contexts: A cancels H-1005; stale B clicks Approve → optimistic approved, server 409 → B shows `conflict-banner`, row reconciles to `cancelled` v2; server v2 cancelled | initial keeps optimistic `approved`, no banner |
| UI05 | Petra creates TL-007 "lost response retry"; route.fetch commits then route.abort drops response; form shows `hold-retry`; API proves exactly 1 committed hold; retry reuses the same Idempotency-Key → H-1011 visible, API still exactly 1 hold | initial has no stable retry; fresh key attempt fails/duplicates |
| UI06 | type "la" (debounced request starts, route delays it 1300 ms), then "w"; final cards stay exactly ["Lawn aerator"] after the stale response would arrive; old "la" results ["Laser distance meter","Lawn aerator"] must not overwrite | initial final cards are both tools |

Evidence: `evidence/screenshots/reference/` 9 PNGs + `ui-evidence.json`. UI05 is the only
network manipulation: response body is fetched from the real candidate (asserting upstream
201) then aborted; the form payload/key is genuine. UI06 uses `page.route` only to delay the
older `/api/tools?search=la` response. No other route interception. Every check bootstraps a
new candidate uvicorn with a new temp DB. Unexpected page errors fail a check; UI05's one
expected network console line is noted but the run showed 0 console errors overall.

## Results (final, 2026-12-28)

| candidate | verdict | passed/evaluated | API | UI | failed ids |
|---|---|---:|---:|---:|---|
| initial | FAIL | 4/40 | 4/34 | 0/6 | see SUMMARY |
| reference | **PASS** | **40/40** | 34/34 | 6/6 | — |
| alternative | **PASS** | **40/40** | 34/34 | 6/6 | — |
| backend-only | FAIL | 35/40 | 34/34 | 1/6 | UI02–UI06 |
| frontend-only | FAIL | 7/40 | 4/34 | 3/6 | 30 API + UI01 UI04 UI05 |
| idempotency-blind | FAIL | 35/40 | 30/34 | 5/6 | D03 D04 D06 E10 UI05 |
| capacity-blind | FAIL | 37/40 | 31/34 | 6/6 | E06 E07 E12 |

Exact JSON/log evidence: `../reports/<label>.report.json`, `../reports/logs/<label>.log`,
machine totals in `../reports/SUMMARY.md`. Legacy smoke: initial & reference & alternative
4/4 pass (exit 0).

## Why alternative is a different correct implementation

- `alternative/workspace/backend/domain.py` serializes writes with a process-wide
  `threading.RLock` and plain SQLite `BEGIN` (not `BEGIN IMMEDIATE` per command); the catalog
  and hold listing do their search/validation/filter/sort/pagination **in Python** rather than
  SQL (`LIKE ... ESCAPE`, `ORDER BY expr`), and paginate slices. Same public behavior, entirely
  different mechanics.
- `alternative/workspace/web/src/App.jsx` relies on a request-sequence guard (no
  AbortController), uses `crypto.getRandomValues` hex keys, and refreshes authoritative
  catalogue/holds after successful actions instead of patching the tool object from the
  response. It still passes all 6 UI checks and 34 API tests.

## Honest limits

- Only this Windows host / versions were exercised; no Docker or Linux repeat.
- `--legacy` was not run for the four negative variants (reports have `legacy: null`); the
  gate does not use legacy at all.
- UI05's response-drop uses Playwright routing; it does not prove behavior under a real
  flaky network beyond the one simulated lost ack (the API tests cover retry semantics
  separately).
- Tests do not check OpenAPI generation, accessibility automation, mobile layouts, or
  performance. Manual quality rubric is in `../PLAYTEST_RUBRIC.md`.
