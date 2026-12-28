from datetime import datetime
from typing import Protocol

from src.features.identity.domain.entities.credentials import IssuedCredentials


class KeyGenerator(Protocol):
    def generate(self) -> tuple[str, str]:
        """Return (private_key_pem, csr_pem) for a fresh ECDSA P-256 key."""


class RequestSigner(Protocol):
    def sign(
        self,
        private_key_pem: str,
        certificate_pem: str,
        api_key: str,
        *,
        audience: str,
        method: str,
        target: str,
        body: bytes,
        timestamp: datetime,
    ) -> dict[str, str]: ...


class ProviderGateway(Protocol):
    def enroll(
        self,
        *,
        enrollment_token: str,
        csr_pem: str,
        kind: str,
        observer_version: str,
        cluster: str | None,
        now: datetime,
    ) -> IssuedCredentials: ...

    def renew(
        self,
        *,
        csr_pem: str,
        private_key_pem: str,
        certificate_pem: str,
        api_key: str,
        now: datetime,
    ) -> IssuedCredentials: ...
