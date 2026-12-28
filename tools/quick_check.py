"""Quick local sanity: boot a candidate workspace on a temp DB and hit core routes."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    # extracted zip has no .venv: fall back to the interpreter running this script
    PY = Path(sys.executable)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main(workspace: str) -> int:
    ws = Path(workspace).resolve()
    tmp = tempfile.mkdtemp(prefix="alder-quick-")
    port = free_port()
    env = os.environ.copy()
    env["ALDER_DB_PATH"] = str(Path(tmp) / "desk.sqlite3")
    proc = subprocess.Popen([str(PY), "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=str(ws), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(base + "/api/health", timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.15)
        else:
            print("server did not start")
            print(proc.stdout.read().decode(errors="replace") if proc.stdout else "")
            return 1

        staff = {"Authorization": "Bearer alder-demo-staff-mira"}
        member = {"Authorization": "Bearer alder-demo-member-petra"}
        with httpx.Client(base_url=base, timeout=10) as c:
            r = c.get("/api/tools", params={"available": "true", "page_size": 50, "sort": "available"}, headers=member)
            print("tools", r.status_code, "total", r.json().get("total"), "items", len(r.json().get("items", [])))
            r = c.get("/api/holds", params={"state": "requested"}, headers=staff)
            print("holds", r.status_code, "total", r.json().get("total"), [h["id"] for h in r.json().get("items", [])])
            key = "quick-check-key-0001"
            body = {"tool_id": "TL-007", "quantity": 1, "note": "quick check"}
            r = c.post("/api/holds", json=body, headers={**member, "Idempotency-Key": key})
            print("create", r.status_code, r.json().get("hold", {}).get("id"), r.json().get("error"))
            hid = r.json()["hold"]["id"]
            r2 = c.post("/api/holds", json=body, headers={**member, "Idempotency-Key": key})
            print("replay", r2.status_code, r2.headers.get("Idempotent-Replayed"), r2.json().get("hold", {}).get("id"))
            r = c.post(f"/api/holds/{hid}/approve", json={"expected_version": 1}, headers=staff)
            print("approve", r.status_code, r.json().get("hold", {}).get("state"), r.json().get("error"))
            r = c.post(f"/api/holds/{hid}/issue", json={"expected_version": 2}, headers={**staff, "Idempotency-Key": "quick-issue-key-0001"})
            print("issue", r.status_code, r.json().get("hold", {}).get("state"), r.json().get("error"))
            r = c.get("/api/tools", params={"search": "law"}, headers=member)
            print("search law", r.status_code, [t["name"] for t in r.json().get("items", [])], "total", r.json().get("total"))
            r = c.get("/", headers={})
            print("ui", r.status_code, len(r.content), "Hold Desk" in r.text)
            print(json.dumps({"status": "ok"}))
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "solution" / "workspace")))
