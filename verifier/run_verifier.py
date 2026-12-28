#!/usr/bin/env python
"""Alderwick Hold Desk — independent acceptance runner.

Usage (from the 18781 root, using the prepared venv):

    python verifier/run_verifier.py --workspace solution/workspace --label reference \
        --json reports/reference.report.json --log reports/logs/reference.log --legacy

The runner never imports candidate code.  It shells out to:

  * `pytest verifier/tests` — 34 HTTP acceptance tests.  Each test starts the
    candidate's own uvicorn process on a fresh seeded SQLite file and talks only
    HTTP (conftest.py).
  * `node verifier/ui/run_ui.mjs` — 6 real-Chromium checks through playwright-core.

PASS iff the API suite is 34/34 and the UI suite is 6/6, with no skips/errors.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

VERIFIER = Path(__file__).resolve().parent
CASE_ID = re.compile(r"^test_([a-z]\d{2})_")


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def find_node() -> str:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node was not found on PATH (Node 22+ is required for the UI suite)")
    return node


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=20)
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run_process(cmd: list[str], *, cwd: Path, env: dict | None = None, timeout: int = 600) -> dict:
    started = time.time()
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_tree(proc)
        try:
            out, _ = proc.communicate(timeout=20)
        except Exception:
            out = ""
    return {"exit": proc.returncode if proc.returncode is not None else -1, "output": out or "",
            "durationMs": int((time.time() - started) * 1000), "timedOut": timed_out,
            "command": cmd}


def parse_api(xml_path: Path, probe: dict) -> dict:
    result = {"tests": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "exit": probe["exit"],
              "failedIds": [], "failedNames": [], "timedOut": probe["timedOut"], "durationMs": probe["durationMs"]}
    if not xml_path.is_file():
        result["error"] = "pytest produced no junit XML (see log)"
        return result
    try:
        root = ET.parse(xml_path).getroot()
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"could not parse junit XML: {exc}"
        return result
    cases = list(root.iter("testcase"))
    result["tests"] = len(cases)
    for case in cases:
        name = case.get("name", "")
        failed = case.find("failure") is not None
        errored = case.find("error") is not None
        skipped = case.find("skipped") is not None
        if failed:
            result["failed"] += 1
        elif errored:
            result["errors"] += 1
        elif skipped:
            result["skipped"] += 1
        else:
            result["passed"] += 1
        if failed or errored or skipped:
            match = CASE_ID.match(name)
            result["failedIds"].append(match.group(1).upper() if match else name)
            result["failedNames"].append(name)
    return result


def parse_legacy(probe: dict) -> dict:
    summary = ""
    for line in reversed(probe["output"].splitlines()):
        if " passed" in line or " failed" in line or " error" in line:
            summary = line.strip()
            break
    return {"exit": probe["exit"], "summary": summary, "timedOut": probe["timedOut"],
            "durationMs": probe["durationMs"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--label", default=None)
    parser.add_argument("--json", default=None)
    parser.add_argument("--log", default=None)
    parser.add_argument("--legacy", action="store_true", help="also run the candidate's own tests/ smoke suite")
    parser.add_argument("--screenshots", default=None, help="directory for UI evidence screenshots")
    parser.add_argument("--skip-ui", action="store_true", help="debug only: do not run the Chromium suite")
    args = parser.parse_args()

    started = time.time()
    workspace = Path(args.workspace).resolve()
    label = args.label or workspace.parent.name
    json_path = Path(args.json).resolve() if args.json else None
    log_path = Path(args.log).resolve() if args.log else None
    if not (workspace / "backend" / "main.py").is_file():
        raise SystemExit(f"not a candidate workspace (backend/main.py missing): {workspace}")

    node = find_node()
    env = os.environ.copy()
    env["CANDIDATE_WORKSPACE"] = str(workspace)
    env["CANDIDATE_PYTHON"] = sys.executable
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    tmp = Path(tempfile.mkdtemp(prefix="alder-run-", dir=VERIFIER))
    runtime_tmp = Path(tempfile.mkdtemp(prefix=f"runtime-{label}-", dir=VERIFIER))
    env["TMPDIR"] = str(runtime_tmp)
    env["TEMP"] = str(runtime_tmp)
    env["TMP"] = str(runtime_tmp)
    junit = tmp / "api.xml"
    ui_json = tmp / "ui.json"
    logs: list[str] = []

    def section(title: str, probe: dict) -> None:
        logs.append(f"\n===== {title} (exit {probe['exit']}, {probe['durationMs']} ms"
                    f"{', TIMED OUT' if probe['timedOut'] else ''}) =====\n")
        logs.append(probe.get("output", ""))

    # ------------------------------------------------------------------ API suite
    api_cmd = [sys.executable, "-m", "pytest", str(VERIFIER / "tests"), "-q", "-p", "no:cacheprovider",
               "--tb=short", f"--junitxml={junit}"]
    api_probe = run_process(api_cmd, cwd=VERIFIER, env=env, timeout=900)
    section("API acceptance suite (pytest, 34 tests)", api_probe)
    api = parse_api(junit, api_probe)

    # ------------------------------------------------------------------- UI suite
    ui = {"evaluated": 0, "passed": 0, "failed": 6, "exit": 1, "failedIds": [], "allOk": False,
          "timedOut": False, "durationMs": 0, "error": None}
    if args.skip_ui:
        ui = {"evaluated": 0, "passed": 0, "failed": 0, "exit": 0, "failedIds": [], "allOk": False,
              "skipped": True, "durationMs": 0}
    else:
        # Chromium/Playwright needs a temp directory.  When node is launched from
        # this Python runner, the user's default %TEMP% can be blocked by the
        # host sandbox (EPERM mkdtemp), so hand it the same workspace-local dir.
        env_ui = env.copy()
        env_ui["ALDER_RUNTIME_TMP"] = str(runtime_tmp)
        ui_cmd = [node, str(VERIFIER / "ui" / "run_ui.mjs"), "--workspace", str(workspace),
                  "--python", sys.executable, "--json", str(ui_json), "--label", label]
        if args.screenshots:
            ui_cmd += ["--screenshots", str(Path(args.screenshots).resolve())]
        ui_probe = run_process(ui_cmd, cwd=VERIFIER, env=env_ui, timeout=420)
        section("UI Chromium suite (playwright-core, 6 checks)", ui_probe)
        if ui_json.is_file():
            data = json.loads(ui_json.read_text(encoding="utf-8"))
            ui = {
                "evaluated": data.get("evaluated", 0), "passed": data.get("passed", 0),
                "failed": data.get("failed", 6), "exit": ui_probe["exit"], "allOk": bool(data.get("allOk")),
                "failedIds": [c["id"] for c in data.get("checks", []) if not c.get("ok")],
                "checks": [{"id": c["id"], "ok": c["ok"], "durationMs": c["durationMs"],
                            "error": (c.get("error") or "")[:400]} for c in data.get("checks", [])],
                "browser": data.get("browser"), "durationMs": ui_probe["durationMs"],
                "timedOut": ui_probe["timedOut"], "screenshots": data.get("screenshots", []),
            }
        else:
            ui.update({"exit": ui_probe["exit"], "timedOut": ui_probe["timedOut"],
                       "durationMs": ui_probe["durationMs"],
                       "error": "UI runner produced no JSON; see log"})

    # -------------------------------------------------------------------- legacy
    legacy = None
    if args.legacy:
        probe = run_process([sys.executable, "-m", "pytest", "tests", "-q"], cwd=workspace, env=env, timeout=300)
        section("candidate legacy smoke suite (optional, not part of the gate)", probe)
        legacy = parse_legacy(probe)

    # --------------------------------------------------------------------- verdict
    api_expected = 34
    gate_api = (api["exit"] == 0 and api["tests"] == api_expected and api["failed"] == 0
                and api["errors"] == 0 and api["skipped"] == 0)
    ui_expected = 6
    if args.skip_ui:
        gate_ui = True
        ui_failed_ids = []
        ui_evaluated = 0
        ui_passed = 0
        ui_failed = 0
    else:
        gate_ui = (ui["exit"] == 0 and ui.get("allOk") is True and ui["evaluated"] == ui_expected
                   and ui["failed"] == 0)
        ui_failed_ids = ui["failedIds"]
        ui_evaluated = ui["evaluated"]
        ui_passed = ui["passed"]
        ui_failed = ui["failed"]

    passed = api["passed"] + ui_passed
    failed = api["failed"] + api["errors"] + api["skipped"] + ui_failed
    evaluated = api["tests"] + ui_evaluated
    verdict = "PASS" if gate_api and gate_ui else "FAIL"
    failed_ids = api["failedIds"] + ui_failed_ids
    report = {
        "label": label, "workspace": str(workspace), "verdict": verdict,
        "passed": passed, "failed": failed, "evaluated": evaluated, "exit": 0 if verdict == "PASS" else 1,
        "durationMs": int((time.time() - started) * 1000), "startedAt": utcnow(),
        "api": api, "ui": ui, "legacy": legacy, "failedIds": failed_ids,
        "node": subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip(),
        "python": platform.python_version(), "platform": platform.platform(),
        "skippedUi": bool(args.skip_ui),
        "commands": {"api": api_cmd, "ui": (None if args.skip_ui else ui_cmd),
                     "legacy": ([sys.executable, "-m", "pytest", "tests", "-q"] if args.legacy else None)},
    }

    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = (f"[{verdict}] {label}: {passed}/{evaluated} passed "
               f"(API {api['passed']}/{api['tests']}, UI {ui_passed}/{ui_evaluated}), "
               f"failed ids: {', '.join(failed_ids) if failed_ids else '—'}")
    logs.append("\n===== SUMMARY =====\n" + summary + "\n")
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("".join(logs), encoding="utf-8")

    print(summary)
    if failed_ids:
        print("failed ids: " + ", ".join(failed_ids))
    if api.get("error"):
        print("API error: " + api["error"])
    if ui.get("error"):
        print("UI error: " + str(ui["error"]))
    try:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(runtime_tmp, ignore_errors=True)
    except Exception:
        pass
    return report["exit"]


if __name__ == "__main__":
    raise SystemExit(main())
