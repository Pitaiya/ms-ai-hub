"""SQLite schema, POSIX permission hardening and transactional connection context."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS credentials (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    private_key_pem TEXT NOT NULL,
    certificate_pem TEXT NOT NULL,
    chain_pem TEXT NOT NULL,
    api_key TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    renew_after TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    result_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cooldowns (
    cooldown_key TEXT PRIMARY KEY,
    until TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS open_prs (
    repo TEXT NOT NULL,
    url TEXT NOT NULL,
    PRIMARY KEY (repo, url)
);
"""


class Database:
    def __init__(self, path: str | Path) -> None:
        """Ensure the parent directory and SQLite file exist with the schema applied.

        Restricts directory (0700) and file (0600) permissions on POSIX because the
        database stores private keys alongside job state.
        """
        self.path = str(path)
        parent = Path(self.path).parent
        parent_existed = parent.exists()
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix" and not parent_existed:
            os.chmod(parent, 0o700)

        with self.connection() as conn:
            conn.executescript(SCHEMA)
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a transactional SQLite connection with a 30s busy timeout.

        Commits on clean exit, rolls back on exception and always closes the connection,
        centralizing atomic writes across stores.
        """
        conn = sqlite3.connect(self.path, timeout=30.0)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
