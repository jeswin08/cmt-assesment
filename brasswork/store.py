"""Staff decisions. Kept in their own SQLite file, apart from the drafts.

The table is append-only: a changed decision is a NEW row, so the history is
never lost. The latest row for an application is its current decision. The
program never writes to drafts.jsonl; the draft and the decision cannot mix.
"""
import csv
import io
import sqlite3
from datetime import datetime, timezone

DECISIONS = {"book_induction": "Book an induction",
             "more_info": "Ask for more information",
             "decline": "Decline"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('book_induction','more_info','decline')),
    reason TEXT NOT NULL DEFAULT '',
    staff TEXT NOT NULL,
    decided_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dec_app ON decisions(application_id);
CREATE TRIGGER IF NOT EXISTS decisions_no_update BEFORE UPDATE ON decisions
BEGIN SELECT RAISE(ABORT, 'decisions are append-only'); END;
CREATE TRIGGER IF NOT EXISTS decisions_no_delete BEFORE DELETE ON decisions
BEGIN SELECT RAISE(ABORT, 'decisions are append-only'); END;
"""


class DecisionError(ValueError):
    pass


class Store:
    def __init__(self, path):
        self.path = path
        with self._conn() as c:
            c.executescript(_SCHEMA)

    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, application_id, decision, reason, staff):
        if decision not in DECISIONS:
            raise DecisionError("unknown decision")
        reason, staff = (reason or "").strip(), (staff or "").strip()
        if not staff:
            raise DecisionError("staff name is required")
        if decision == "decline" and not reason:
            raise DecisionError("a reason is required when declining")
        if len(reason) > 2000 or len(staff) > 100:
            raise DecisionError("reason or staff name is too long")
        with self._conn() as c:
            c.execute("INSERT INTO decisions (application_id, decision, reason, staff, decided_at) VALUES (?,?,?,?,?)",
                      (application_id, decision, reason, staff, datetime.now(timezone.utc).isoformat(timespec="seconds")))

    def history(self, application_id):
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM decisions WHERE application_id=? ORDER BY id DESC", (application_id,))]

    def current(self):
        """{application_id: latest decision row}"""
        with self._conn() as c:
            rows = c.execute("SELECT * FROM decisions ORDER BY id").fetchall()
        return {r["application_id"]: dict(r) for r in rows}

    def export_csv(self, include_history=False):
        with self._conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM decisions ORDER BY id")]
        latest = {r["application_id"]: r["id"] for r in rows}
        if not include_history:
            rows = [r for r in rows if latest[r["application_id"]] == r["id"]]
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["application_id", "decision", "reason", "staff", "decided_at", "is_current"])
        for r in rows:
            w.writerow([_safe(r["application_id"]), r["decision"], _safe(r["reason"]), _safe(r["staff"]),
                        r["decided_at"], "yes" if latest[r["application_id"]] == r["id"] else "no"])
        return buf.getvalue()


def _safe(value):
    """Stop spreadsheet programs from running text such as =HYPERLINK(...)."""
    value = str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value
