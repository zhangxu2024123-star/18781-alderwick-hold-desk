# ENVIRONMENT — exact machine, installs, and reproduction

All results in `reports/` were produced on this machine on **2026-12-28** (Asia/Shanghai).
Everything is loopback-only; no GitHub / ClawHunt / Feishu call was made while building or
running the package.

## Host used

| item | value |
|---|---|
| OS | Microsoft Windows 10 专业版 10.0.19045 (x64) |
| shell | Windows PowerShell 5.1 / `pwsh` |
| Python | 3.12.5 (`C:\Users\ZhangXu\AppData\Local\Programs\Python\Python312\python.exe`) |
| venv | `<18781>\.venv` (Python 3.12.5) — **excluded from the zip** |
| Node | v22.22.1 |
| npm | 10.9.4 (registry `https://registry.npmmirror.com`) |
| browser | Chromium 151.0.7922.34 at `C:\Users\ZhangXu\AppData\Local\ms-playwright\chromium-1234\chrome-win64\chrome.exe` |
| playwright-core | 1.66.1 (in `verifier/node_modules`, excluded from zip; lockfile committed) |

Installed Python packages in `.venv` (from `pip list`):

```
fastapi==0.115.12  uvicorn==0.34.2  starlette==0.46.2  pydantic==2.14.4  pydantic_core==2.50.5
httpx==0.28.1  anyio==4.16.0  h11==0.16.0  pytest==8.3.5  (plus their small transitive deps)
```

Web build packages (in `web/node_modules`, excluded from zip; `web/package-lock.json`
committed): `react@18.3.1`, `react-dom@18.3.1`, `esbuild@0.25.12`.

## Install from the zip (once)

The zip intentionally excludes `.venv`, `node_modules`, caches and generated `data/*.db`.
The UI runtime bundle `web/dist` **is included** in each workspace, so the app runs without any
npm install. To rebuild from source or run the UI verifier:

```powershell
cd 18781

# 1) Python venv + runtime/test deps
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --index-url https://mirrors.aliyun.com/pypi/simple/ `
    -r verifier\requirements.txt
.venv\Scripts\python.exe -m pip install --index-url https://mirrors.aliyun.com/pypi/simple/ `
    -r solution\workspace\requirements.txt
#   (pypi.org timed out from this host during authoring; mirrors.aliyun.com worked. Any PyPI
#    mirror with these pinned wheels is fine.)

# 2) Browser driver for the UI verifier
cd verifier
npm ci --no-audit --no-fund
cd ..

# 3) (optional) rebuild a workspace's UI after editing web/src
cd solution\workspace\web
npm ci --no-audit --no-fund
npm run build
cd ..\..\..
```

Chromium lookup: `verifier/ui/run_ui.mjs` searches `%LOCALAPPDATA%\ms-playwright\chromium-*`
for `chrome-win64/chrome.exe`. If yours lives elsewhere set `$env:ALDER_CHROMIUM = 'C:\...\chrome.exe'`
(also accepted: `node ui/run_ui.mjs --chromium <path>`). With no explicit path,
playwright-core falls back to its own registry.

## Run the app by hand

```powershell
cd solution\workspace
$env:ALDER_DB_PATH = Join-Path $env:TEMP 'alderwick-desk.sqlite3'   # optional; default data\alderwick.sqlite3
..\..\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000/  → click a demo identity (Mira = staff, Petra/Jonas/Idris = member)
```

`ALDER_DB_PATH` may be removed to reset the demo: a fresh path is created and seeded. The seed
tokens are printed in `TASK.md` / `README.md` and visible on the login screen (demo buttons).
Legacy smoke suite:

```powershell
cd solution\workspace
..\..\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt   # if not already present
..\..\.venv\Scripts\python.exe -m pytest tests -q                      # 4 passed
```

## One-command acceptance (the reference numbers in reports/)

```powershell
cd 18781
.venv\Scripts\python.exe verifier\run_verifier.py --workspace solution\workspace --label reference `
    --json reports\reference.report.json --log reports\logs\reference.log --legacy
.venv\Scripts\python.exe verifier\run_verifier.py --workspace initial\workspace --label initial `
    --json reports\initial.report.json --log reports\logs\initial.log --legacy
# optional screenshots for the reference run:
.venv\Scripts\python.exe verifier\run_verifier.py --workspace solution\workspace --label reference `
    --json reports\reference.report.json --log reports\logs\reference.log --legacy `
    --screenshots evidence\screenshots\reference
```

The runner resolves `--json/--log/--screenshots` relative to the **current directory**.
It exits 0 only on PASS. A full run is roughly **70–110 s** (API ~52 s with 34 fresh server
starts, UI ~16 s + overhead). Every candidate gets a fresh SQLite file in a temp directory
per test/check.

### UI-only debug run

```powershell
cd 18781\verifier
node ui\run_ui.mjs --workspace ..\solution\workspace --python ..\.venv\Scripts\python.exe `
     --json ..\reports\_probe_ui.json --screenshots ..\evidence\screenshots\reference --label reference
# optional: --only UI05  (runs only one check; allOk will be false unless all 6 run)
```

## Host quirks we hit and how the package handles them (truthful notes)

1. **`pip` default index timed out** (`pypi.org` connect timeout); installing from
   `https://mirrors.aliyun.com/pypi/simple/` succeeded. First `tuna` attempt also hung on this
   host. Dependency versions are pinned; wheels are not vendored.
2. **Python's `tempfile.gettempdir()` resolves to the workspace root on this host** because
   `%TEMP%` is not writable by these sandboxes. That is why older runs left `alder-verify-*` /
   `alder-legacy-*` dirs. The final runner now creates a `verifier\runtime-<label>-*` dir and
   passes `TMPDIR/TEMP/TMP` to every child (pytest, uvicorn, Node), then removes it. The
   checked-in package has no such leftovers.
3. **Chromium launched from a Python→Node child could not `mkdtemp` in `%TEMP%` (EPERM)**.
   `run_verifier.py` passes `ALDER_RUNTIME_TMP` (a workspace-local dir) which `run_ui.mjs`
   uses for `TEMP/TMP/TMPDIR`. Direct `node ui/run_ui.mjs` works without it on this host.
4. **Unread server stdout pipes can deadlock** on a buggy candidate that prints long 500
   tracebacks. The API fixture redirects server output to a file inside its temp dir, never
   to an unread pipe. The runner captures pytest/node output with `communicate(timeout=...)`.
5. `npm` prints its esbuild summary on stderr; `npm run build` still exits 0. We did not treat
   that as a failure.

## Versions used for evidence

- Node v22.22.1 · npm 10.9.4 · Python 3.12.5 · FastAPI 0.115.12 · Uvicorn 0.34.2 ·
  Starlette 0.46.2 · Pydantic 2.14.4 · httpx 0.28.1 · pytest 8.3.5 · playwright-core 1.66.1 ·
  Chromium 151.0.7922.34 · React 18.3.1 · esbuild 0.25.12.
