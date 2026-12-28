"""Identity application Protocol ports for key generation, signing and provider gateway."""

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
    ) -> dict[str, str]:
        """Define the port that produces PITAIYA-SIG-V1 headers for a request.

        Lets credential and HTTP services depend on a Protocol rather than a concrete
        signer.
        """
        ...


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
    ) -> IssuedCredentials:
        """Define the port for initial enrollment using a one-time token and CSR.

        Hides HTTP transport from CredentialManager while documenting the enrollment
        inputs.
        """
        ...

    def renew(
        self,
        *,
        csr_pem: str,
        private_key_pem: str,
        certificate_pem: str,
        api_key: str,
        now: datetime,
    ) -> IssuedCredentials:
        """Define the port for authenticated certificate renewal with a fresh CSR.

        Takes the current key, certificate and api_key so adapters can sign and preserve
        identity.
        """
        ...
