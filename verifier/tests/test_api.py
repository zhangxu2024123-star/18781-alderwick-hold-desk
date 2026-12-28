"""Independent API acceptance suite for the Alderwick Hold Desk (34 tests).

Every test launches its own candidate uvicorn process on a fresh seeded SQLite
database (see conftest.live) and drives only public HTTP endpoints.

Groups:
  A (4)  auth, validation envelopes, 404 envelope, members boundary
  B (7)  catalogue pagination/filters/sort/search
  C (4)  holds visibility/filters/sort/pagination
  D (7)  create validation, idempotency, concurrency
  E (12) state machine, permissions, versions, capacity, damaged return
"""
from __future__ import annotations

from collections import Counter

import httpx

from alder_support import (
    IDRIS, JONAS, PETRA, STAFF, auth, approve, cancel, create, error_body, error_code, get_hold,
    get_tool, issue, new_key, parallel_posts, return_hold,
)

TOOL_NAMES_BY_NAME = [
    "Bench grinder", "Cordless drill kit", "Drywall lift", "Floor jack (2 tonne)", "Laser distance meter",
    "Lawn aerator", "Manual tile cutter", "Pipe cutter", "Pressure washer", "Random orbital sander",
    "Reciprocating saw", "Rotary belt seamer", "Torque wrench set", "Wallpaper steamer",
]


def _replayed(headers: dict) -> bool:
    for key, value in headers.items():
        if key.lower() == "idempotent-replayed":
            return str(value).lower() == "true"
    return False


# ============================================================================ A


def test_a01_health_and_auth_boundary(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        assert c.get("/api/health").json()["status"] == "ok"
        r = c.get("/api/tools")
        assert r.status_code == 401 and error_code(r) == "UNAUTHENTICATED"
        r = c.get("/api/me", headers={"Authorization": "Bearer not-a-real-token"})
        assert r.status_code == 401 and error_code(r) == "UNAUTHENTICATED"
        r = c.get("/api/me", headers={"Authorization": f"Basic {STAFF}"})
        assert r.status_code == 401 and error_code(r) == "UNAUTHENTICATED"
        r = c.get("/api/me", headers=auth(STAFF))
        assert r.status_code == 200
        assert r.json()["user"] == {"id": "U-STAFF-1", "name": "Mira Solano", "role": "staff"}
        r = c.get("/api/me", headers=auth(PETRA))
        assert r.json()["user"]["role"] == "member" and r.json()["user"]["id"] == "U-MEM-2"


def test_a02_query_validation_uses_error_envelope(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        header = auth(JONAS)

        r = c.get("/api/tools", params={"page": 0}, headers=header)
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR", r.text
        assert any(f.get("field") == "page" for f in error_body(r).get("fields", []))

        r = c.get("/api/tools", params={"page_size": 51}, headers=header)
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"
        assert any(f.get("field") == "page_size" for f in error_body(r).get("fields", []))

        r = c.get("/api/tools", params={"page": "many"}, headers=header)
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"

        r = c.get("/api/tools", params={"sort": "bogus"}, headers=header)
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"
        assert any(f.get("field") == "sort" for f in error_body(r).get("fields", []))

        r = c.get("/api/tools", params={"order": "sideways"}, headers=header)
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"

        r = c.get("/api/tools", params={"category": "Spaceships"}, headers=header)
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"

        r = c.get("/api/holds", params={"state": "banana"}, headers=auth(STAFF))
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"
        assert any(f.get("field") == "state" for f in error_body(r).get("fields", []))

        r = c.get("/api/holds", params={"sort": "colour"}, headers=auth(STAFF))
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"


def test_a03_unknown_route_is_a_safe_404_envelope(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/does-not-exist", headers=auth(STAFF))
        assert r.status_code == 404
        body = r.json()
        assert body.get("error", {}).get("code") == "NOT_FOUND"
        assert "message" in body["error"]


def test_a04_members_list_is_staff_only(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/members", headers=auth(JONAS))
        assert r.status_code == 403 and error_code(r) == "FORBIDDEN"
        r = c.get("/api/members", headers=auth(STAFF))
        assert r.status_code == 200
        items = r.json()["items"]
        assert {item["id"] for item in items} == {"U-MEM-1", "U-MEM-2", "U-MEM-3"}
        assert all(set(item) == {"id", "name"} for item in items)
        assert c.get("/api/members").status_code == 401


# ============================================================================ B


def test_b01_tools_pagination_meta_and_stable_name_order(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        pages = []
        for number in (1, 2, 3):
            r = c.get("/api/tools", params={"page": number, "page_size": 5, "sort": "name", "order": "asc"},
                      headers=auth(JONAS))
            assert r.status_code == 200, r.text
            data = r.json()
            assert data["page"] == number and data["page_size"] == 5
            assert data["total"] == 14 and data["total_pages"] == 3
            pages.append(data)

        assert pages[0]["has_prev"] is False and pages[0]["has_next"] is True
        assert pages[1]["has_prev"] is True and pages[1]["has_next"] is True
        assert pages[2]["has_prev"] is True and pages[2]["has_next"] is False
        assert [len(page["items"]) for page in pages] == [5, 5, 4]
        names = [tool["name"] for page in pages for tool in page["items"]]
        assert names == TOOL_NAMES_BY_NAME
        assert len({tool["id"] for page in pages for tool in page["items"]}) == 14


def test_b02_available_filter_happens_before_pagination(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/tools", params={"available": "true", "page_size": 5, "page": 1, "sort": "name"},
                  headers=auth(JONAS))
        assert r.status_code == 200
        first = r.json()
        assert first["total"] == 13 and first["total_pages"] == 3 and len(first["items"]) == 5
        assert all(tool["copies_available"] > 0 for tool in first["items"])
        assert first["has_next"] is True

        r = c.get("/api/tools", params={"available": "true", "page_size": 5, "page": 3, "sort": "name"},
                  headers=auth(JONAS))
        last = r.json()
        assert len(last["items"]) == 3 and last["has_next"] is False
        assert all(tool["copies_available"] > 0 for tool in last["items"])

        r = c.get("/api/tools", params={"available": "false", "page_size": 50}, headers=auth(JONAS))
        data = r.json()
        assert data["total"] == 1 and data["total_pages"] == 1
        assert [tool["id"] for tool in data["items"]] == ["TL-009"]
        assert data["items"][0]["copies_available"] == 0

        # available=true never implies active: TL-010 is retired yet has free copies.
        r = c.get("/api/tools", params={"available": "true", "status": "retired", "page_size": 50},
                  headers=auth(JONAS))
        assert [tool["id"] for tool in r.json()["items"]] == ["TL-010"]


def test_b03_category_status_filters_and_total_sort(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/tools", params={"status": "retired", "page_size": 50}, headers=auth(JONAS))
        data = r.json()
        assert data["total"] == 1
        assert [tool["id"] for tool in data["items"]] == ["TL-010"]
        assert data["items"][0]["status"] == "retired"

        r = c.get("/api/tools", params={"category": "Home", "sort": "total", "order": "desc", "page_size": 50},
                  headers=auth(JONAS))
        data = r.json()
        assert data["total"] == 3
        assert [tool["id"] for tool in data["items"]] == ["TL-005", "TL-006", "TL-009"]
        assert [tool["copies_total"] for tool in data["items"]] == [2, 2, 1]

        r = c.get("/api/tools", params={"category": "Home", "status": "active", "available": "false",
                                        "page_size": 50}, headers=auth(JONAS))
        data = r.json()
        assert data["total"] == 1 and [tool["id"] for tool in data["items"]] == ["TL-009"]


def test_b04_sort_by_available_copies_with_id_tiebreak(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/tools", params={"sort": "available", "order": "desc", "page_size": 50},
                  headers=auth(JONAS))
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["total"] == 14 and data["total_pages"] == 1
        assert [tool["id"] for tool in data["items"]] == [
            "TL-011", "TL-010",
            "TL-001", "TL-002", "TL-004", "TL-006", "TL-007", "TL-012", "TL-013", "TL-014",
            "TL-003", "TL-005", "TL-008", "TL-009",
        ]
        avail = [tool["copies_available"] for tool in data["items"]]
        assert avail == [4, 3, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 0]
        # Every computed count is the sum of its parts.
        for tool in data["items"]:
            assert tool["copies_available"] == (
                tool["copies_total"] - tool["copies_on_loan"] - tool["copies_in_repair"] - tool["copies_reserved"]
            )


def test_b05_search_is_case_insensitive_and_trims(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/tools", params={"search": "dr", "page_size": 50}, headers=auth(JONAS))
        data = r.json()
        assert data["total"] == 2
        assert sorted(tool["name"] for tool in data["items"]) == ["Cordless drill kit", "Drywall lift"]

        r = c.get("/api/tools", params={"search": "  DRILL  ", "page_size": 50}, headers=auth(JONAS))
        data = r.json()
        assert data["total"] == 1
        assert [tool["name"] for tool in data["items"]] == ["Cordless drill kit"]

        r = c.get("/api/tools", params={"search": "   ", "page_size": 50}, headers=auth(JONAS))
        assert r.json()["total"] == 14


def test_b06_search_escapes_like_wildcards(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        for term in ("%", "_", "dr_ll", "%drill%", "\\\\"):
            r = c.get("/api/tools", params={"search": term, "page_size": 50}, headers=auth(JONAS))
            assert r.status_code == 200, (term, r.text)
            assert r.json()["total"] == 0, f"search {term!r} should match nothing literally, got {r.json()['items']}"
        r = c.get("/api/tools", params={"search": "drill", "page_size": 50}, headers=auth(JONAS))
        assert r.json()["total"] == 1


def test_b07_page_beyond_the_last_is_empty_but_consistent(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/tools", params={"page": 99, "page_size": 5}, headers=auth(JONAS))
        assert r.status_code == 200
        data = r.json()
        assert data["items"] == []
        assert data["page"] == 99 and data["page_size"] == 5
        assert data["total"] == 14 and data["total_pages"] == 3
        assert data["has_next"] is False and data["has_prev"] is True


# ============================================================================ C


def test_c01_members_only_see_their_own_holds(live):
    expected = {
        JONAS: {"H-1001", "H-1004", "H-1006", "H-1010"},
        PETRA: {"H-1002", "H-1005", "H-1007"},
        IDRIS: {"H-1003", "H-1008", "H-1009"},
    }
    with httpx.Client(base_url=live, timeout=20) as c:
        for token, ids in expected.items():
            r = c.get("/api/holds", params={"page_size": 50}, headers=auth(token))
            assert r.status_code == 200, r.text
            data = r.json()
            assert data["total"] == len(ids)
            assert {item["id"] for item in data["items"]} == ids
            assert all(item["member_id"] == data["items"][0]["member_id"] for item in data["items"])

        r = c.get("/api/holds", params={"member_id": "U-MEM-2"}, headers=auth(JONAS))
        assert r.status_code == 403 and error_code(r) == "FORBIDDEN"
        r = c.get("/api/holds", params={"member_id": "U-MEM-1"}, headers=auth(JONAS))
        assert r.status_code == 200 and r.json()["total"] == 4


def test_c02_staff_filters_and_hold_shape(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/holds", params={"state": "approved", "page_size": 50}, headers=auth(STAFF))
        data = r.json()
        assert data["total"] == 3
        assert [h["id"] for h in data["items"]] == ["H-1009", "H-1007", "H-1001"]
        sample = next(h for h in data["items"] if h["id"] == "H-1001")
        assert sample["member_name"] == "Jonas Vale"
        assert sample["tool_name"] == "Cordless drill kit"
        assert sample["member_id"] == "U-MEM-1" and sample["tool_id"] == "TL-001"
        assert sample["version"] == 2 and sample["note"] == "Shelf pins for the workshop"
        assert sample["state"] == "approved"
        assert sample["returned_condition"] is None

        r = c.get("/api/holds", params={"tool_id": "TL-001", "page_size": 50}, headers=auth(STAFF))
        assert r.json()["total"] == 3
        assert [h["id"] for h in r.json()["items"]] == ["H-1001", "H-1010", "H-1004"]

        r = c.get("/api/holds", params={"member_id": "U-MEM-2", "state": "requested", "page_size": 50},
                  headers=auth(STAFF))
        assert [h["id"] for h in r.json()["items"]] == ["H-1005"]


def test_c03_holds_sort_updated_and_tool_with_stable_ties(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/holds", params={"sort": "updated", "order": "asc", "page_size": 50}, headers=auth(STAFF))
        assert r.status_code == 200, r.text
        assert [h["id"] for h in r.json()["items"]] == [
            "H-1010", "H-1006", "H-1004", "H-1001", "H-1002",
            "H-1003", "H-1005", "H-1007", "H-1008", "H-1009",
        ]

        r = c.get("/api/holds", params={"sort": "tool", "order": "asc", "page_size": 50}, headers=auth(STAFF))
        assert [h["id"] for h in r.json()["items"]] == [
            "H-1001", "H-1004", "H-1010", "H-1007", "H-1008",
            "H-1005", "H-1003", "H-1002", "H-1006", "H-1009",
        ]

        r = c.get("/api/holds", params={"sort": "created", "order": "desc", "page_size": 50}, headers=auth(STAFF))
        assert [h["id"] for h in r.json()["items"]] == [
            "H-1009", "H-1008", "H-1007", "H-1005", "H-1003",
            "H-1002", "H-1001", "H-1006", "H-1010", "H-1004",
        ]


def test_c04_holds_pagination_does_not_repeat_or_skip(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        collected = []
        for number, size, last in ((1, 4, False), (2, 4, False), (3, 4, True)):
            r = c.get("/api/holds", params={"page": number, "page_size": 4}, headers=auth(STAFF))
            data = r.json()
            assert data["page"] == number and data["page_size"] == 4
            assert data["total"] == 10 and data["total_pages"] == 3
            assert data["has_prev"] is (number > 1)
            assert data["has_next"] is (not last)
            collected.extend(h["id"] for h in data["items"])
        assert collected == [
            "H-1009", "H-1008", "H-1007", "H-1005", "H-1003",
            "H-1002", "H-1001", "H-1006", "H-1010", "H-1004",
        ]
        assert len(set(collected)) == 10


# ============================================================================ D


def test_d01_create_validation_and_retired_tool(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = create(c, JONAS, tool_id="TL-006", member_id="U-MEM-2")
        assert r.status_code == 403 and error_code(r) == "FORBIDDEN"

        r = c.post("/api/holds", json={"tool_id": "TL-006", "quantity": 1}, headers=auth(STAFF, new_key()))
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"
        assert any(f.get("field") == "member_id" for f in error_body(r).get("fields", []))

        r = create(c, PETRA, tool_id="TL-999")
        assert r.status_code == 404 and error_code(r) == "TOOL_NOT_FOUND"

        r = create(c, PETRA, tool_id="TL-008", quantity=2)
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"
        assert any(f.get("field") == "quantity" for f in error_body(r).get("fields", []))

        r = create(c, PETRA, tool_id="TL-010", quantity=1)
        assert r.status_code == 409 and error_code(r) == "TOOL_RETIRED"

        r = create(c, STAFF, tool_id="TL-007", member_id="U-MEM-999")
        assert r.status_code == 404 and error_code(r) == "MEMBER_NOT_FOUND"

        r = c.get("/api/holds", params={"page_size": 50}, headers=auth(STAFF))
        assert r.json()["total"] == 10


def test_d02_note_is_trimmed_and_bounded(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = create(c, IDRIS, tool_id="TL-012", note="   quiet   edging   ")
        assert r.status_code == 201, r.text
        assert r.json()["hold"]["note"] == "quiet   edging"

        r = create(c, IDRIS, tool_id="TL-014", note="x" * 141)
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"
        assert any(f.get("field") == "note" for f in error_body(r).get("fields", []))

        r = c.get("/api/holds", params={"tool_id": "TL-014", "page_size": 50}, headers=auth(STAFF))
        assert r.json()["total"] == 0


def test_d03_active_hold_uniqueness_and_failed_key_is_not_consumed(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        key = new_key("active")
        r = create(c, PETRA, tool_id="TL-006", key=key)
        assert r.status_code == 409 and error_code(r) == "ALREADY_ACTIVE"
        assert error_body(r).get("details", {}).get("hold_id") == "H-1005"

        r = cancel(c, PETRA, "H-1005", 1)
        assert r.status_code == 200, r.text
        assert r.json()["hold"]["state"] == "cancelled"
        assert get_tool(c, STAFF, "TL-006")["copies_reserved"] == 0

        # The 409 above did not consume the key: the same request now succeeds.
        r = create(c, PETRA, tool_id="TL-006", key=key)
        assert r.status_code == 201, r.text
        hold = r.json()["hold"]
        assert hold["state"] == "requested" and hold["member_id"] == "U-MEM-2"

        r = create(c, PETRA, tool_id="TL-006", key=key)
        assert r.status_code == 201 and _replayed(r.headers)
        assert r.json()["hold"]["id"] == hold["id"]

        r = c.get("/api/holds", params={"tool_id": "TL-006", "page_size": 50}, headers=auth(STAFF))
        assert r.json()["total"] == 2


def test_d04_idempotent_replay_same_body_and_mismatch(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        key = new_key("replay")
        r1 = create(c, JONAS, tool_id="TL-006", note="replay-check", key=key)
        assert r1.status_code == 201, r1.text
        assert not _replayed(r1.headers)
        body1 = r1.json()
        hold_id = body1["hold"]["id"]
        assert body1["hold"]["state"] == "requested" and body1["hold"]["note"] == "replay-check"

        r2 = create(c, JONAS, tool_id="TL-006", note="replay-check", key=key)
        assert r2.status_code == 201 and _replayed(r2.headers)
        assert r2.json() == body1

        # Same key, different payload -> 409 and no second hold.
        r3 = create(c, JONAS, tool_id="TL-006", note="not the same", key=key)
        assert r3.status_code == 409 and error_code(r3) == "IDEMPOTENCY_MISMATCH"
        r4 = create(c, JONAS, tool_id="TL-006", note="replay-check", quantity=2, key=key)
        assert r4.status_code == 409 and error_code(r4) == "IDEMPOTENCY_MISMATCH"

        r = c.get("/api/holds", params={"tool_id": "TL-006", "page_size": 50}, headers=auth(STAFF))
        data = r.json()
        assert data["total"] == 2  # seeded H-1005 + exactly one new hold
        assert [h["id"] for h in data["items"] if h["note"] == "replay-check"] == [hold_id]


def test_d05_idempotency_key_validation_on_create_and_issue(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        body = {"tool_id": "TL-007", "quantity": 1, "note": "key validation"}
        r = c.post("/api/holds", json=body, headers=auth(JONAS))
        assert r.status_code == 400 and error_code(r) == "IDEMPOTENCY_KEY_REQUIRED"
        for bad in ("short", "has space key", "bad!characters", "x" * 81):
            r = c.post("/api/holds", json=body, headers=auth(JONAS, bad))
            assert r.status_code == 400, (bad, r.status_code, r.text)
            assert error_code(r) == "INVALID_IDEMPOTENCY_KEY"

        r = c.get("/api/holds", params={"tool_id": "TL-007", "page_size": 50}, headers=auth(STAFF))
        assert r.json()["total"] == 0

        r = c.post("/api/holds", json=body, headers=auth(JONAS, "Abcdefg1"))
        assert r.status_code == 201, r.text

        r = c.post("/api/holds/H-1007/issue", json={"expected_version": 2}, headers=auth(STAFF))
        assert r.status_code == 400 and error_code(r) == "IDEMPOTENCY_KEY_REQUIRED"
        assert get_hold(c, STAFF, "H-1007")["state"] == "approved"


def test_d06_concurrent_same_key_create_is_single_hold(live):
    key = new_key("samekey")
    body = {"tool_id": "TL-007", "quantity": 1, "note": "same key race"}
    results = parallel_posts(live, [
        {"path": "/api/holds", "json": body, "headers": auth(IDRIS, key)} for _ in range(2)
    ])
    assert [r["status"] for r in results] == [201, 201], results
    assert len({r["body"]["hold"]["id"] for r in results}) == 1
    assert sum(1 for r in results if _replayed(r["headers"])) == 1
    assert results[0]["body"] == results[1]["body"]
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/holds", params={"tool_id": "TL-007", "page_size": 50}, headers=auth(STAFF))
        assert r.json()["total"] == 1


def test_d07_concurrent_different_keys_still_one_active_hold(live):
    body = {"tool_id": "TL-007", "quantity": 1, "note": "two intents"}
    results = parallel_posts(live, [
        {"path": "/api/holds", "json": body, "headers": auth(IDRIS, new_key())} for _ in range(2)
    ])
    assert sorted(r["status"] for r in results) == [201, 409], results
    loser = next(r for r in results if r["status"] == 409)
    assert loser["body"].get("error", {}).get("code") == "ALREADY_ACTIVE"
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/holds", params={"tool_id": "TL-007", "page_size": 50}, headers=auth(STAFF))
        assert r.json()["total"] == 1


# ============================================================================ E


def test_e01_staff_only_actions(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = approve(c, JONAS, "H-1003", 1)
        assert r.status_code == 403 and error_code(r) == "FORBIDDEN"
        r = issue(c, JONAS, "H-1002", 3)
        assert r.status_code == 403 and error_code(r) == "FORBIDDEN"
        r = return_hold(c, JONAS, "H-1002", 3, "good")
        assert r.status_code == 403 and error_code(r) == "FORBIDDEN"

        assert get_hold(c, STAFF, "H-1003")["state"] == "requested"
        assert get_hold(c, STAFF, "H-1003")["version"] == 1
        assert get_hold(c, STAFF, "H-1002")["state"] == "issued"
        assert get_hold(c, STAFF, "H-1002")["version"] == 3


def test_e02_cancel_ownership_and_release(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = cancel(c, JONAS, "H-1005", 1)  # Petra's hold
        assert r.status_code == 403 and error_code(r) == "FORBIDDEN"
        assert get_hold(c, STAFF, "H-1005")["state"] == "requested"

        r = cancel(c, PETRA, "H-1005", 1)
        assert r.status_code == 200, r.text
        hold = r.json()["hold"]
        assert hold["state"] == "cancelled" and hold["version"] == 2
        assert hold["cancelled_by"] == "U-MEM-2"
        tool = get_tool(c, STAFF, "TL-006")
        assert tool["copies_reserved"] == 0 and tool["copies_available"] == 2

        r = cancel(c, PETRA, "H-1002", 3)  # issued: cannot be cancelled
        assert r.status_code == 409 and error_code(r) == "INVALID_TRANSITION"
        assert error_body(r).get("details", {}).get("from") == "issued"

        # Cancelling an approved hold does release its reservation.
        r = cancel(c, IDRIS, "H-1009", 2)
        assert r.status_code == 200, r.text
        assert r.json()["hold"]["state"] == "cancelled" and r.json()["hold"]["version"] == 3
        tool = get_tool(c, STAFF, "TL-005")
        assert tool["copies_reserved"] == 0 and tool["copies_available"] == 2


def test_e03_optimistic_version_conflict_and_increment(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = approve(c, STAFF, "H-1003", 2)
        assert r.status_code == 409 and error_code(r) == "VERSION_CONFLICT"
        details = error_body(r).get("details", {})
        assert details.get("current_version") == 1 and details.get("current_state") == "requested"
        assert get_hold(c, STAFF, "H-1003")["state"] == "requested"

        r = approve(c, STAFF, "H-1003", 1)
        assert r.status_code == 200, r.text
        hold = r.json()["hold"]
        assert hold["state"] == "approved" and hold["version"] == 2
        assert r.json()["tool"]["copies_reserved"] == 1
        assert r.json()["tool"]["copies_available"] == 1

        r = approve(c, STAFF, "H-1003", 1)
        assert r.status_code == 409 and error_code(r) == "VERSION_CONFLICT"
        assert error_body(r).get("details", {}).get("current_version") == 2
        assert error_body(r).get("details", {}).get("current_state") == "approved"

        r = approve(c, STAFF, "H-1003", 2)
        assert r.status_code == 409 and error_code(r) == "INVALID_TRANSITION"


def test_e04_invalid_transitions_do_not_corrupt_counts(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = issue(c, STAFF, "H-1003", 1)
        assert r.status_code == 409 and error_code(r) == "INVALID_TRANSITION"
        assert error_body(r).get("details", {}).get("action") == "issue"

        r = return_hold(c, STAFF, "H-1003", 1, "good")
        assert r.status_code == 409 and error_code(r) == "INVALID_TRANSITION"

        r = approve(c, STAFF, "H-1002", 3)
        assert r.status_code == 409 and error_code(r) == "INVALID_TRANSITION"

        r = cancel(c, STAFF, "H-1002", 3)
        assert r.status_code == 409 and error_code(r) == "INVALID_TRANSITION"

        assert get_hold(c, STAFF, "H-1003")["state"] == "requested"
        assert get_hold(c, STAFF, "H-1003")["version"] == 1
        assert get_hold(c, STAFF, "H-1002")["state"] == "issued"
        assert get_hold(c, STAFF, "H-1002")["version"] == 3
        tool = get_tool(c, STAFF, "TL-004")
        assert tool["copies_on_loan"] == 1 and tool["copies_reserved"] == 0
        assert tool["copies_available"] == 2


def test_e05_command_body_validation_envelopes(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.post("/api/holds/H-1003/approve", json={}, headers=auth(STAFF))
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"
        assert any(f.get("field") == "expected_version" for f in error_body(r).get("fields", []))

        r = c.post("/api/holds/H-1003/approve", json={"expected_version": 0}, headers=auth(STAFF))
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"

        r = c.post("/api/holds/H-1003/approve", json={"expected_version": 1, "extra": True},
                   headers=auth(STAFF))
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"

        r = c.post("/api/holds/H-1002/return", json={"expected_version": 3, "condition": "lost"},
                   headers=auth(STAFF))
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"

        r = c.post("/api/holds", json={"tool_id": "TL-007", "quantity": 4},
                   headers=auth(JONAS, new_key()))
        assert r.status_code == 422 and error_code(r) == "VALIDATION_ERROR"
        assert any(f.get("field") == "quantity" for f in error_body(r).get("fields", []))


def test_e06_approve_refuses_when_reservations_leave_too_few(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = create(c, PETRA, tool_id="TL-001", quantity=3)
        assert r.status_code == 201, r.text
        hold = r.json()["hold"]
        assert hold["state"] == "requested" and hold["quantity"] == 3

        r = approve(c, STAFF, hold["id"], 1)
        assert r.status_code == 409 and error_code(r) == "INSUFFICIENT_COPIES", r.text
        details = error_body(r).get("details", {})
        assert details.get("available") == 2 and details.get("requested") == 3

        assert get_hold(c, STAFF, hold["id"])["state"] == "requested"
        assert get_hold(c, STAFF, hold["id"])["version"] == 1
        tool = get_tool(c, STAFF, "TL-001")
        assert tool["copies_reserved"] == 1 and tool["copies_available"] == 2


def test_e07_last_free_copy_boundary(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = create(c, JONAS, tool_id="TL-003", quantity=1)
        assert r.status_code == 201, r.text
        first = r.json()["hold"]
        r = approve(c, STAFF, first["id"], 1)
        assert r.status_code == 200, r.text
        assert r.json()["tool"]["copies_reserved"] == 2
        assert r.json()["tool"]["copies_available"] == 0

        r = create(c, IDRIS, tool_id="TL-003", quantity=1)
        assert r.status_code == 201, r.text
        second = r.json()["hold"]
        r = approve(c, STAFF, second["id"], 1)
        assert r.status_code == 409 and error_code(r) == "INSUFFICIENT_COPIES"
        details = error_body(r).get("details", {})
        assert details.get("available") == 0 and details.get("requested") == 1
        assert get_hold(c, STAFF, second["id"])["state"] == "requested"
        assert get_tool(c, STAFF, "TL-003")["copies_reserved"] == 2


def test_e08_full_lifecycle_versions_and_counters(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = create(c, IDRIS, tool_id="TL-012", quantity=1, note="lifecycle")
        assert r.status_code == 201
        hold = r.json()["hold"]
        assert hold["version"] == 1 and hold["state"] == "requested"

        r = approve(c, STAFF, hold["id"], 1)
        assert r.status_code == 200, r.text
        hold = r.json()["hold"]
        assert hold["state"] == "approved" and hold["version"] == 2
        assert hold["approved_by"] == "U-STAFF-1" and hold["approved_at"]
        tool = r.json()["tool"]
        assert tool["copies_reserved"] == 1 and tool["copies_available"] == 1

        r = issue(c, STAFF, hold["id"], 2)
        assert r.status_code == 200, r.text
        hold = r.json()["hold"]
        assert hold["state"] == "issued" and hold["version"] == 3 and hold["issued_at"]
        tool = r.json()["tool"]
        assert tool["copies_reserved"] == 0 and tool["copies_on_loan"] == 1 and tool["copies_available"] == 1

        r = return_hold(c, STAFF, hold["id"], 3, "good")
        assert r.status_code == 200, r.text
        hold = r.json()["hold"]
        assert hold["state"] == "returned" and hold["version"] == 4
        assert hold["returned_condition"] == "good" and hold["returned_at"]
        tool = r.json()["tool"]
        assert tool["copies_on_loan"] == 0 and tool["copies_in_repair"] == 0
        assert tool["copies_reserved"] == 0 and tool["copies_available"] == 2


def test_e09_damaged_return_moves_copies_into_repair(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = create(c, IDRIS, tool_id="TL-013", quantity=2, note="damaged drill")
        assert r.status_code == 201, r.text
        hold = r.json()["hold"]
        r = approve(c, STAFF, hold["id"], 1)
        assert r.status_code == 200, r.text
        hold = r.json()["hold"]
        assert r.json()["tool"]["copies_reserved"] == 2
        assert r.json()["tool"]["copies_available"] == 0

        r = issue(c, STAFF, hold["id"], hold["version"])
        assert r.status_code == 200, r.text
        hold = r.json()["hold"]
        assert r.json()["tool"]["copies_on_loan"] == 2
        assert r.json()["tool"]["copies_reserved"] == 0

        r = return_hold(c, STAFF, hold["id"], hold["version"], "damaged")
        assert r.status_code == 200, r.text
        hold = r.json()["hold"]
        assert hold["state"] == "returned" and hold["returned_condition"] == "damaged"
        tool = r.json()["tool"]
        assert tool["copies_on_loan"] == 0 and tool["copies_in_repair"] == 2
        assert tool["copies_reserved"] == 0 and tool["copies_available"] == 0


def test_e10_issue_idempotency_replay_and_mismatch(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = create(c, IDRIS, tool_id="TL-014", quantity=1)
        assert r.status_code == 201
        hold = r.json()["hold"]
        r = approve(c, STAFF, hold["id"], 1)
        assert r.status_code == 200
        hold = r.json()["hold"]

        key = new_key("issue-idem")
        r1 = issue(c, STAFF, hold["id"], hold["version"], key)
        assert r1.status_code == 200, r1.text
        assert not _replayed(r1.headers)
        body1 = r1.json()
        assert body1["hold"]["state"] == "issued"
        assert body1["tool"]["copies_on_loan"] == 1 and body1["tool"]["copies_reserved"] == 0

        r2 = issue(c, STAFF, hold["id"], hold["version"], key)
        assert r2.status_code == 200 and _replayed(r2.headers)
        assert r2.json() == body1

        r3 = issue(c, STAFF, hold["id"], body1["hold"]["version"], key)
        assert r3.status_code == 409 and error_code(r3) == "IDEMPOTENCY_MISMATCH"

        tool = get_tool(c, STAFF, "TL-014")
        assert tool["copies_on_loan"] == 1 and tool["copies_reserved"] == 0
        assert tool["copies_available"] == 1


def test_e11_concurrent_issue_same_hold_only_one_wins(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        r = create(c, IDRIS, tool_id="TL-014", quantity=1)
        hold = r.json()["hold"]
        r = approve(c, STAFF, hold["id"], 1)
        assert r.status_code == 200, r.text
        version = r.json()["hold"]["version"]

    results = parallel_posts(live, [
        {"path": f"/api/holds/{hold['id']}/issue", "json": {"expected_version": version},
         "headers": auth(STAFF, new_key("issue-race"))} for _ in range(2)
    ])
    assert sorted(r["status"] for r in results) == [200, 409], results
    loser = next(r for r in results if r["status"] == 409)
    assert loser["body"].get("error", {}).get("code") == "VERSION_CONFLICT"
    assert loser["body"]["error"].get("details", {}).get("current_version") == version + 1

    with httpx.Client(base_url=live, timeout=20) as c:
        final = get_hold(c, STAFF, hold["id"])
        assert final["state"] == "issued" and final["version"] == version + 1
        tool = get_tool(c, STAFF, "TL-014")
        assert tool["copies_on_loan"] == 1 and tool["copies_reserved"] == 0


def test_e12_concurrent_approvals_never_oversell_last_copy(live):
    with httpx.Client(base_url=live, timeout=20) as c:
        a = create(c, IDRIS, tool_id="TL-008", quantity=1).json()["hold"]
        b = create(c, JONAS, tool_id="TL-008", quantity=1).json()["hold"]

    results = parallel_posts(live, [
        {"path": f"/api/holds/{hold['id']}/approve", "json": {"expected_version": 1}, "headers": auth(STAFF)}
        for hold in (a, b)
    ])
    assert sorted(r["status"] for r in results) == [200, 409], results
    loser = next(r for r in results if r["status"] == 409)
    assert loser["body"].get("error", {}).get("code") == "INSUFFICIENT_COPIES", loser
    details = loser["body"]["error"].get("details", {})
    assert details.get("available") == 0 and details.get("requested") == 1

    with httpx.Client(base_url=live, timeout=20) as c:
        r = c.get("/api/holds", params={"tool_id": "TL-008", "page_size": 50}, headers=auth(STAFF))
        states = Counter(h["state"] for h in r.json()["items"])
        assert states == Counter({"approved": 1, "requested": 1})
        tool = get_tool(c, STAFF, "TL-008")
        assert tool["copies_reserved"] == 1 and tool["copies_available"] == 0
