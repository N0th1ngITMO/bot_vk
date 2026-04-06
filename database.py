import sqlite3
import json
from datetime import datetime
from config import DB_PATH


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id    TEXT PRIMARY KEY,
                first_name TEXT,
                last_name  TEXT,
                gender     TEXT,
                department TEXT,
                groups     TEXT DEFAULT '[]',
                synced_at  DATETIME
            );

            CREATE TABLE IF NOT EXISTS broadcasts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                template     TEXT NOT NULL,
                segment      TEXT NOT NULL DEFAULT '{"type":"all"}',
                status       TEXT NOT NULL DEFAULT 'draft',
                scheduled_at DATETIME,
                recurrence   TEXT,
                created_by   TEXT,
                created_at   DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS broadcast_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                broadcast_id INTEGER NOT NULL REFERENCES broadcasts(id),
                user_id      TEXT NOT NULL,
                status       TEXT NOT NULL,
                responded    INTEGER NOT NULL DEFAULT 0,
                error_msg    TEXT,
                sent_at      DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        try:
            conn.execute("ALTER TABLE broadcasts ADD COLUMN recurrence TEXT")
        except Exception:
            pass


def upsert_user(user_id, first_name, last_name, gender, department, groups):
    with get_conn() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO users (user_id, first_name, last_name, gender, department, groups, synced_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (user_id, first_name, last_name, gender, department,
              json.dumps(groups, ensure_ascii=False),
              datetime.now().isoformat()))


def get_user(user_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return dict(row) if row else None


def get_users_by_segment(segment):
    seg = json.loads(segment) if isinstance(segment, str) else segment
    with get_conn() as conn:
        if seg["type"] == "all":
            rows = conn.execute("SELECT * FROM users").fetchall()
        elif seg["type"] == "department":
            rows = conn.execute(
                "SELECT * FROM users WHERE department = ?", (seg["value"],)
            ).fetchall()
        elif seg["type"] == "group":
            rows = conn.execute("SELECT * FROM users WHERE groups LIKE ?",
                                (f'%"{seg["value"]}"%',)).fetchall()
        else:
            rows = []
        return [dict(r) for r in rows]


def get_departments():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT department FROM users WHERE department IS NOT NULL AND department != ''"
        ).fetchall()
        return [r["department"] for r in rows]


def count_users():
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def create_broadcast(template, segment, created_by, scheduled_at=None, recurrence=None):
    seg_json = json.dumps(segment, ensure_ascii=False) if isinstance(segment, dict) else segment
    rec_json = json.dumps(recurrence, ensure_ascii=False) if isinstance(recurrence, dict) else recurrence
    if recurrence:
        status = "recurring"
    elif scheduled_at:
        status = "scheduled"
    else:
        status = "draft"
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO broadcasts (template, segment, status, scheduled_at, recurrence, created_by)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (template, seg_json, status, scheduled_at, rec_json, created_by))
        return cur.lastrowid


def get_broadcast(broadcast_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM broadcasts WHERE id = ?", (broadcast_id,)).fetchone()
        return dict(row) if row else None


def get_all_broadcasts():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM broadcasts ORDER BY created_at DESC LIMIT 20"
        ).fetchall()
        return [dict(r) for r in rows]


def get_scheduled_broadcasts():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM broadcasts WHERE status = 'scheduled'"
        ).fetchall()
        return [dict(r) for r in rows]


def get_recurring_broadcasts():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM broadcasts WHERE status = 'recurring'"
        ).fetchall()
        return [dict(r) for r in rows]


def update_broadcast_status(broadcast_id, status):
    with get_conn() as conn:
        conn.execute("UPDATE broadcasts SET status = ? WHERE id = ?", (status, broadcast_id))


def cancel_broadcast(broadcast_id):
    with get_conn() as conn:
        conn.execute(
            "UPDATE broadcasts SET status = 'cancelled' WHERE id = ? AND status IN ('draft','scheduled')",
            (broadcast_id,)
        )


def log_send(broadcast_id, user_id, status, error_msg=None):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO broadcast_log (broadcast_id, user_id, status, error_msg)
            VALUES (?, ?, ?, ?)
        """, (broadcast_id, user_id, status, error_msg))


def mark_responded(broadcast_id, user_id):
    with get_conn() as conn:
        conn.execute("""
            UPDATE broadcast_log SET responded = 1
            WHERE broadcast_id = ? AND user_id = ?
        """, (broadcast_id, user_id))


def get_broadcast_stats(broadcast_id):
    with get_conn() as conn:
        row = conn.execute("""
            SELECT
                COUNT(*)                              AS total,
                SUM(CASE WHEN status='sent'  THEN 1 ELSE 0 END) AS sent,
                SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors,
                SUM(responded)                        AS responded
            FROM broadcast_log
            WHERE broadcast_id = ?
        """, (broadcast_id,)).fetchone()
        return dict(row) if row else {"total": 0, "sent": 0, "errors": 0, "responded": 0}
