from collections.abc import Callable
from datetime import UTC, datetime

from src.features.identity.application.ports import KeyGenerator, ProviderGateway, RequestSigner
from src.features.identity.domain.entities.credentials import StoredCredentials
from src.features.identity.domain.repositories.credential_store import CredentialStore
from src.shared.domain.exceptions.transport import PermanentRequestError


class CredentialManager:
    def __init__(
        self,
        store: CredentialStore,
        provider: ProviderGateway,
        keys: KeyGenerator,
        signer: RequestSigner,
        *,
        enrollment_token: str = "",
        kind: str = "ai-hub",
        version: str = "0.1.0",
        cluster: str | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._provider = provider
        self._keys = keys
        self._signer = signer
        self._enrollment_token = enrollment_token
        self._kind = kind
        self._version = version
        self._cluster = cluster
        self._now = now or (lambda: datetime.now(UTC))

    def current(self) -> StoredCredentials:
        stored = self._store.load()
        if stored is not None:
            return stored
        return self._enroll()

    def _enroll(self) -> StoredCredentials:
        if len(self._enrollment_token) < 16:
            raise PermanentRequestError(
                "AI_HUB_ENROLLMENT_TOKEN is required to enroll and must have at least 16 characters"
            )
        private_key_pem, csr_pem = self._keys.generate()
        issued = self._provider.enroll(
            enrollment_token=self._enrollment_token,
            csr_pem=csr_pem,
            kind=self._kind,
            observer_version=self._version,
            cluster=self._cluster,
            now=self._now(),
        )
        stored = StoredCredentials(
            private_key_pem=private_key_pem,
            certificate_pem=issued.certificate_pem,
            chain_pem=issued.chain_pem,
            api_key=issued.api_key,
            expires_at=issued.expires_at,
            renew_after=issued.renew_after,
        )
        self._store.save(stored)
        return stored

    def renew_if_due(self) -> bool:
        stored = self._store.load()
        if stored is None:
            self.current()
            return True

        now = self._now()
        if now < stored.renew_after:
            return False

        new_private_key_pem, csr_pem = self._keys.generate()
        issued = self._provider.renew(
            csr_pem=csr_pem,
            private_key_pem=stored.private_key_pem,
            certificate_pem=stored.certificate_pem,
            api_key=stored.api_key,
            now=now,
        )
        self._store.save(
            StoredCredentials(
                private_key_pem=new_private_key_pem,
                certificate_pem=issued.certificate_pem,
                chain_pem=issued.chain_pem,
                api_key=issued.api_key or stored.api_key,
                expires_at=issued.expires_at,
                renew_after=issued.renew_after,
            )
        )
        return True

    def signed_headers(
        self, audience: str, method: str, target: str, body: bytes
    ) -> dict[str, str]:
        stored = self.current()
        return self._signer.sign(
            stored.private_key_pem,
            stored.certificate_pem,
            stored.api_key,
            audience=audience,
            method=method,
            target=target,
            body=body,
            timestamp=self._now(),
        )
