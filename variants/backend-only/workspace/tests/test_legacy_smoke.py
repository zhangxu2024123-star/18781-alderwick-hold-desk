"""Legacy happy-path smoke tests (run with: pytest tests -q).

These four checks describe what already worked in the handwritten ledger and the
first API draft.  They are not the acceptance suite — keep them green anyway.
"""
from __future__ import annotations

import httpx

from conftest import MEMBER, STAFF, auth


def test_health_and_identity(base_url):
    with httpx.Client(base_url=base_url, timeout=10) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/me", headers=auth(STAFF)).json()["user"]["role"] == "staff"
        assert client.get("/api/me", headers=auth(MEMBER)).json()["user"]["name"] == "Petra Nwosu"
        assert client.get("/api/me").status_code == 401


def test_catalogue_by_category_is_sorted(base_url):
    with httpx.Client(base_url=base_url, timeout=10) as client:
        resp = client.get("/api/tools", params={"category": "Garden", "sort": "name", "order": "asc"},
                          headers=auth(MEMBER))
        assert resp.status_code == 200
        body = resp.json()
        names = [item["name"] for item in body["items"]]
        assert names == ["Lawn aerator", "Pressure washer"]
        tool = body["items"][0]
        assert {"copies_total", "copies_on_loan", "copies_in_repair", "copies_reserved",
                "copies_available", "status"} <= set(tool)


def test_request_approve_issue_return_happy_path(base_url):
    with httpx.Client(base_url=base_url, timeout=10) as client:
        created = client.post(
            "/api/holds",
            json={"tool_id": "TL-007", "quantity": 1, "note": "legacy smoke"},
            headers={**auth(MEMBER), "Idempotency-Key": "legacy-smoke-create-0001"},
        )
        assert created.status_code == 201, created.text
        hold = created.json()["hold"]
        assert hold["state"] == "requested"

        approved = client.post(f"/api/holds/{hold['id']}/approve",
                               json={"expected_version": hold["version"]}, headers=auth(STAFF))
        assert approved.status_code == 200, approved.text
        hold = approved.json()["hold"]
        assert hold["state"] == "approved"

        issued = client.post(
            f"/api/holds/{hold['id']}/issue",
            json={"expected_version": hold["version"]},
            headers={**auth(STAFF), "Idempotency-Key": "legacy-smoke-issue-0001"},
        )
        assert issued.status_code == 200, issued.text
        hold = issued.json()["hold"]
        assert hold["state"] == "issued"

        returned = client.post(f"/api/holds/{hold['id']}/return",
                               json={"expected_version": hold["version"], "condition": "good"},
                               headers=auth(STAFF))
        assert returned.status_code == 200, returned.text
        assert returned.json()["hold"]["state"] == "returned"
        assert returned.json()["hold"]["returned_condition"] == "good"


def test_staff_can_filter_requested_holds(base_url):
    with httpx.Client(base_url=base_url, timeout=10) as client:
        resp = client.get("/api/holds", params={"state": "requested", "page_size": 50}, headers=auth(STAFF))
        assert resp.status_code == 200
        ids = {item["id"] for item in resp.json()["items"]}
        assert {"H-1003", "H-1005", "H-1008"} <= ids
        sample = resp.json()["items"][0]
        assert {"id", "member_name", "tool_name", "state", "version"} <= set(sample)
