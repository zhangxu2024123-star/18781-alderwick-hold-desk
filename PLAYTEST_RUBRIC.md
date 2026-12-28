# PLAYTEST RUBRIC — manual quality review (above the automatic gate)

The automatic gate (`verifier/run_verifier.py`) is necessary and sufficient for the headline
verdict. This rubric is for a human / agent reviewer who wants to judge *how good* the task is
beyond pass/fail. Total 100 points; ≥80 with no red flag = high quality; 60–79 = usable with
notes; <60 = needs rework. Do not award points for things you did not actually inspect.

## 0. Automatic gate preconditions (hard, no points)

- [ ] `reference` report says **PASS 40/40** (API 34/34, UI 6/6, exit 0, no skips/errors).
- [ ] `initial` report says FAIL; `initial` legacy smoke = 4 passed (run with `--legacy`).
- [ ] `variants/alternative` PASS 40/40; each negative variant FAIL with the intended failing ids.
- [ ] Reports are real JSON with durations/exit codes and logs showing actual pytest/node
      output (not hand-written text). Screenshots are real PNG ≥ 5 (here 9).
- Any failure here ⇒ overall **REJECT**, regardless of prose quality.

## 1. Task & contract clarity — 20 points

- [5] One can explain the product/state machine in <2 minutes from `TASK.md`; three states
  and the cancel/return semantics are unambiguous.
- [5] Public shapes, query params, sort semantics, tie-breaker, page meta, error codes,
  status codes and idempotency semantics are written explicitly; no guessing required.
- [5] The boundary between what is already correct (`api.js`, CSS, seed, legacy smoke) and
  what must be fixed is clear; `expected_version`/`Idempotency-Key` wire details listed.
- [5] Definition of done is executable and matches the runner; commands are copy-pasteable.

## 2. Technical depth & authenticity — 25 points

- [6] Real multi-layer stack: FastAPI + SQLite + React bundle served by the backend, real
  auth tokens/roles, not stubs or single-file mock.
- [6] Defects are diverse and plausible: pagination-after-filter, SQL wildcard/ordering,
  member visibility, role/ownership, optimistic versioning, state machine, transactional
  capacity, idempotency replay/mismatch, damaged-inventory, concurrency.
- [5] Concurrency is tested for real (Barrier + multiple clients), asserting exact allowed
  outcome sets (e.g. `[200,409]` with `INSUFFICIENT_COPIES`/`VERSION_CONFLICT`), not just
  "some request fails".
- [4] Frontend bugs are real behavior (race, optimistic rollback, cache invalidation, key
  reuse), driven by real Chromium; not jsdom unit mocks.
- [4] Seed data is consistent (counts ↔ holds), invariants are enforced at the DB layer too;
  reference fix is focused (4 source files), not a wholesale rewrite.

## 3. Verifier independence & anti-bypass — 20 points

- [5] Verifier never imports candidate code; API tests talk HTTP only; each test starts a
  fresh candidate process with a fresh DB.
- [5] No candidate test files are read for grading; test ids map to independently written
  oracles (exact name lists, id sequences, details payloads).
- [5] Negative variants prove real failure modes: backend-only, frontend-only,
  idempotency-blind, capacity-blind. No negative is accepted.
- [5] Alternative passes, showing the gate is behavioral, not implementation-shaped. No
  seeded-id special-casing in reference; tests use several seeded and freshly created holds.

## 4. Evidence honesty & reproducibility — 15 points

- [5] Real report JSON + raw logs for every candidate; counts reconcile with `SUMMARY.md`.
- [4] Environment lists exact versions/paths/lockfiles, and truthfully names workarounds
  (pip mirror, temp-dir/EPERM handling, PIPE deadlock avoidance); zip excludes `.venv`,
  `node_modules`, caches but includes lockfiles, setup instructions and built `web/dist`.
- [3] Screenshots match the claims (login, catalogue, created hold, availability change,
  conflict rollback, lost-response retry, search race) and are not blank/tiny.
- [3] Limits are disclosed (no Docker, no external playtest, variants' legacy null, etc.);
  no "all verified everywhere" overclaim.

## 5. Documentation & delivery — 10 points

- [4] README/PROBLEM/TASK/ENVIRONMENT/RIGHTS/CHANGES/HANDOFF/verifier REPORT/SUMMARY are
  coherent, use consistent numbers, and point to each other.
- [3] Originality/licensing section is concrete: fictional names/data, placeholder tokens,
  CC0/MIT + third-party notices, no real customer data or unauthorized assets.
- [3] `SHA256SUMS.txt`, zip hash, file layout, naming (`18781_alderwick_hold_desk_v1.zip`
  with top-level `18781/`) are correct; zip is openable and contains no junk.

## 6. Solution & UI quality — 10 points

- [4] Reference code is readable and idiomatic: bounded transactions, conditional updates,
  helper functions, no test-specific hacks, comments explain races.
- [3] UI is coherent beyond test hooks: loading/empty/error states, accessible labels,
  responsive layout, no console/page errors on normal flows; CSP kept strict.
- [3] Frontend solution is not "just refetch everything blindly without feedback": optimistic
  row with explicit rollback and banner, safe retry UX, key reuse explained.

## Red flags (automatic reject or −20 each)

- Test-only special cases (hard-coded fixture ids/notes/headers/ports) in reference.
- Verifier mocks responses/DOM or reads candidate internals; UI claim without a real browser.
- Reports/screenshots fabricated, re-used from another order, or inconsistent with logs.
- Initial passes the gate, or ALL negatives pass, or alternative fails.
- Real credentials/customer data/third-party copyrighted assets in the bundle.
- Modifying another order, reading token files, or submitting to the platform from this task.

## Reviewer quick evidence checks (commands)

```powershell
cd 18781
.venv\Scripts\python.exe verifier\run_verifier.py --workspace solution\workspace --label review --json <tmp>\r.json
.venv\Scripts\python.exe verifier\run_verifier.py --workspace initial\workspace --label review-init --json <tmp>\i.json
# inspect:
#   reports/reference.report.json → verdict PASS, passed 40
#   reports/initial.report.json   → verdict FAIL, passed 4, api.passed 4, ui.passed 0
#   variants/alternative          → reports/alternative.report.json PASS 40
#   evidence/screenshots/reference/*.png (9 files, 1480×1080)
```
