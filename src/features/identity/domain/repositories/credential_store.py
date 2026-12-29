"""CredentialStore Protocol port for persisting the active installation credentials."""

from typing import Protocol

from src.features.identity.domain.entities.credentials import StoredCredentials


class CredentialStore(Protocol):
    def load(self) -> StoredCredentials | None:
        """Define the port that reads the installation's stored credentials, or None if
        absent.

        Keeps credential persistence behind a domain interface.
        """
        ...

    def save(self, credentials: StoredCredentials) -> None:
        """Define the port that persists (or replaces) the installation's credentials.

        Ensures a single active credential set is saved atomically.
        """
        ...
