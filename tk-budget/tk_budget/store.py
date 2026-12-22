"""SQLite store for settings, weekly adjustments, usage and daily statistics.

Counters are cumulative, so writes only ever raise a stored value; a stale or
resent report can never lower or rewrite statistics.
"""

from __future__ import annotations

import sqlite3
import json
import threading
from datetime import datetime, timedelta

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kids (kid TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS settings (
    kid TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY (kid, key));
CREATE TABLE IF NOT EXISTS adjustments (
    kid TEXT NOT NULL, week TEXT NOT NULL, adjustment_s INTEGER NOT NULL,
    PRIMARY KEY (kid, week));
CREATE TABLE IF NOT EXISTS day_adjustments (
    kid TEXT NOT NULL, day TEXT NOT NULL, adjustment_s INTEGER NOT NULL,
    PRIMARY KEY (kid, day));
CREATE TABLE IF NOT EXISTS usage (
    kid TEXT NOT NULL, host TEXT NOT NULL, week TEXT NOT NULL, total_s INTEGER NOT NULL,
    PRIMARY KEY (kid, host, week));
CREATE TABLE IF NOT EXISTS daily (
    kid TEXT NOT NULL, day TEXT NOT NULL, host TEXT NOT NULL, total_s INTEGER NOT NULL,
    PRIMARY KEY (kid, day, host));
CREATE TABLE IF NOT EXISTS play_usage (
    kid TEXT NOT NULL, host TEXT NOT NULL, week TEXT NOT NULL, play_s INTEGER NOT NULL,
    PRIMARY KEY (kid, host, week));
CREATE TABLE IF NOT EXISTS play_daily (
    kid TEXT NOT NULL, day TEXT NOT NULL, host TEXT NOT NULL, play_s INTEGER NOT NULL,
    PRIMARY KEY (kid, day, host));
CREATE TABLE IF NOT EXISTS play_adjustments (
    kid TEXT NOT NULL, week TEXT NOT NULL, adjustment_s INTEGER NOT NULL,
    PRIMARY KEY (kid, week));
CREATE TABLE IF NOT EXISTS play_day_adjustments (
    kid TEXT NOT NULL, day TEXT NOT NULL, adjustment_s INTEGER NOT NULL,
    PRIMARY KEY (kid, day));
CREATE TABLE IF NOT EXISTS bonus_bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kid TEXT NOT NULL, ts TEXT NOT NULL,
    delta_s INTEGER NOT NULL, kind TEXT NOT NULL, reason TEXT NOT NULL, by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kid TEXT NOT NULL, kind TEXT NOT NULL,
    minutes INTEGER NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL, expires TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', decided_by TEXT, granted_min INTEGER,
    notified INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS request_messages (
    request_id INTEGER NOT NULL, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
    PRIMARY KEY (request_id, chat_id, message_id));
CREATE TABLE IF NOT EXISTS learn_grants (
    kid TEXT NOT NULL, day TEXT NOT NULL, granted_s INTEGER NOT NULL, PRIMARY KEY (kid, day));
CREATE TABLE IF NOT EXISTS redeems (
    kid TEXT NOT NULL, day TEXT NOT NULL, redeemed_s INTEGER NOT NULL, PRIMARY KEY (kid, day));
CREATE TABLE IF NOT EXISTS rollovers (
    kid TEXT NOT NULL, week TEXT NOT NULL, rolled_s INTEGER NOT NULL, PRIMARY KEY (kid, week));
CREATE TABLE IF NOT EXISTS forgiven (
    kid TEXT NOT NULL, lim TEXT NOT NULL, period TEXT NOT NULL, forgiven_s INTEGER NOT NULL,
    PRIMARY KEY (kid, lim, period));
CREATE TABLE IF NOT EXISTS returns (
    kid TEXT NOT NULL, day TEXT NOT NULL, returned_s INTEGER NOT NULL, PRIMARY KEY (kid, day));
CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS unmatched (
    kid TEXT NOT NULL, host TEXT NOT NULL, exe TEXT NOT NULL, name TEXT NOT NULL, first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL, minutes REAL NOT NULL, PRIMARY KEY (kid, host, exe));
CREATE TABLE IF NOT EXISTS unmatched_ignored (kid TEXT NOT NULL, exe TEXT NOT NULL, PRIMARY KEY (kid, exe));
"""
UNMATCHED_GAP_S = 120  # a longer gap between two reports of a program counts as a new run
UNMATCHED_KEEP_DAYS = 14

# tables with a kid column: "Remove kid" empties them for that kid
_KID_TABLES = ("settings", "adjustments", "day_adjustments", "usage", "daily", "play_usage", "play_daily",
               "play_adjustments", "play_day_adjustments", "bonus_bookings", "learn_grants", "redeems",
               "rollovers", "forgiven", "returns", "unmatched", "unmatched_ignored")

_REQUEST_COLS = "id, kid, kind, minutes, reason, created, expires, state, decided_by, granted_min, notified"


class Store:
    def __init__(self, path: str) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def add_kid(self, kid: str) -> bool:
        """Remember a kid; True if it was new."""
        with self._lock:
            cur = self._db.execute("INSERT OR IGNORE INTO kids (kid) VALUES (?)", (kid,))
            return cur.rowcount == 1

    def kids(self) -> list[str]:
        with self._lock:
            return [r[0] for r in self._db.execute("SELECT kid FROM kids ORDER BY kid")]

    def get_config(self) -> dict | None:
        """The settings document of the page "Screen time settings"; None before the first start."""
        row = self._one("SELECT value FROM config WHERE key='settings'", ())
        return json.loads(row[0]) if row else None

    def set_config(self, doc: dict) -> None:
        self._exec("INSERT INTO config (key, value) VALUES ('settings', ?) "
                   "ON CONFLICT (key) DO UPDATE SET value=excluded.value", (json.dumps(doc, sort_keys=True),))

    def hosts_of(self, kid: str) -> list[str]:
        """Every PC that ever reported usage for the kid."""
        with self._lock:
            rows = self._db.execute("SELECT host FROM usage WHERE kid=? UNION SELECT host FROM daily WHERE kid=? "
                                    "UNION SELECT host FROM play_usage WHERE kid=?", (kid, kid, kid))
            return sorted(r[0] for r in rows if not r[0].startswith("_"))

    def delete_kid(self, kid: str) -> None:
        """Everything stored about a kid ("Remove kid"); a PC that reports the kid again starts afresh."""
        with self._lock:
            with self._db:
                self._db.execute("DELETE FROM request_messages WHERE request_id IN "
                                 "(SELECT id FROM requests WHERE kid=?)", (kid,))
                for table in (*_KID_TABLES, "requests", "kids"):
                    self._db.execute(f"DELETE FROM {table} WHERE kid=?", (kid,))  # noqa: S608 - fixed names

    # --- played without play time (spec 2026-12-22-unmatched-games-design.md) ---------------------

    def record_unmatched(self, kid: str, host: str, items: list[tuple[str, str]], now: datetime) -> None:
        """A report of game-like programs: new rows, or name/last_seen updated and the time since the
        previous report (at most UNMATCHED_GAP_S) added to the minutes."""
        stamp = now.isoformat()
        with self._lock:
            with self._db:
                for exe, name in items:
                    row = self._db.execute("SELECT last_seen FROM unmatched WHERE kid=? AND host=? AND exe=?",
                                           (kid, host, exe)).fetchone()
                    if row is None:
                        self._db.execute("INSERT INTO unmatched VALUES (?, ?, ?, ?, ?, ?, 0)",
                                         (kid, host, exe, name, stamp, stamp))
                        continue
                    gap = (now - datetime.fromisoformat(row[0])).total_seconds()
                    add = min(max(gap, 0), UNMATCHED_GAP_S) / 60
                    self._db.execute("UPDATE unmatched SET name=?, last_seen=?, minutes=minutes+? "
                                     "WHERE kid=? AND host=? AND exe=?", (name, stamp, add, kid, host, exe))

    def unmatched(self, kid: str) -> list[dict]:
        """The kid's rows without ignored programs, newest last_seen first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT host, exe, name, first_seen, last_seen, minutes FROM unmatched u WHERE kid=? AND NOT EXISTS "
                "(SELECT 1 FROM unmatched_ignored i WHERE i.kid=u.kid AND i.exe=u.exe) "
                "ORDER BY last_seen DESC, host, exe", (kid,)).fetchall()
        keys = ("host", "exe", "name", "first_seen", "last_seen", "minutes")
        return [dict(zip(keys, r)) for r in rows]

    def ignored_unmatched(self, kid: str) -> set[str]:
        with self._lock:
            return {r[0] for r in self._db.execute("SELECT exe FROM unmatched_ignored WHERE kid=?", (kid,))}

    def ignore_unmatched(self, kid: str, exe: str) -> None:
        self._exec("INSERT OR IGNORE INTO unmatched_ignored (kid, exe) VALUES (?, ?)", (kid, exe))

    def expire_unmatched(self, now: datetime) -> None:
        cut = (now - timedelta(days=UNMATCHED_KEEP_DAYS)).isoformat()
        self._exec("DELETE FROM unmatched WHERE last_seen < ?", (cut,))

    def get_setting(self, kid: str, key: str, default: str | None = None) -> str | None:
        row = self._one("SELECT value FROM settings WHERE kid=? AND key=?", (kid, key))
        return row[0] if row else default

    def set_setting(self, kid: str, key: str, value: str) -> None:
        self._exec("INSERT INTO settings (kid, key, value) VALUES (?, ?, ?) "
                   "ON CONFLICT (kid, key) DO UPDATE SET value=excluded.value", (kid, key, value))

    def get_adjustment_s(self, kid: str, week: str) -> int:
        row = self._one("SELECT adjustment_s FROM adjustments WHERE kid=? AND week=?", (kid, week))
        return row[0] if row else 0

    def add_adjustment_s(self, kid: str, week: str, delta_s: int) -> int:
        self._exec("INSERT INTO adjustments (kid, week, adjustment_s) VALUES (?, ?, ?) "
                   "ON CONFLICT (kid, week) DO UPDATE SET adjustment_s=adjustment_s+excluded.adjustment_s",
                   (kid, week, delta_s))
        return self.get_adjustment_s(kid, week)

    def get_day_adjustment_s(self, kid: str, day: str) -> int:
        row = self._one("SELECT adjustment_s FROM day_adjustments WHERE kid=? AND day=?", (kid, day))
        return row[0] if row else 0

    def add_day_adjustment_s(self, kid: str, day: str, delta_s: int) -> int:
        self._exec("INSERT INTO day_adjustments (kid, day, adjustment_s) VALUES (?, ?, ?) "
                   "ON CONFLICT (kid, day) DO UPDATE SET adjustment_s=adjustment_s+excluded.adjustment_s",
                   (kid, day, delta_s))
        return self.get_day_adjustment_s(kid, day)

    def get_forgiven_s(self, kid: str, lim: str, period: str) -> int:
        """Overrun of limit `lim` (Limit.key) in `period` (week or day) forgiven by grants."""
        row = self._one("SELECT forgiven_s FROM forgiven WHERE kid=? AND lim=? AND period=?", (kid, lim, period))
        return row[0] if row else 0

    def add_forgiven_s(self, kid: str, lim: str, period: str, delta_s: int) -> None:
        self._exec("INSERT INTO forgiven (kid, lim, period, forgiven_s) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (kid, lim, period) DO UPDATE SET forgiven_s=forgiven_s+excluded.forgiven_s",
                   (kid, lim, period, delta_s))

    def record_daily(self, kid: str, day: str, host: str, total_s: int) -> None:
        self._exec("INSERT INTO daily (kid, day, host, total_s) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (kid, day, host) DO UPDATE SET total_s=MAX(total_s, excluded.total_s)",
                   (kid, day, host, total_s))

    def daily_totals(self, kid: str, day: str) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute("SELECT host, total_s FROM daily WHERE kid=? AND day=?",
                                    (kid, day)).fetchall()
        return dict(rows)

    def save_usage(self, kid: str, host: str, week: str, total_s: int) -> None:
        self._exec("INSERT INTO usage (kid, host, week, total_s) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (kid, host, week) DO UPDATE SET total_s=MAX(total_s, excluded.total_s)",
                   (kid, host, week, total_s))

    def load_usage(self) -> list[tuple[str, str, str, int]]:
        """All stored (kid, host, week, total_s) rows."""
        with self._lock:
            rows = self._db.execute("SELECT kid, host, week, total_s FROM usage ORDER BY kid, host, week").fetchall()
        return [tuple(r) for r in rows]  # type: ignore[misc]

    def get_play_adjustment_s(self, kid: str, week: str) -> int:
        row = self._one("SELECT adjustment_s FROM play_adjustments WHERE kid=? AND week=?", (kid, week))
        return row[0] if row else 0

    def add_play_adjustment_s(self, kid: str, week: str, delta_s: int) -> int:
        self._exec("INSERT INTO play_adjustments (kid, week, adjustment_s) VALUES (?, ?, ?) "
                   "ON CONFLICT (kid, week) DO UPDATE SET adjustment_s=adjustment_s+excluded.adjustment_s",
                   (kid, week, delta_s))
        return self.get_play_adjustment_s(kid, week)

    def get_play_day_adjustment_s(self, kid: str, day: str) -> int:
        row = self._one("SELECT adjustment_s FROM play_day_adjustments WHERE kid=? AND day=?", (kid, day))
        return row[0] if row else 0

    def add_play_day_adjustment_s(self, kid: str, day: str, delta_s: int) -> int:
        self._exec("INSERT INTO play_day_adjustments (kid, day, adjustment_s) VALUES (?, ?, ?) "
                   "ON CONFLICT (kid, day) DO UPDATE SET adjustment_s=adjustment_s+excluded.adjustment_s",
                   (kid, day, delta_s))
        return self.get_play_day_adjustment_s(kid, day)

    def record_play_daily(self, kid: str, day: str, host: str, play_s: int) -> None:
        self._exec("INSERT INTO play_daily (kid, day, host, play_s) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (kid, day, host) DO UPDATE SET play_s=MAX(play_s, excluded.play_s)",
                   (kid, day, host, play_s))

    def play_daily_totals(self, kid: str, day: str) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute("SELECT host, play_s FROM play_daily WHERE kid=? AND day=?",
                                    (kid, day)).fetchall()
        return dict(rows)

    def save_play_usage(self, kid: str, host: str, week: str, play_s: int) -> None:
        self._exec("INSERT INTO play_usage (kid, host, week, play_s) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (kid, host, week) DO UPDATE SET play_s=MAX(play_s, excluded.play_s)",
                   (kid, host, week, play_s))

    def load_play_usage(self) -> list[tuple[str, str, str, int]]:
        """All stored (kid, host, week, play_s) rows."""
        with self._lock:
            rows = self._db.execute(
                "SELECT kid, host, week, play_s FROM play_usage ORDER BY kid, host, week").fetchall()
        return [tuple(r) for r in rows]  # type: ignore[misc]

    # --- bonus account --------------------------------------------------------------------------

    def add_booking(self, kid: str, ts: str, delta_s: int, kind: str, reason: str, by: str) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO bonus_bookings (kid, ts, delta_s, kind, reason, by) VALUES (?, ?, ?, ?, ?, ?)",
                (kid, ts, delta_s, kind, reason, by))
            return int(cur.lastrowid)

    def bonus_balance_s(self, kid: str) -> int:
        row = self._one("SELECT COALESCE(SUM(delta_s), 0) FROM bonus_bookings WHERE kid=?", (kid,))
        return int(row[0]) if row else 0

    def bookings(self, kid: str, limit: int) -> list[dict]:
        """Newest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, delta_s, kind, reason, by FROM bonus_bookings WHERE kid=? ORDER BY id DESC LIMIT ?",
                (kid, limit)).fetchall()
        return [{"ts": ts, "delta_min": round(d / 60), "kind": k, "reason": r, "by": b} for ts, d, k, r, b in rows]

    # --- requests -------------------------------------------------------------------------------

    def add_request(self, kid: str, kind: str, minutes: int, reason: str, created: str, expires: str) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO requests (kid, kind, minutes, reason, created, expires) VALUES (?, ?, ?, ?, ?, ?)",
                (kid, kind, minutes, reason, created, expires))
            return int(cur.lastrowid)

    def get_request(self, request_id: int) -> dict | None:
        return self._request(f"SELECT {_REQUEST_COLS} FROM requests WHERE id=?", (request_id,))

    def open_request(self, kid: str, kind: str | None = None) -> dict | None:
        """Newest pending request of `kid`, of `kind` only if given."""
        if kind is None:
            return self._request(f"SELECT {_REQUEST_COLS} FROM requests WHERE kid=? AND state='pending' "
                                 "ORDER BY id DESC LIMIT 1", (kid,))
        return self._request(f"SELECT {_REQUEST_COLS} FROM requests WHERE kid=? AND kind=? AND state='pending' "
                             "ORDER BY id DESC LIMIT 1", (kid, kind))

    def latest_request(self, kid: str) -> dict | None:
        return self._request(f"SELECT {_REQUEST_COLS} FROM requests WHERE kid=? ORDER BY id DESC LIMIT 1", (kid,))

    def pending_requests(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                f"SELECT {_REQUEST_COLS} FROM requests WHERE state='pending' ORDER BY id").fetchall()
        return [self._request_dict(r) for r in rows]

    def set_request_state(self, request_id: int, state: str, decided_by: str | None = None,
                          granted_min: int | None = None) -> None:
        self._exec("UPDATE requests SET state=?, decided_by=?, granted_min=? WHERE id=?",
                   (state, decided_by, granted_min, request_id))

    def mark_notified(self, request_id: int) -> None:
        self._exec("UPDATE requests SET notified=1 WHERE id=?", (request_id,))

    def add_request_message(self, request_id: int, chat_id: int, message_id: int) -> None:
        self._exec("INSERT OR IGNORE INTO request_messages (request_id, chat_id, message_id) VALUES (?, ?, ?)",
                   (request_id, chat_id, message_id))

    def request_messages(self, request_id: int) -> list[tuple[int, int]]:
        with self._lock:
            rows = self._db.execute("SELECT chat_id, message_id FROM request_messages WHERE request_id=?",
                                    (request_id,)).fetchall()
        return [(int(c), int(m)) for c, m in rows]

    def _request(self, sql: str, args: tuple) -> dict | None:
        row = self._one(sql, args)
        return self._request_dict(row) if row else None

    @staticmethod
    def _request_dict(row: tuple) -> dict:
        return dict(zip(_REQUEST_COLS.split(", "), row))

    # --- learning, redeemed bonus, markers -------------------------------------------------------

    def add_learn_s(self, kid: str, day: str, delta_s: int) -> None:
        self._exec("INSERT INTO learn_grants (kid, day, granted_s) VALUES (?, ?, ?) "
                   "ON CONFLICT (kid, day) DO UPDATE SET granted_s=granted_s+excluded.granted_s", (kid, day, delta_s))

    def learn_grants(self, kid: str, days: list[str]) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute(
                f"SELECT day, granted_s FROM learn_grants WHERE kid=? AND day IN ({','.join('?' * len(days))})",
                (kid, *days)).fetchall()
        return {d: int(s) for d, s in rows if s}

    def add_redeemed_s(self, kid: str, day: str, delta_s: int) -> None:
        self._exec("INSERT INTO redeems (kid, day, redeemed_s) VALUES (?, ?, ?) "
                   "ON CONFLICT (kid, day) DO UPDATE SET redeemed_s=redeemed_s+excluded.redeemed_s", (kid, day, delta_s))

    def redeemed_days(self, kid: str) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute("SELECT day, redeemed_s FROM redeems WHERE kid=?", (kid,)).fetchall()
        return {d: int(s) for d, s in rows}

    def mark_rolled(self, kid: str, week: str, rolled_s: int) -> bool:
        return self._insert_once("INSERT OR IGNORE INTO rollovers (kid, week, rolled_s) VALUES (?, ?, ?)",
                                 (kid, week, rolled_s))

    def rolled(self, kid: str, week: str) -> bool:
        return self._one("SELECT 1 FROM rollovers WHERE kid=? AND week=?", (kid, week)) is not None

    def mark_returned(self, kid: str, day: str, returned_s: int) -> bool:
        return self._insert_once("INSERT OR IGNORE INTO returns (kid, day, returned_s) VALUES (?, ?, ?)",
                                 (kid, day, returned_s))

    def returned(self, kid: str, day: str) -> bool:
        return self._one("SELECT 1 FROM returns WHERE kid=? AND day=?", (kid, day)) is not None

    def _insert_once(self, sql: str, args: tuple) -> bool:
        with self._lock:
            return self._db.execute(sql, args).rowcount == 1

    def _exec(self, sql: str, args: tuple) -> None:
        with self._lock:
            self._db.execute(sql, args)

    def _one(self, sql: str, args: tuple) -> tuple | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()
