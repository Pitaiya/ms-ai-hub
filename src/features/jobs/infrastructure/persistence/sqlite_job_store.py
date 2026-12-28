import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from src.core.database.sqlite import Database


class SQLiteJobStore:
    def __init__(self, database: Database, *, now: Callable[[], datetime] | None = None) -> None:
        self._db = database
        self._now = now or (lambda: datetime.now(UTC))

    def claim(self, job_id: str) -> bool:
        stamp = self._now().isoformat()
        with self._db.connection() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO jobs (job_id, state, created_at, updated_at)"
                " VALUES (?, 'running', ?, ?)",
                (job_id, stamp, stamp),
            )
            return cursor.rowcount == 1

    def save_result(self, job_id: str, result: dict[str, Any]) -> None:
        stamp = self._now().isoformat()
        encoded = json.dumps(result, separators=(",", ":"))
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO jobs (job_id, state, result_json, created_at, updated_at)"
                " VALUES (?, 'pending_delivery', ?, ?, ?)"
                " ON CONFLICT(job_id) DO UPDATE SET"
                " state = 'pending_delivery', result_json = excluded.result_json,"
                " updated_at = excluded.updated_at",
                (job_id, encoded, stamp, stamp),
            )

    def pending_results(self) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT result_json FROM jobs WHERE state = 'pending_delivery'"
                " ORDER BY created_at, rowid"
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def mark_delivered(self, job_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE jobs SET state = 'delivered', updated_at = ? WHERE job_id = ?",
                (self._now().isoformat(), job_id),
            )

    def set_cooldown(self, key: str, until: datetime) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO cooldowns (cooldown_key, until) VALUES (?, ?)"
                " ON CONFLICT(cooldown_key) DO UPDATE SET until = excluded.until",
                (key, until.isoformat()),
            )

    def cooldown_until(self, key: str) -> datetime | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT until FROM cooldowns WHERE cooldown_key = ?", (key,)
            ).fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    def add_open_pr(self, repo: str, url: str) -> None:
        with self._db.connection() as conn:
            conn.execute("INSERT OR IGNORE INTO open_prs (repo, url) VALUES (?, ?)", (repo, url))

    def remove_open_pr(self, repo: str, url: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM open_prs WHERE repo = ? AND url = ?", (repo, url))

    def count_open_prs(self, repo: str) -> int:
        with self._db.connection() as conn:
            row = conn.execute("SELECT COUNT(*) FROM open_prs WHERE repo = ?", (repo,)).fetchone()
        return int(row[0])
