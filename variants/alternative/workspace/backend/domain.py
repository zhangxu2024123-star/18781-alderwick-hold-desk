"""Domain rules for the Alderwick Hold Desk.

Everything that can change data runs in one `BEGIN IMMEDIATE` SQLite transaction.
That makes the availability check, the optimistic-version check and the counter
updates one atomic step, so two desks can never approve the last copy at once.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from . import db
from .db import ACTIVE_STATES, CATEGORIES, HOLD_STATES, TOOL_STATUSES

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,79}$")
NOTE_MAX_LEN = 140
SEARCH_MAX_LEN = 60

TOOL_SORTS = {"name": "LOWER(name)", "category": "LOWER(category)", "available": "({avail})", "total": "copies_total"}
HOLD_SORTS = {"created": "h.created_at", "updated": "h.updated_at", "tool": "LOWER(t.name)"}

AVAILABLE_EXPR = "(copies_total - copies_on_loan - copies_in_repair - copies_reserved)"

# Alternative concurrency design: one process-wide writer lock cooperates with
# SQLite's own locking, so every command is serialised before it starts writing.
_WRITE_LOCK = threading.RLock()


class ApiError(Exception):
    """An expected failure with a stable machine code and a safe public message."""

    def __init__(self, status: int, code: str, message: str, *, fields: list[dict] | None = None,
                 details: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields
        self.details = details

    def to_dict(self) -> dict:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.fields:
            error["fields"] = self.fields
        if self.details:
            error["details"] = self.details
        return {"error": error}


def validation_field(field: str, message: str) -> ApiError:
    return ApiError(422, "VALIDATION_ERROR", "The request is not valid.", fields=[{"field": field, "message": message}])


def authenticate(token: str) -> dict | None:
    conn = db.connect()
    try:
        row = conn.execute("SELECT id, name, role FROM users WHERE token = ?", (token,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_members(user: dict) -> dict:
    if user["role"] != "staff":
        raise ApiError(403, "FORBIDDEN", "Only library staff can list members.")
    conn = db.connect()
    try:
        rows = conn.execute("SELECT id, name FROM users WHERE role = 'member' ORDER BY name ASC, id ASC").fetchall()
    finally:
        conn.close()
    return {"items": [{"id": r["id"], "name": r["name"]} for r in rows]}


def _tool(row: sqlite3.Row | dict) -> dict:
    d = dict(row)
    available = int(d["copies_total"]) - int(d["copies_on_loan"]) - int(d["copies_in_repair"]) - int(d["copies_reserved"])
    return {
        "id": d["id"], "name": d["name"], "category": d["category"],
        "copies_total": d["copies_total"], "copies_on_loan": d["copies_on_loan"],
        "copies_in_repair": d["copies_in_repair"], "copies_reserved": d["copies_reserved"],
        "copies_available": available, "status": d["status"],
    }


def _hold(row: sqlite3.Row | dict) -> dict:
    d = dict(row)
    keys = ("id", "member_id", "member_name", "tool_id", "tool_name", "quantity", "state", "note", "version",
            "created_at", "updated_at", "approved_by", "approved_at", "issued_at", "returned_at",
            "returned_condition", "cancelled_by", "cancelled_at")
    return {k: d.get(k) for k in keys}


def _fetch_tool(conn: sqlite3.Connection, tool_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM tools WHERE id = ?", (tool_id,)).fetchone()
    return _tool(row) if row else None


def _fetch_hold(conn: sqlite3.Connection, hold_id: str) -> dict | None:
    row = conn.execute(
        "SELECT h.*, u.name AS member_name, t.name AS tool_name FROM holds h "
        "JOIN users u ON u.id = h.member_id JOIN tools t ON t.id = h.tool_id WHERE h.id = ?",
        (hold_id,),
    ).fetchone()
    return _hold(row) if row else None


@contextmanager
def _tx(immediate: bool = False) -> Iterator[sqlite3.Connection]:
    conn = db.connect()
    locked = False
    began = False
    try:
        if immediate:
            _WRITE_LOCK.acquire()
            locked = True
            conn.execute("BEGIN")
            began = True
        yield conn
        if began:
            conn.execute("COMMIT")
    except BaseException:
        if began:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        raise
    finally:
        if locked:
            _WRITE_LOCK.release()
        conn.close()


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _fingerprint(scope: str, payload: Any) -> str:
    return hashlib.sha256((scope + "\n" + _canonical(payload)).encode("utf-8")).hexdigest()


def _lookup_idempotent(conn: sqlite3.Connection, actor_id: str, scope: str, key: str,
                       fingerprint: str) -> tuple[dict, int] | None:
    row = conn.execute(
        "SELECT request_hash, status_code, response_json FROM idempotency "
        "WHERE actor_id = ? AND scope = ? AND key = ?",
        (actor_id, scope, key),
    ).fetchone()
    if row is None:
        return None
    if row["request_hash"] != fingerprint:
        raise ApiError(409, "IDEMPOTENCY_MISMATCH",
                       "This Idempotency-Key was already used for a different request.", details={"key": key})
    return json.loads(row["response_json"]), int(row["status_code"])


def _store_idempotent(conn: sqlite3.Connection, actor_id: str, scope: str, key: str, fingerprint: str,
                      status_code: int, body: dict) -> None:
    conn.execute(
        "INSERT INTO idempotency(actor_id, scope, key, request_hash, status_code, response_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (actor_id, scope, key, fingerprint, status_code, _canonical(body), db.utcnow()),
    )


def _require_idempotency_key(key: str | None) -> str:
    if key is None or key == "":
        raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED", "This command requires an Idempotency-Key header.")
    if not IDEMPOTENCY_KEY_RE.match(key):
        raise ApiError(400, "INVALID_IDEMPOTENCY_KEY",
                       "Idempotency-Key must be 8 to 80 characters of letters, digits, '.', '_', ':' or '-'.")
    return key


def _normalise_note(note: Any) -> str:
    text = "" if note is None else str(note).strip()
    if len(text) > NOTE_MAX_LEN:
        raise validation_field("note", f"note must be at most {NOTE_MAX_LEN} characters after trimming.")
    return text


def _version_conflict(hold: dict) -> ApiError:
    return ApiError(409, "VERSION_CONFLICT", "This hold was changed by someone else. Refresh and try again.",
                    details={"current_version": hold["version"], "current_state": hold["state"]})


def _invalid_transition(hold: dict, action: str) -> ApiError:
    return ApiError(409, "INVALID_TRANSITION", f"This hold cannot be {action}d from its current state.",
                    details={"from": hold["state"], "action": action})


def _check_version(hold: dict, expected_version: Any) -> None:
    if hold["version"] != expected_version:
        raise _version_conflict(hold)


# --------------------------------------------------------------------------- queries


def list_tools(*, search: str | None = None, category: str | None = None, status: str | None = None,
               available: bool | None = None, sort: str = "name", order: str = "asc",
               page: int = 1, page_size: int = 8) -> dict:
    if category is not None and category not in CATEGORIES:
        raise validation_field("category", "Choose one of the listed categories.")
    if status is not None and status not in TOOL_STATUSES:
        raise validation_field("status", "status must be 'active' or 'retired'.")
    if sort not in TOOL_SORTS:
        raise validation_field("sort", "sort must be one of: name, category, available, total.")
    if order not in ("asc", "desc"):
        raise validation_field("order", "order must be 'asc' or 'desc'.")

    term = search.strip().casefold() if search is not None else ""
    if len(term) > SEARCH_MAX_LEN:
        raise validation_field("search", f"search must be at most {SEARCH_MAX_LEN} characters.")

    conn = db.connect()
    try:
        items = [_tool(row) for row in conn.execute("SELECT * FROM tools").fetchall()]
    finally:
        conn.close()

    # Alternative: plain Python predicates (no SQL LIKE / ORDER BY interpolation).
    if term:
        items = [item for item in items if term in item["name"].casefold()]
    if category is not None:
        items = [item for item in items if item["category"] == category]
    if status is not None:
        items = [item for item in items if item["status"] == status]
    if available is not None:
        items = [item for item in items if (item["copies_available"] > 0) == available]

    def primary(item: dict):
        if sort == "name":
            return item["name"].casefold()
        if sort == "category":
            return item["category"].casefold()
        if sort == "available":
            return item["copies_available"]
        return item["copies_total"]

    items.sort(key=lambda item: item["id"])  # stable tie-breaker, always ascending
    items.sort(key=primary, reverse=(order == "desc"))
    total = len(items)
    begin = (page - 1) * page_size
    page_items = items[begin:begin + page_size]
    total_pages = (total + page_size - 1) // page_size
    return {
        "items": page_items, "page": page, "page_size": page_size, "total": total,
        "total_pages": total_pages, "has_next": page < total_pages, "has_prev": page > 1,
    }


def list_holds(user: dict, *, state: str | None = None, tool_id: str | None = None,
               member_id: str | None = None, sort: str = "created", order: str = "desc",
               page: int = 1, page_size: int = 10) -> dict:
    if state is not None and state not in HOLD_STATES:
        raise validation_field("state", "state is not a known hold state.")
    if sort not in HOLD_SORTS:
        raise validation_field("sort", "sort must be one of: created, updated, tool.")
    if order not in ("asc", "desc"):
        raise validation_field("order", "order must be 'asc' or 'desc'.")

    if user["role"] == "member":
        if member_id is not None and member_id != user["id"]:
            raise ApiError(403, "FORBIDDEN", "Members may only see their own holds.")
        member_id = user["id"]

    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT h.*, u.name AS member_name, t.name AS tool_name FROM holds h "
            "JOIN users u ON u.id = h.member_id JOIN tools t ON t.id = h.tool_id"
        ).fetchall()
    finally:
        conn.close()
    items = [_hold(row) for row in rows]
    if state is not None:
        items = [item for item in items if item["state"] == state]
    if tool_id is not None:
        items = [item for item in items if item["tool_id"] == tool_id]
    if member_id is not None:
        items = [item for item in items if item["member_id"] == member_id]

    def primary(item: dict):
        if sort == "created":
            return item["created_at"]
        if sort == "updated":
            return item["updated_at"]
        return item["tool_name"].casefold()

    items.sort(key=lambda item: item["id"])
    items.sort(key=primary, reverse=(order == "desc"))
    total = len(items)
    begin = (page - 1) * page_size
    page_items = items[begin:begin + page_size]
    total_pages = (total + page_size - 1) // page_size
    return {
        "items": page_items, "page": page, "page_size": page_size, "total": total,
        "total_pages": total_pages, "has_next": page < total_pages, "has_prev": page > 1,
    }


# -------------------------------------------------------------------------- commands


def create_hold(user: dict, data: dict, idem_key: str | None) -> tuple[dict, int, bool]:
    key = _require_idempotency_key(idem_key)
    tool_id = data["tool_id"]
    quantity = data["quantity"]
    note = _normalise_note(data.get("note"))
    wanted_member = data.get("member_id")

    if user["role"] == "member":
        if wanted_member is not None and wanted_member != user["id"]:
            raise ApiError(403, "FORBIDDEN", "Members may only request holds for themselves.")
        member_id = user["id"]
    else:
        if not wanted_member:
            raise validation_field("member_id", "Staff must choose a member for the hold.")
        member_id = wanted_member

    scope = "POST /api/holds"
    fingerprint = _fingerprint(scope, {"member_id": member_id, "tool_id": tool_id, "quantity": quantity, "note": note})

    with _tx(immediate=True) as conn:
        replay = _lookup_idempotent(conn, user["id"], scope, key, fingerprint)
        if replay is not None:
            body, status = replay
            return body, status, True

        member = conn.execute("SELECT id FROM users WHERE id = ? AND role = 'member'", (member_id,)).fetchone()
        if member is None:
            raise ApiError(404, "MEMBER_NOT_FOUND", "No member exists with that id.")
        tool = _fetch_tool(conn, tool_id)
        if tool is None:
            raise ApiError(404, "TOOL_NOT_FOUND", "No tool exists with that id.")
        if tool["status"] != "active":
            raise ApiError(409, "TOOL_RETIRED", "This tool is retired and cannot be requested.")
        if quantity > tool["copies_total"]:
            raise validation_field("quantity", "A hold cannot exceed the total copies held for this tool.")

        existing = conn.execute(
            "SELECT id FROM holds WHERE member_id = ? AND tool_id = ? AND state IN ('requested', 'approved', 'issued')",
            (member_id, tool_id),
        ).fetchone()
        if existing is not None:
            raise ApiError(409, "ALREADY_ACTIVE", "This member already has an open hold for that tool.",
                           details={"hold_id": existing["id"]})

        conn.execute("UPDATE counters SET value = value + 1 WHERE name = 'hold_seq'")
        seq = int(conn.execute("SELECT value FROM counters WHERE name = 'hold_seq'").fetchone()[0])
        hold_id = f"H-{seq}"
        now = db.utcnow()
        conn.execute(
            "INSERT INTO holds(id, member_id, tool_id, quantity, state, note, version, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'requested', ?, 1, ?, ?)",
            (hold_id, member_id, tool_id, quantity, note, now, now),
        )
        body = {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, tool_id)}
        _store_idempotent(conn, user["id"], scope, key, fingerprint, 201, body)
        return body, 201, False


def approve_hold(user: dict, hold_id: str, data: dict) -> dict:
    if user["role"] != "staff":
        raise ApiError(403, "FORBIDDEN", "Only library staff can approve holds.")
    expected = data["expected_version"]

    with _tx(immediate=True) as conn:
        hold = _fetch_hold(conn, hold_id)
        if hold is None:
            raise ApiError(404, "HOLD_NOT_FOUND", "No hold exists with that id.")
        _check_version(hold, expected)
        if hold["state"] != "requested":
            raise _invalid_transition(hold, "approve")
        tool = _fetch_tool(conn, hold["tool_id"])
        if tool["status"] != "active":
            raise ApiError(409, "TOOL_RETIRED", "This tool is retired and cannot be approved.")
        if tool["copies_available"] < hold["quantity"]:
            raise ApiError(409, "INSUFFICIENT_COPIES", "There are not enough free copies to approve this hold.",
                           details={"available": tool["copies_available"], "requested": hold["quantity"]})
        now = db.utcnow()
        changed = conn.execute(
            "UPDATE holds SET state = 'approved', version = version + 1, approved_by = ?, approved_at = ?, "
            "updated_at = ? WHERE id = ? AND version = ? AND state = 'requested'",
            (user["id"], now, now, hold_id, expected),
        )
        if changed.rowcount != 1:
            raise _version_conflict(_fetch_hold(conn, hold_id))
        conn.execute("UPDATE tools SET copies_reserved = copies_reserved + ? WHERE id = ?",
                     (hold["quantity"], hold["tool_id"]))
        return {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, hold["tool_id"])}


def issue_hold(user: dict, hold_id: str, data: dict, idem_key: str | None) -> tuple[dict, int, bool]:
    if user["role"] != "staff":
        raise ApiError(403, "FORBIDDEN", "Only library staff can issue holds.")
    key = _require_idempotency_key(idem_key)
    expected = data["expected_version"]
    scope = f"POST /api/holds/{hold_id}/issue"
    fingerprint = _fingerprint(scope, {"expected_version": expected})

    with _tx(immediate=True) as conn:
        replay = _lookup_idempotent(conn, user["id"], scope, key, fingerprint)
        if replay is not None:
            body, status = replay
            return body, status, True

        hold = _fetch_hold(conn, hold_id)
        if hold is None:
            raise ApiError(404, "HOLD_NOT_FOUND", "No hold exists with that id.")
        _check_version(hold, expected)
        if hold["state"] != "approved":
            raise _invalid_transition(hold, "issue")
        tool = _fetch_tool(conn, hold["tool_id"])
        now = db.utcnow()
        changed = conn.execute(
            "UPDATE holds SET state = 'issued', version = version + 1, issued_at = ?, updated_at = ? "
            "WHERE id = ? AND version = ? AND state = 'approved'",
            (now, now, hold_id, expected),
        )
        if changed.rowcount != 1:
            raise _version_conflict(_fetch_hold(conn, hold_id))
        moved = conn.execute(
            "UPDATE tools SET copies_reserved = copies_reserved - ?, copies_on_loan = copies_on_loan + ? "
            "WHERE id = ? AND copies_reserved >= ?",
            (hold["quantity"], hold["quantity"], hold["tool_id"], hold["quantity"]),
        )
        if moved.rowcount != 1:
            raise ApiError(409, "RESERVATION_BROKEN", "The reservation for this hold is no longer intact.")
        body = {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, hold["tool_id"])}
        _store_idempotent(conn, user["id"], scope, key, fingerprint, 200, body)
        return body, 200, False


def return_hold(user: dict, hold_id: str, data: dict) -> dict:
    if user["role"] != "staff":
        raise ApiError(403, "FORBIDDEN", "Only library staff can record returns.")
    expected = data["expected_version"]
    condition = data["condition"]

    with _tx(immediate=True) as conn:
        hold = _fetch_hold(conn, hold_id)
        if hold is None:
            raise ApiError(404, "HOLD_NOT_FOUND", "No hold exists with that id.")
        _check_version(hold, expected)
        if hold["state"] != "issued":
            raise _invalid_transition(hold, "return")
        now = db.utcnow()
        changed = conn.execute(
            "UPDATE holds SET state = 'returned', version = version + 1, returned_at = ?, "
            "returned_condition = ?, updated_at = ? WHERE id = ? AND version = ? AND state = 'issued'",
            (now, condition, now, hold_id, expected),
        )
        if changed.rowcount != 1:
            raise _version_conflict(_fetch_hold(conn, hold_id))
        repair = hold["quantity"] if condition == "damaged" else 0
        moved = conn.execute(
            "UPDATE tools SET copies_on_loan = copies_on_loan - ?, copies_in_repair = copies_in_repair + ? "
            "WHERE id = ? AND copies_on_loan >= ?",
            (hold["quantity"], repair, hold["tool_id"], hold["quantity"]),
        )
        if moved.rowcount != 1:
            raise ApiError(409, "LOAN_COUNTER_BROKEN", "The loan counter for this tool is no longer intact.")
        return {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, hold["tool_id"])}


def cancel_hold(user: dict, hold_id: str, data: dict) -> dict:
    expected = data["expected_version"]

    with _tx(immediate=True) as conn:
        hold = _fetch_hold(conn, hold_id)
        if hold is None:
            raise ApiError(404, "HOLD_NOT_FOUND", "No hold exists with that id.")
        if user["role"] == "member" and hold["member_id"] != user["id"]:
            raise ApiError(403, "FORBIDDEN", "Members may only cancel their own holds.")
        _check_version(hold, expected)
        if hold["state"] not in ("requested", "approved"):
            raise _invalid_transition(hold, "cancel")
        now = db.utcnow()
        changed = conn.execute(
            "UPDATE holds SET state = 'cancelled', version = version + 1, cancelled_by = ?, cancelled_at = ?, "
            "updated_at = ? WHERE id = ? AND version = ? AND state IN ('requested', 'approved')",
            (user["id"], now, now, hold_id, expected),
        )
        if changed.rowcount != 1:
            raise _version_conflict(_fetch_hold(conn, hold_id))
        if hold["state"] == "approved":
            back = conn.execute(
                "UPDATE tools SET copies_reserved = copies_reserved - ? WHERE id = ? AND copies_reserved >= ?",
                (hold["quantity"], hold["tool_id"], hold["quantity"]),
            )
            if back.rowcount != 1:
                raise ApiError(409, "RESERVATION_BROKEN", "The reservation for this hold is no longer intact.")
        return {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, hold["tool_id"])}
