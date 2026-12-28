"""Verifier fixtures: every acceptance test gets a fresh candidate process and database.

The candidate is started with its own `uvicorn backend.main:app`; the tests speak
only HTTP through httpx.  Nothing from the candidate is imported into this process.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

WORKSPACE = Path(os.environ["CANDIDATE_WORKSPACE"]).resolve()
PYTHON = os.environ.get("CANDIDATE_PYTHON") or sys.executable


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture()
def live():
    tmp = tempfile.mkdtemp(prefix="alder-verify-")
    port = _free_port()
    env = os.environ.copy()
    env["ALDER_DB_PATH"] = str(Path(tmp) / "desk.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Write server output to a file, never an unread PIPE: an unhandled 500 on a
    # buggy candidate can print a long traceback and fill a Windows pipe buffer.
    log_path = Path(tmp) / "server.log"
    log_handle = open(log_path, "wb")
    proc = subprocess.Popen(
        [PYTHON, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port),
         "--log-level", "warning", "--no-access-log"],
        cwd=str(WORKSPACE), env=env, stdout=log_handle, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 30
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        try:
            if httpx.get(base + "/api/health", timeout=0.5).status_code == 200:
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.08)
    if not ready:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        log_handle.close()
        out = log_path.read_text(encoding="utf-8", errors="replace")
        raise RuntimeError(f"Candidate server did not start for {WORKSPACE}.\n{out[-4000:]}")
    try:
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_handle.close()
