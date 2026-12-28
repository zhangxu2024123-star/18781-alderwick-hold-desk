# Alderwick Hold Desk — make the full-stack hold workflow safe

**Task type:** full-stack defect repair · FastAPI + SQLite back end, React 18 front end · expert
**Workspace to fix:** `initial/workspace/` (or any copy of it)
**Reference solution:** `solution/workspace/` (source diff in `solution/reference.patch`)
**Acceptance gate:** `verifier/run_verifier.py` — 34 HTTP tests + 6 real-Chromium UI checks

## The product

**Alderwick Tool Library — Hold Desk** is a small, entirely fictional community tool-lending
console. Members request a tool (`requested`); staff approve it (reserving the copies),
issue it (moving copies from reserved to on loan), and record its return — either `good`
or `damaged` (damaged copies go to `in_repair`). Staff or the owning member can cancel a
hold while it is `requested` or `approved`. A hold may never be cancelled after issue.

The back end is a FastAPI app in `backend/` (SQLite via stdlib `sqlite3`). The single-page
React UI lives in `web/src/` and is pre-built into `web/dist/` (esbuild bundle, committed,
no CDN). The app serves the UI from `/`. Demo identities use obvious placeholder tokens:

| user | role | token |
|---|---|---|
| Mira Solano (`U-STAFF-1`) | staff | `alder-demo-staff-mira` |
| Tomas Wren (`U-STAFF-2`) | staff | `alder-demo-staff-tomas` |
| Jonas Vale (`U-MEM-1`) | member | `alder-demo-member-jonas` |
| Petra Nwosu (`U-MEM-2`) | member | `alder-demo-member-petra` |
| Idris Halloway (`U-MEM-3`) | member | `alder-demo-member-idris` |

## The situation

The first integration draft (what you receive) passes the four legacy happy-path smoke tests
(`tests/test_legacy_smoke.py`) — a single operator can log in, list the catalogue, request a
kit, approve it, issue it and return it with a good condition. The paper-ledger assumptions
behind it do not survive real use:

- catalogue pagination counts only the current page, filters `available` **after** slicing,
  interpolates `sort`/`order` into SQL, does no validation and treats `%`/`_` as wildcards;
- members can read every other member's holds; holds ignore `sort`/`order`;
- hold creation ignores `Idempotency-Key`, active-hold uniqueness, retired tools, stock
  limits, staff member selection and member ownership;
- transitions ignore roles, ownership, `expected_version`, current state and most counters;
- returns forget `damaged → in_repair`, nothing increments `version`, and concurrent
  requests can oversell the last copy or double-issue one hold;
- the React UI lets stale search responses overwrite the newest query, keeps a failed
  optimistic state after `409 VERSION_CONFLICT`, never refreshes the queue/catalogue after
  a successful mutation, and mints a fresh idempotency key on every retry.

Make it correct and keep the legacy behaviour intact. The acceptance tests are the executable
form of the contract below; read `verifier/tests/test_api.py` and `verifier/ui/run_ui.mjs`
when this document leaves a corner ambiguous.

## What you may change

Everything under `initial/workspace/` is yours: `backend/*.py`, `web/src/**`, `web/build.mjs`,
tests, docs. **The reference changes only `backend/{db,domain,main}.py` and
`web/src/App.jsx`** (plus the rebuilt `web/dist/*`). `web/src/api.js`, `web/src/styles.css`,
`web/index.html`, `web/src/main.jsx` and `web/package.json` already express the intended
client and were not touched. You may add helpers and refactor, but keep the public module
surfaces and response shapes. Do not edit or special-case the verifier; your workspace is
replaced with a clean copy for grading.

Rebuild the UI after source changes:

```powershell
cd web
npm ci          # react 18.3.1, react-dom 18.3.1, esbuild 0.25.12 (lockfile committed)
npm run build   # writes web/dist/app.js, app.css, index.html
```

`npm ci` needs a registry (the lockfile is committed); once built, the app needs no network.
Do not introduce a CDN or remote script. Keep the CSP in `web/index.html`.

## Public wire contract

### Auth and errors

Every `/api/*` route except `/api/health` needs `Authorization: Bearer <token>`. Anything
missing, malformed or unknown is `401 UNAUTHENTICATED`. All errors use one envelope:

```json
{"error": {"code": "VALIDATION_ERROR", "message": "safe text",
           "fields": [{"field": "quantity", "message": "..."}],
           "details": {"...": "..."}}}
```

`fields` and `details` are optional. `GET /api/me` returns `{"user": {"id","name","role"}}`.
`GET /api/members` is staff-only and returns `{"items": [{"id","name"}]}` (members).

Known codes: `UNAUTHENTICATED`, `FORBIDDEN`, `VALIDATION_ERROR` (HTTP 422),
`TOOL_NOT_FOUND`, `HOLD_NOT_FOUND`, `MEMBER_NOT_FOUND`, `TOOL_RETIRED`,
`ALREADY_ACTIVE`, `VERSION_CONFLICT`, `INVALID_TRANSITION`, `INSUFFICIENT_COPIES`,
`RESERVATION_BROKEN`, `LOAN_COUNTER_BROKEN`, `IDEMPOTENCY_KEY_REQUIRED`,
`INVALID_IDEMPOTENCY_KEY`, `IDEMPOTENCY_MISMATCH`, `NOT_FOUND`, `INTERNAL_ERROR`.
FastAPI validation failures (bad body, bad query type, `page < 1`, `page_size > 50`, unknown
fields in a command body, missing required fields) must come back as HTTP 422 with the
envelope above (field names such as `page`, `page_size`, `quantity`, `expected_version`,
`note`, `member_id`). Unknown routes are a safe 404 envelope (`NOT_FOUND`). Unexpected
server errors must not leak tracebacks or internals (`INTERNAL_ERROR`).

### Catalogue — `GET /api/tools`

Query parameters (all optional):

| name | values / meaning |
|---|---|
| `search` | trimmed, case-insensitive substring of the tool **name**; max 60 chars after trim; `%`, `_`, `\` are literal characters (no LIKE wildcards). Blank ⇒ no filter. |
| `category` | one of `Power tools`, `Automotive`, `Home`, `Garden`, `Workshop`, `Measuring`; anything else is `422 VALIDATION_ERROR`. |
| `status` | `active` or `retired`; omitted ⇒ both. |
| `available` | boolean (`true`/`false`/`1`/`0`); means `copies_available > 0` / `<= 0`. It does **not** imply `status=active`. |
| `sort` | `name` (default), `category`, `available`, `total`; anything else is 422. `name`/`category` sort case-insensitively; `available` sorts by the computed free count; `total` by `copies_total`. |
| `order` | `asc` (default) or `desc`; anything else is 422. |
| `page` | integer ≥ 1, default 1. |
| `page_size` | integer 1–50, default 8. |

Filters are applied **before** pagination/counting. Sorting always breaks ties by `id`
ascending, irrespective of `order`. Response:

```json
{"items": [{"id","name","category","copies_total","copies_on_loan","copies_in_repair",
            "copies_reserved","copies_available","status"}],
 "page": 1, "page_size": 8, "total": 14, "total_pages": 2, "has_next": true, "has_prev": false}
```

`copies_available = copies_total − copies_on_loan − copies_in_repair − copies_reserved`.
`total_pages = ceil(total / page_size)` (0 when total is 0). `has_next = page < total_pages`,
`has_prev = page > 1`. A page beyond the last returns HTTP 200 with `items: []` and truthful
counts (not 404 and not empty-meta).

### Holds — `GET /api/holds`

Query: `state` (`requested|approved|issued|returned|cancelled`), `tool_id`, `member_id`,
`sort` (`created` default, `updated`, `tool`), `order` (`desc` default, `asc`), `page`
(≥1, default 1), `page_size` (1–50, default 10). Invalid enum/sort/order ⇒ 422.

A **member** always sees only their own holds: `member_id` equal to their own id is accepted;
any other `member_id` is `403 FORBIDDEN`; omitting it shows only their holds. Staff see all
and may filter by any member. `sort=created` / `updated` use the ISO-8601 UTC timestamps;
`sort=tool` uses the lower-cased tool name. Ties always break by `id` ascending. Same
pagination meta as the catalogue.

Hold shape:

```json
{"id":"H-1001","member_id":"U-MEM-1","member_name":"Jonas Vale","tool_id":"TL-001",
 "tool_name":"Cordless drill kit","quantity":1,"state":"approved","note":"…","version":2,
 "created_at":"…Z","updated_at":"…Z","approved_by":"U-STAFF-1","approved_at":"…Z",
 "issued_at":null,"returned_at":null,"returned_condition":null,
 "cancelled_by":null,"cancelled_at":null}
```

The seed has 14 tools and 10 holds (`H-1001`…`H-1010`). Tool counts in the seed are
consistent; every accepted command must keep them so — the database has CHECK constraints
for accidental negatives/oversubscription.

### Commands

All command bodies forbid unknown fields. Body/query schema validation happens before
domain checks. Where several domain errors could apply, the expected precedence is:
role-based `403` for staff-only actions, then target `404`, then ownership `403`
(`cancel` only), then `VERSION_CONFLICT`, then `INVALID_TRANSITION`, then capacity errors.
Every successful command on a hold increments its `version` by one.

**Create — `POST /api/holds`** (any authenticated user; HTTP 201)

- `Idempotency-Key` header is required. It must match
  `^[A-Za-z0-9][A-Za-z0-9._:-]{7,79}$` (8–80 chars). Missing ⇒ `400 IDEMPOTENCY_KEY_REQUIRED`;
  malformed ⇒ `400 INVALID_IDEMPOTENCY_KEY`.
- Body `{tool_id, quantity, note?, member_id?}`: `quantity` integer 1–3; `note` optional string
  trimmed on both ends, at most 140 chars after trim (empty allowed); `tool_id` string.
- Members may only create for themselves (`member_id` absent or their own id; otherwise
  `403 FORBIDDEN`). Staff must supply a real member's `member_id`:
  missing/blank ⇒ `422 VALIDATION_ERROR`; unknown/non-member ⇒ `404 MEMBER_NOT_FOUND`.
- Tool must exist (`404 TOOL_NOT_FOUND`) and be `active` (`409 TOOL_RETIRED`); `quantity`
  must not exceed `copies_total` (422, field `quantity`). A member may have at most **one
  open hold** (`requested|approved|issued`) for a given tool ⇒ otherwise
  `409 ALREADY_ACTIVE` with `details.hold_id`.
- Creating a `requested` hold does **not** reserve stock.
- **Idempotency:** the key is scoped to (actor, endpoint). Same actor + same key + same
  canonical payload ⇒ replay the stored response with the original status and body and
  header `Idempotent-Replayed: true`, creating nothing new. Same key with any different
  payload (tool, quantity, note, member) ⇒ `409 IDEMPOTENCY_MISMATCH`. Only **successful**
  commands consume a key: a request that returned 4xx (e.g. `ALREADY_ACTIVE`) may be retried
  with the same key and payload after the blocker is resolved.
- Return `{"hold": {...}, "tool": {...}}`.

**Approve — `POST /api/holds/{id}/approve`** (staff only) body `{"expected_version": int ≥1}`

`requested → approved`; `version += 1`; records `approved_by`, `approved_at`; reserves
`quantity` copies (`copies_reserved += quantity`) after proving
`copies_available >= quantity` using the current reserved count too. Not enough free copies ⇒
`409 INSUFFICIENT_COPIES` with `details: {available, requested}`. Retired tool ⇒
`409 TOOL_RETIRED`. Tool reservation and hold state change atomically. Returns
`{"hold", "tool"}`.

**Issue — `POST /api/holds/{id}/issue`** (staff only) body `{"expected_version": int ≥1}`;
**requires `Idempotency-Key`** (same grammar). `approved → issued`; `version += 1`; records
`issued_at`; `copies_reserved -= quantity`, `copies_on_loan += quantity`. Returns HTTP 200
`{"hold", "tool"}`. Same key + same actor + same payload+hold replay the stored 200 body
with `Idempotent-Replayed: true`, without moving counters again; a different payload for
that key ⇒ `409 IDEMPOTENCY_MISMATCH`. Missing/invalid key ⇒ 400 codes as for create.

**Return — `POST /api/holds/{id}/return`** (staff only) body
`{"expected_version": int ≥1, "condition": "good"|"damaged"}`. `issued → returned`;
`version += 1`; records `returned_at` and `returned_condition`; `copies_on_loan -= quantity`;
if `damaged` also `copies_in_repair += quantity` (a good return does not). Returns
`{"hold", "tool"}`.

**Cancel — `POST /api/holds/{id}/cancel`** body `{"expected_version": int ≥1}`. Allowed for
staff or the member who owns the hold (`403 FORBIDDEN` for other members). Only
`requested` or `approved` may be cancelled (`issued`/`returned`/`cancelled` ⇒
`409 INVALID_TRANSITION`). `version += 1`; records `cancelled_by`, `cancelled_at`; if the
hold was `approved`, release its reservation (`copies_reserved -= quantity`). Returns
`{"hold", "tool"}`.

### Shared rules

- `expected_version` mismatch ⇒ `409 VERSION_CONFLICT` with
  `details: {"current_version": N, "current_state": "…"}` and no mutation. A correct version
  but wrong state ⇒ `409 INVALID_TRANSITION` with `details: {"from": "<state>", "action": "approve|issue|return|cancel"}`.
- **Atomicity / concurrency:** two simultaneous approvals must never promise the last copy
  twice; two simultaneous issues/cancels/returns of the same versioned hold must produce
  exactly one success (the other gets a 409); two simultaneous creates with the same
  idempotency key must yield one hold and both receive 201 with the same body; two
  simultaneous creates for the same member+tool with different keys must yield one 201 and
  one `409 ALREADY_ACTIVE`; two simultaneous issues with different keys must yield one 200
  and one `409 VERSION_CONFLICT`. No 500s for these races.
- Availability/counters: `copies_available` is always computed from the four stored
  counters; `copies_total ≥ on_loan + in_repair + reserved` always.
- Timestamps are ISO-8601 UTC ending in `Z` (second precision is fine); `updated_at` moves
  on every accepted hold command.

## Required UI behaviour

The React app must keep working end-to-end (it is served by FastAPI at `/`):

1. Login via demo identity buttons, catalogue with search/category/availability/sort and
   paging, seeded holds table, action buttons by role/state.
2. **Create → queue:** after a successful request, the new hold appears in the open holds
   table immediately (no manual refresh, no page reload). `data-testid` hooks used by tests:
   `search-input`, `tools-next`, `tools-prev`, `tool-card` (with `data-tool-id`),
   `tool-available-<toolId>`, `request-<toolId>`, `hold-form`, `hold-note`, `hold-quantity`,
   `hold-member`, `hold-submit`, `hold-cancel`, `hold-row` (with `data-hold-id`),
   `hold-state-<holdId>`, `hold-version-<holdId>`, `approve-<holdId>`, `issue-<holdId>`,
   `cancel-<holdId>`, `return-good-<holdId>`, `return-damaged-<holdId>`,
   `conflict-banner`, `notice`, `form-error`, `hold-retry`, `whoami`, `demo-staff`,
   `demo-petra`, `demo-jonas`, `demo-idris`. Keep these hooks stable.
3. **Authoritative counters:** after an action (e.g. cancelling approved `H-1001`) the tool
   card's free count updates from the server response without a page reload. Applying the
   `tool` object returned by commands, or refetching the catalogue, are both acceptable.
4. **Optimistic rows with rollback:** actions should update the row optimistically, but on a
   `409 VERSION_CONFLICT` the UI must show a visible `conflict-banner` (mentioning another
   desk) **and** reconcile to the server's current state — even if the server state differs
   from the optimistic target (desk A cancels, stale desk B optimistically approves → B must
   end showing `cancelled`).
5. **Lost acknowledgement retry:** if a `POST /api/holds` fails at the network layer after
   possibly reaching the server, the UI keeps the form open with a retry control
   (`hold-retry`). Retrying must send the **same `Idempotency-Key`** and the same payload;
   a success closes the form and the hold is visible only once. Editing fields after a
   failure is a new intent and may mint a new key. Double submission must not create two
   holds.
6. **Search race:** when the user types a new query while an older `/api/tools` request is
   still in flight, the older response must never overwrite the newest query's results
   (debounce + abort, a request sequence guard, or both are fine).
7. Keep the strict CSP (no remote scripts/connections), and escape user text through React
   rendering. Errors shown to operators come from the API envelope; never inject HTML.

`web/dist` is committed so grading does not require a build on the candidate machine, but
**you must rebuild it** after changing `web/src/**`; the browser tests serve the candidate's
`web/dist`. `web/package-lock.json` is the lockfile.

## How you are graded

```powershell
# from the 18781 bundle root with the prepared .venv
.venv\Scripts\python.exe verifier\run_verifier.py --workspace initial\workspace --label initial `
    --json reports\initial.report.json --log reports\logs\initial.log --legacy
.venv\Scripts\python.exe verifier\run_verifier.py --workspace solution\workspace --label reference `
    --json reports\reference.report.json --log reports\logs\reference.log --legacy
```

- **34 API tests** (`verifier/tests/test_api.py`, groups A=4, B=7, C=4, D=7, E=12) each start
  a fresh candidate `uvicorn` on a fresh seeded SQLite file; they speak only HTTP via httpx.
  No candidate code is imported into the test process; candidate tests are not read.
- **6 UI checks** (`verifier/ui/run_ui.mjs`) launch the candidate's real server and open its
  real React bundle in **headless Chromium** (playwright-core). UI05 drops exactly one
  network *response* after the server committed (using `route.fetch()` then abort), to
  simulate a lost acknowledgement — everything else is genuine HTTP. No DOM stubs, no
  mocked API responses, no jsdom.
- **PASS** iff API is 34/34 with exit 0 and UI is 6/6 (`allOk`), no skips/errors. The optional
  `--legacy` flag also runs the candidate's own `tests/` smoke suite and records it
  separately (not part of the gate).
- Reference and an independent alternative both pass **40/40**. The initial workspace scores
  **4/40** (legacy smoke 4/4 remains green). Five negative variants are kept under
  `variants/` and fail for specific reasons — see `reports/SUMMARY.md`.

### Hard rules / anti-bypass

- Implement real protocol and UI behaviour; don't special-case seeded ids, notes, header
  names, test order, client IPs or timings.
- Don't edit the verifier or its tests; don't hard-code expected responses; don't disable
  validation/redaction to look green; don't return canned lists.
- No network access at runtime; no CDN; no new runtime dependencies beyond the provided
  Python/Node packages. No real credentials/data — demo tokens only.
- Keep `tests/test_legacy_smoke.py` passing.

## Definition of done

- [ ] `verifier/run_verifier.py --workspace <your workspace>` → `PASS`, 40/40, no skips.
- [ ] Legacy smoke suite still 4/4.
- [ ] `web/dist` rebuilt from your `web/src` and served by the app.
- [ ] Members cannot read/act on other members' holds; queue and catalogue reflect authoritative state.
- [ ] Retries are safe (same key), stale desks reconcile, and concurrent commands never oversell.
