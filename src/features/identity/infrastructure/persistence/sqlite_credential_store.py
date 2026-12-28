from datetime import datetime

from src.core.database.sqlite import Database
from src.features.identity.domain.entities.credentials import StoredCredentials


class SQLiteCredentialStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    def load(self) -> StoredCredentials | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT private_key_pem, certificate_pem, chain_pem, api_key,"
                " expires_at, renew_after FROM credentials WHERE id = 1"
            ).fetchone()
        if row is None:
            return None
        return StoredCredentials(
            private_key_pem=row[0],
            certificate_pem=row[1],
            chain_pem=row[2],
            api_key=row[3],
            expires_at=datetime.fromisoformat(row[4]),
            renew_after=datetime.fromisoformat(row[5]),
        )

    def save(self, credentials: StoredCredentials) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO credentials"
                " (id, private_key_pem, certificate_pem, chain_pem, api_key,"
                " expires_at, renew_after)"
                " VALUES (1, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET"
                " private_key_pem = excluded.private_key_pem,"
                " certificate_pem = excluded.certificate_pem,"
                " chain_pem = excluded.chain_pem,"
                " api_key = excluded.api_key,"
                " expires_at = excluded.expires_at,"
                " renew_after = excluded.renew_after",
                (
                    credentials.private_key_pem,
                    credentials.certificate_pem,
                    credentials.chain_pem,
                    credentials.api_key,
                    credentials.expires_at.isoformat(),
                    credentials.renew_after.isoformat(),
                ),
            )
