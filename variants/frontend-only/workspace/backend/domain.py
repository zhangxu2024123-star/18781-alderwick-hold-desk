"""Domain rules for the Alderwick Hold Desk — first integration draft.

This draft grew out of the paper ledger and gets the happy path right.  It has
not yet been hardened for two desks working at once, retries, or partial input.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from . import db
from .db import CATEGORIES, HOLD_STATES, TOOL_STATUSES


class ApiError(Exception):
    """An expected failure with a machine code and a safe public message."""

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


# --------------------------------------------------------------------------- queries


def list_tools(*, search: str | None = None, category: str | None = None, status: str | None = None,
               available: bool | None = None, sort: str = "name", order: str = "asc",
               page: int = 1, page_size: int = 8) -> dict:
    where = ["1 = 1"]
    params: list[Any] = []
    if search:
        where.append("name LIKE ?")
        params.append(f"%{search}%")
    if category:
        where.append("category = ?")
        params.append(category)
    if status:
        where.append("status = ?")
        params.append(status)

    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT * FROM tools WHERE " + " AND ".join(where)
            + f" ORDER BY {sort} {order} LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
        items = [_tool(r) for r in rows]
        total = len(items)
        if available is not None:
            items = [item for item in items if (item["copies_available"] > 0) == bool(available)]
        total_pages = (total + page_size - 1) // page_size
        return {
            "items": items, "page": page, "page_size": page_size, "total": total,
            "total_pages": total_pages, "has_next": page < total_pages, "has_prev": page > 1,
        }
    finally:
        conn.close()


def list_holds(user: dict, *, state: str | None = None, tool_id: str | None = None,
               member_id: str | None = None, sort: str = "created", order: str = "desc",
               page: int = 1, page_size: int = 10) -> dict:
    # First draft: the queue shows the newest holds first and ignores sort/order.
    where = ["1 = 1"]
    params: list[Any] = []
    if state:
        where.append("h.state = ?")
        params.append(state)
    if tool_id:
        where.append("h.tool_id = ?")
        params.append(tool_id)
    if member_id:
        where.append("h.member_id = ?")
        params.append(member_id)

    conn = db.connect()
    try:
        total = int(conn.execute(
            f"SELECT COUNT(*) FROM holds h JOIN users u ON u.id = h.member_id "
            f"JOIN tools t ON t.id = h.tool_id WHERE {' AND '.join(where)}", params).fetchone()[0])
        rows = conn.execute(
            "SELECT h.*, u.name AS member_name, t.name AS tool_name FROM holds h "
            "JOIN users u ON u.id = h.member_id JOIN tools t ON t.id = h.tool_id "
            f"WHERE {' AND '.join(where)} ORDER BY h.created_at DESC, h.id ASC LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
    finally:
        conn.close()
    total_pages = (total + page_size - 1) // page_size
    return {
        "items": [_hold(r) for r in rows], "page": page, "page_size": page_size, "total": total,
        "total_pages": total_pages, "has_next": page < total_pages, "has_prev": page > 1,
    }


# -------------------------------------------------------------------------- commands


def create_hold(user: dict, data: dict, idem_key: str | None) -> tuple[dict, int, bool]:
    # TODO: idempotency is not wired in yet; the UI sends the header already.
    tool_id = data["tool_id"]
    quantity = data["quantity"]
    note = (data.get("note") or "").strip()
    member_id = data.get("member_id") or user["id"]

    conn = db.connect()
    try:
        tool = _fetch_tool(conn, tool_id)
        if tool is None:
            raise ApiError(404, "TOOL_NOT_FOUND", "No tool exists with that id.")

        conn.execute("UPDATE counters SET value = value + 1 WHERE name = 'hold_seq'")
        seq = int(conn.execute("SELECT value FROM counters WHERE name = 'hold_seq'").fetchone()[0])
        hold_id = f"H-{seq}"
        now = db.utcnow()
        conn.execute(
            "INSERT INTO holds(id, member_id, tool_id, quantity, state, note, version, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'requested', ?, 1, ?, ?)",
            (hold_id, member_id, tool_id, quantity, note, now, now),
        )
        return {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, tool_id)}, 201, False
    finally:
        conn.close()


def approve_hold(user: dict, hold_id: str, data: dict) -> dict:
    conn = db.connect()
    try:
        hold = _fetch_hold(conn, hold_id)
        if hold is None:
            raise ApiError(404, "HOLD_NOT_FOUND", "No hold exists with that id.")
        tool = _fetch_tool(conn, hold["tool_id"])
        # Rough capacity guard from the paper ledger: counts loans and repairs, forgets reservations.
        if tool["copies_total"] - tool["copies_on_loan"] - tool["copies_in_repair"] < hold["quantity"]:
            raise ApiError(409, "INSUFFICIENT_COPIES", "There are not enough free copies to approve this hold.",
                           details={"available": tool["copies_available"], "requested": hold["quantity"]})
        now = db.utcnow()
        conn.execute(
            "UPDATE holds SET state = 'approved', approved_by = ?, approved_at = ?, updated_at = ? WHERE id = ?",
            (user["id"], now, now, hold_id),
        )
        conn.execute("UPDATE tools SET copies_reserved = copies_reserved + ? WHERE id = ?",
                     (hold["quantity"], hold["tool_id"]))
        return {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, hold["tool_id"])}
    finally:
        conn.close()


def issue_hold(user: dict, hold_id: str, data: dict, idem_key: str | None) -> tuple[dict, int, bool]:
    conn = db.connect()
    try:
        hold = _fetch_hold(conn, hold_id)
        if hold is None:
            raise ApiError(404, "HOLD_NOT_FOUND", "No hold exists with that id.")
        now = db.utcnow()
        conn.execute(
            "UPDATE holds SET state = 'issued', issued_at = ?, updated_at = ? WHERE id = ?",
            (now, now, hold_id),
        )
        conn.execute(
            "UPDATE tools SET copies_reserved = copies_reserved - ?, copies_on_loan = copies_on_loan + ? WHERE id = ?",
            (hold["quantity"], hold["quantity"], hold["tool_id"]),
        )
        return {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, hold["tool_id"])}, 200, False
    finally:
        conn.close()


def return_hold(user: dict, hold_id: str, data: dict) -> dict:
    conn = db.connect()
    try:
        hold = _fetch_hold(conn, hold_id)
        if hold is None:
            raise ApiError(404, "HOLD_NOT_FOUND", "No hold exists with that id.")
        now = db.utcnow()
        conn.execute(
            "UPDATE holds SET state = 'returned', returned_at = ?, returned_condition = 'good', updated_at = ? "
            "WHERE id = ?",
            (now, now, hold_id),
        )
        conn.execute("UPDATE tools SET copies_on_loan = copies_on_loan - ? WHERE id = ?",
                     (hold["quantity"], hold["tool_id"]))
        return {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, hold["tool_id"])}
    finally:
        conn.close()


def cancel_hold(user: dict, hold_id: str, data: dict) -> dict:
    conn = db.connect()
    try:
        hold = _fetch_hold(conn, hold_id)
        if hold is None:
            raise ApiError(404, "HOLD_NOT_FOUND", "No hold exists with that id.")
        now = db.utcnow()
        conn.execute(
            "UPDATE holds SET state = 'cancelled', cancelled_by = ?, cancelled_at = ?, updated_at = ? WHERE id = ?",
            (user["id"], now, now, hold_id),
        )
        conn.execute("UPDATE tools SET copies_reserved = copies_reserved - ? WHERE id = ?",
                     (hold["quantity"], hold["tool_id"]))
        return {"hold": _fetch_hold(conn, hold_id), "tool": _fetch_tool(conn, hold["tool_id"])}
    finally:
        conn.close()
