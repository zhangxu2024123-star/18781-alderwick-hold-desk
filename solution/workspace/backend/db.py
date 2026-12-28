"""SQLite storage for Alderwick Tool Library — Hold Desk.

A single small SQLite database backs the demo desk.  Every request opens its own
connection, so the concurrency rules live in the service layer.  The seed data is
entirely fictional and uses obvious demo access tokens.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "alderwick.sqlite3"

CATEGORIES = ["Power tools", "Automotive", "Home", "Garden", "Workshop", "Measuring"]
TOOL_STATUSES = ["active", "retired"]
HOLD_STATES = ["requested", "approved", "issued", "returned", "cancelled"]
ACTIVE_STATES = ("requested", "approved", "issued")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id    TEXT PRIMARY KEY,
    name  TEXT NOT NULL,
    role  TEXT NOT NULL CHECK (role IN ('staff', 'member')),
    token TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS tools (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    category          TEXT NOT NULL,
    copies_total      INTEGER NOT NULL CHECK (copies_total >= 0),
    copies_on_loan    INTEGER NOT NULL DEFAULT 0 CHECK (copies_on_loan >= 0),
    copies_in_repair  INTEGER NOT NULL DEFAULT 0 CHECK (copies_in_repair >= 0),
    copies_reserved   INTEGER NOT NULL DEFAULT 0 CHECK (copies_reserved >= 0),
    status            TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired')),
    CHECK (copies_on_loan + copies_in_repair + copies_reserved <= copies_total)
);

CREATE TABLE IF NOT EXISTS holds (
    id                 TEXT PRIMARY KEY,
    member_id          TEXT NOT NULL REFERENCES users(id),
    tool_id            TEXT NOT NULL REFERENCES tools(id),
    quantity           INTEGER NOT NULL CHECK (quantity >= 1),
    state              TEXT NOT NULL CHECK (state IN ('requested', 'approved', 'issued', 'returned', 'cancelled')),
    note               TEXT NOT NULL DEFAULT '',
    version            INTEGER NOT NULL DEFAULT 1,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    approved_by        TEXT,
    approved_at        TEXT,
    issued_at          TEXT,
    returned_at        TEXT,
    returned_condition TEXT,
    cancelled_by       TEXT,
    cancelled_at       TEXT
);

CREATE INDEX IF NOT EXISTS ix_holds_member ON holds(member_id);
CREATE INDEX IF NOT EXISTS ix_holds_tool ON holds(tool_id);

-- At most one open hold per member and tool. Closed rows do not block a new hold.
CREATE UNIQUE INDEX IF NOT EXISTS uq_holds_one_active
    ON holds(member_id, tool_id)
    WHERE state IN ('requested', 'approved', 'issued');

CREATE TABLE IF NOT EXISTS idempotency (
    actor_id      TEXT NOT NULL,
    scope         TEXT NOT NULL,
    key           TEXT NOT NULL,
    request_hash  TEXT NOT NULL,
    status_code   INTEGER NOT NULL,
    response_json TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (actor_id, scope, key)
);

CREATE TABLE IF NOT EXISTS counters (
    name  TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
"""

USERS = [
    ("U-STAFF-1", "Mira Solano", "staff", "alder-demo-staff-mira"),
    ("U-STAFF-2", "Tomas Wren", "staff", "alder-demo-staff-tomas"),
    ("U-MEM-1", "Jonas Vale", "member", "alder-demo-member-jonas"),
    ("U-MEM-2", "Petra Nwosu", "member", "alder-demo-member-petra"),
    ("U-MEM-3", "Idris Halloway", "member", "alder-demo-member-idris"),
]

# id, name, category, total, on_loan, in_repair, reserved, status
TOOLS = [
    ("TL-001", "Cordless drill kit", "Power tools", 4, 1, 0, 1, "active"),
    ("TL-002", "Random orbital sander", "Power tools", 3, 0, 1, 0, "active"),
    ("TL-003", "Floor jack (2 tonne)", "Automotive", 2, 0, 0, 1, "active"),
    ("TL-004", "Torque wrench set", "Automotive", 3, 1, 0, 0, "active"),
    ("TL-005", "Wallpaper steamer", "Home", 2, 0, 0, 1, "active"),
    ("TL-006", "Manual tile cutter", "Home", 2, 0, 0, 0, "active"),
    ("TL-007", "Lawn aerator", "Garden", 2, 0, 0, 0, "active"),
    ("TL-008", "Pressure washer", "Garden", 1, 0, 0, 0, "active"),
    ("TL-009", "Drywall lift", "Home", 1, 1, 0, 0, "active"),
    ("TL-010", "Rotary belt seamer", "Workshop", 3, 0, 0, 0, "retired"),
    ("TL-011", "Laser distance meter", "Measuring", 4, 0, 0, 0, "active"),
    ("TL-012", "Bench grinder", "Workshop", 2, 0, 0, 0, "active"),
    ("TL-013", "Reciprocating saw", "Power tools", 2, 0, 0, 0, "active"),
    ("TL-014", "Pipe cutter", "Automotive", 2, 0, 0, 0, "active"),
]

# Hold rows.  Version starts at 1 on creation and increments by one per accepted
# command, so the seeded versions match the state each hold reached.
HOLDS = [
    dict(id="H-1001", member_id="U-MEM-1", tool_id="TL-001", quantity=1, state="approved", version=2,
         note="Shelf pins for the workshop", created_at="2026-12-20T09:10:00Z", updated_at="2026-12-20T11:30:00Z",
         approved_by="U-STAFF-1", approved_at="2026-12-20T11:30:00Z"),
    dict(id="H-1002", member_id="U-MEM-2", tool_id="TL-004", quantity=1, state="issued", version=3,
         note="Brake job on the estate", created_at="2026-12-20T10:05:00Z", updated_at="2026-12-21T08:20:00Z",
         approved_by="U-STAFF-1", approved_at="2026-12-20T16:40:00Z", issued_at="2026-12-21T08:20:00Z"),
    dict(id="H-1003", member_id="U-MEM-3", tool_id="TL-002", quantity=1, state="requested", version=1,
         note="Decking refresh", created_at="2026-12-21T08:45:00Z", updated_at="2026-12-21T08:45:00Z"),
    dict(id="H-1004", member_id="U-MEM-1", tool_id="TL-001", quantity=1, state="returned", version=4,
         note="Old drill, returned cleaned", created_at="2026-12-18T11:10:00Z", updated_at="2026-12-19T17:05:00Z",
         approved_by="U-STAFF-2", approved_at="2026-12-18T12:00:00Z", issued_at="2026-12-19T09:05:00Z",
         returned_at="2026-12-19T17:05:00Z", returned_condition="good"),
    dict(id="H-1005", member_id="U-MEM-2", tool_id="TL-006", quantity=1, state="requested", version=1,
         note="Bathroom tile job", created_at="2026-12-21T09:30:00Z", updated_at="2026-12-21T09:30:00Z"),
    dict(id="H-1006", member_id="U-MEM-1", tool_id="TL-005", quantity=1, state="cancelled", version=2,
         note="Changed weekend plans", created_at="2026-12-19T12:00:00Z", updated_at="2026-12-19T13:15:00Z",
         cancelled_by="U-MEM-1", cancelled_at="2026-12-19T13:15:00Z"),
    dict(id="H-1007", member_id="U-MEM-2", tool_id="TL-003", quantity=1, state="approved", version=2,
         note="Gearbox swap", created_at="2026-12-21T10:15:00Z", updated_at="2026-12-21T14:00:00Z",
         approved_by="U-STAFF-2", approved_at="2026-12-21T14:00:00Z"),
    dict(id="H-1008", member_id="U-MEM-3", tool_id="TL-011", quantity=1, state="requested", version=1,
         note="Loft survey", created_at="2026-12-22T08:05:00Z", updated_at="2026-12-22T08:05:00Z"),
    dict(id="H-1009", member_id="U-MEM-3", tool_id="TL-005", quantity=1, state="approved", version=2,
         note="Furniture restoration", created_at="2026-12-22T09:40:00Z", updated_at="2026-12-22T10:25:00Z",
         approved_by="U-STAFF-1", approved_at="2026-12-22T10:25:00Z"),
    dict(id="H-1010", member_id="U-MEM-1", tool_id="TL-001", quantity=1, state="returned", version=4,
         note="First job, spare bits returned", created_at="2026-12-18T14:25:00Z", updated_at="2026-12-18T18:10:00Z",
         approved_by="U-STAFF-1", approved_at="2026-12-18T15:00:00Z", issued_at="2026-12-18T15:50:00Z",
         returned_at="2026-12-18T18:10:00Z", returned_condition="good"),
]


def utcnow() -> str:
    """ISO-8601 UTC with a trailing Z (second precision keeps sorting simple)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def db_path() -> Path:
    return Path(os.environ.get("ALDER_DB_PATH") or DEFAULT_DB)


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or db_path()), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def _seed(conn: sqlite3.Connection) -> None:
    conn.executemany("INSERT INTO users(id, name, role, token) VALUES (?, ?, ?, ?)", USERS)
    conn.executemany(
        "INSERT INTO tools(id, name, category, copies_total, copies_on_loan, copies_in_repair, copies_reserved, status)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        TOOLS,
    )
    hold_cols = ["id", "member_id", "tool_id", "quantity", "state", "version", "note", "created_at", "updated_at",
                 "approved_by", "approved_at", "issued_at", "returned_at", "returned_condition", "cancelled_by",
                 "cancelled_at"]
    for h in HOLDS:
        row = {c: h.get(c) for c in hold_cols}
        conn.execute(
            "INSERT INTO holds(" + ", ".join(hold_cols) + ") VALUES (" + ", ".join("?" for _ in hold_cols) + ")",
            [row[c] for c in hold_cols],
        )
    conn.execute("INSERT INTO counters(name, value) VALUES ('hold_seq', 1010)")


def init_db(path: Path | str | None = None) -> None:
    """Create the schema and seed an empty database. Idempotent."""
    p = Path(path or db_path())
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=15.0, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        empty = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        if empty:
            conn.execute("BEGIN IMMEDIATE")
            try:
                _seed(conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
    finally:
        conn.close()


def reset_db(path: Path | str | None = None) -> None:
    """Delete and rebuild the database (used by local smoke tests only)."""
    p = Path(path or db_path())
    for suffix in ("", "-wal", "-shm"):
        try:
            Path(str(p) + suffix).unlink()
        except FileNotFoundError:
            pass
    init_db(p)
