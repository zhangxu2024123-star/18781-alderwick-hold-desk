"""Shared HTTP helpers for the Alderwick acceptance suite (independent of candidate code)."""
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

STAFF = "alder-demo-staff-mira"
STAFF2 = "alder-demo-staff-tomas"
JONAS = "alder-demo-member-jonas"
PETRA = "alder-demo-member-petra"
IDRIS = "alder-demo-member-idris"

MEMBERS = {"U-MEM-1": JONAS, "U-MEM-2": PETRA, "U-MEM-3": IDRIS}


def auth(token: str, key: str | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    if key is not None:
        headers["Idempotency-Key"] = key
    return headers


def new_key(prefix: str = "verify-key") -> str:
    return f"{prefix}-{uuid.uuid4().hex}"[:76]


def error_code(response: httpx.Response):
    try:
        return response.json().get("error", {}).get("code")
    except Exception:
        return None


def error_body(response: httpx.Response) -> dict:
    try:
        return response.json().get("error", {})
    except Exception:
        return {}


def create(client: httpx.Client, token: str, *, tool_id: str = "TL-007", quantity: int = 1,
           note: str | None = None, member_id: str | None = None, key: str | None = None) -> httpx.Response:
    body: dict = {"tool_id": tool_id, "quantity": quantity}
    if note is not None:
        body["note"] = note
    if member_id is not None:
        body["member_id"] = member_id
    return client.post("/api/holds", json=body, headers=auth(token, key if key is not None else new_key()))


def approve(client: httpx.Client, token: str, hold_id: str, version: int) -> httpx.Response:
    return client.post(f"/api/holds/{hold_id}/approve", json={"expected_version": version}, headers=auth(token))


def issue(client: httpx.Client, token: str, hold_id: str, version: int, key: str | None = None) -> httpx.Response:
    return client.post(f"/api/holds/{hold_id}/issue", json={"expected_version": version},
                       headers=auth(token, key if key is not None else new_key("issue")))


def return_hold(client: httpx.Client, token: str, hold_id: str, version: int, condition: str) -> httpx.Response:
    return client.post(f"/api/holds/{hold_id}/return",
                       json={"expected_version": version, "condition": condition}, headers=auth(token))


def cancel(client: httpx.Client, token: str, hold_id: str, version: int) -> httpx.Response:
    return client.post(f"/api/holds/{hold_id}/cancel", json={"expected_version": version}, headers=auth(token))


def get_tool(client: httpx.Client, token: str, tool_id: str) -> dict:
    response = client.get("/api/tools", params={"search": "", "page_size": 50}, headers=auth(token))
    assert response.status_code == 200, response.text
    for item in response.json()["items"]:
        if item["id"] == tool_id:
            return item
    raise AssertionError(f"tool {tool_id} not found in catalogue listing")


def get_hold(client: httpx.Client, token: str, hold_id: str) -> dict:
    response = client.get("/api/holds", params={"page_size": 50}, headers=auth(token))
    assert response.status_code == 200, response.text
    for item in response.json()["items"]:
        if item["id"] == hold_id:
            return item
    raise AssertionError(f"hold {hold_id} not found")


def parallel_posts(base_url: str, calls: list[dict]) -> list[dict]:
    """Fire POSTs at one barrier from separate HTTP clients.  Order of results matches calls."""
    barrier = threading.Barrier(len(calls))

    def run(call: dict) -> dict:
        with httpx.Client(base_url=base_url, timeout=40.0) as client:
            barrier.wait(timeout=20)
            response = client.post(call["path"], json=call["json"], headers=call["headers"])
            try:
                body = response.json()
            except Exception:
                body = {"raw": response.text[:500]}
            return {"status": response.status_code, "body": body, "headers": dict(response.headers)}

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(run, calls))
