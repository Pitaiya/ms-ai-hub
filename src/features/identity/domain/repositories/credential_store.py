from typing import Protocol

from src.features.identity.domain.entities.credentials import StoredCredentials


class CredentialStore(Protocol):
    def load(self) -> StoredCredentials | None: ...

    def save(self, credentials: StoredCredentials) -> None: ...
