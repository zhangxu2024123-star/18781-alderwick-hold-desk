# Alderwick Tool Library — Hold Desk

A small, fully fictional community tool-library desk: **FastAPI + SQLite** on the
back end and a **React 18** single-page UI on the front end. Operators approve
requests, issue kits, record returns and cancel holds; members request kits and
follow their own holds.

This is the workspace handed to a solver. The acceptance contract lives in the
task bundle's `TASK.md`; do not treat this README as the full specification.

## Run it locally

```powershell
# from this workspace (Python 3.12)
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000/ and sign in with a demo identity button
```

`ALDER_DB_PATH` selects the SQLite file (default `data/alderwick.sqlite3`). A
fresh path is created and seeded on first start. Demo access tokens are obvious
placeholders, e.g. `alder-demo-staff-mira` and `alder-demo-member-petra`.

The built UI is committed under `web/dist/` so the server runs with no npm
install. After editing `web/src/**`, rebuild the bundle:

```powershell
cd web
npm ci
npm run build        # esbuild -> web/dist/app.js + app.css + index.html
```

## Legacy smoke tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests -q      # 4 happy-path checks; should stay green
```

The independent acceptance suite is outside the workspace (in the bundle's
`verifier/` directory) and is what the grader runs.
