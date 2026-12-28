"""Integration tests for enrollment permissions, renewal timing/key rotation and refusals."""

import base64
import json
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from src.core.database.sqlite import Database
from src.core.security.crypto import ECDSAKeyGenerator
from src.core.security.signing import PROVIDER_AUDIENCE, PitaiyaSigV1Signer
from src.features.identity.application.services.credential_manager import CredentialManager
from src.features.identity.infrastructure.external_services.provider_gateway import (
    HttpProviderGateway,
)
from src.features.identity.infrastructure.persistence.sqlite_credential_store import (
    SQLiteCredentialStore,
)
from src.shared.domain.exceptions.transport import (
    PermanentRequestError,
    RevokedInstallationError,
)
from tests.support import (
    CertificateAuthority,
    MockServer,
    assert_valid_pitaiya_signature,
    parse_csr,
    public_key_from_der,
    public_key_from_pem,
)

TOKEN = "one-time-token-123456"
API_KEY = "api-key-0123456789abcdef0123456789"


def _rfc3339(value: datetime) -> str:
    """Format a datetime as an ISO 8601 UTC string with Z suffix for JSON provider
    responses.
    """
    return value.isoformat().replace("+00:00", "Z")


class ProviderStub:
    def __init__(self, *, omit_renew_after: bool = False) -> None:
        """Create a test CA, fixed clock and call counters/status controls for enrollment
        and renewal.

        Fixed time makes renewal dates and 5-day fallback assertions exact.
        """
        self.ca = CertificateAuthority()
        self.now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        self.omit_renew_after = omit_renew_after
        self.enroll_calls = 0
        self.renew_calls = 0
        self.renew_status = 200
        self.enroll_status = 201

    def __call__(
        self, method: str, target: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, Any]:
        """Serve /v1/enrollments and /v1/renewals validating request fields and
        cryptographic proof.

        Checks that private keys are never sent, kind is ai-hub, renewal signatures
        verify under audience ms-provider with the old certificate and the new CSR uses
        a fresh key.
        """
        data = json.loads(body)
        assert "private_key" not in data and "private_key_pem" not in data

        if method == "POST" and target == "/v1/enrollments":
            self.enroll_calls += 1
            if self.enroll_status != 201:
                return self.enroll_status, {"error": "enrollment refused"}
            assert data["schema_version"] == 1
            assert data["kind"] == "ai-hub"
            assert data["enrollment_token"] == TOKEN
            assert data["observer_version"] == "0.1.0"
            csr = parse_csr(data["csr"])
            assert csr.is_signature_valid
            pub = csr.public_key()
            assert isinstance(pub, ec.EllipticCurvePublicKey)
            payload: dict[str, Any] = {
                "schema_version": 1,
                "certificate": self.ca.issue(pub),
                "chain": self.ca.pem,
                "expires_at": _rfc3339(self.now + timedelta(days=7)),
                "api_key": API_KEY,
            }
            if not self.omit_renew_after:
                payload["renew_after"] = _rfc3339(self.now + timedelta(days=5))
            return 201, payload

        if method == "POST" and target == "/v1/renewals":
            self.renew_calls += 1
            assert data.keys() <= {"schema_version", "csr"}
            assert data["schema_version"] == 1
            if self.renew_status != 200:
                return self.renew_status, {"error": "unauthorized"}

            assert headers["Pitaiya-Api-Key"] == API_KEY
            assert_valid_pitaiya_signature(
                headers,
                audience=PROVIDER_AUDIENCE,
                method="POST",
                target="/v1/renewals",
                body=body,
            )
            old_pub = public_key_from_der(base64.b64decode(headers["Pitaiya-Certificate"]))
            csr = parse_csr(data["csr"])
            assert csr.is_signature_valid
            new_pub = csr.public_key()
            assert isinstance(new_pub, ec.EllipticCurvePublicKey)
            assert new_pub.public_numbers().x != old_pub.public_numbers().x
            return 200, {
                "schema_version": 1,
                "certificate": self.ca.issue(new_pub),
                "chain": self.ca.pem,
                "expires_at": _rfc3339(self.now + timedelta(days=7)),
                "renew_after": _rfc3339(self.now + timedelta(days=5)),
            }

        return 404, {"error": "not found"}


def make_manager(
    db_path: Path,
    base_url: str,
    clock: list[datetime],
    *,
    token: str = TOKEN,
) -> CredentialManager:
    """Wire a CredentialManager backed by SQLiteCredentialStore and HttpProviderGateway
    with a test clock.

    Uses real crypto and HTTP gateway classes against the local MockServer for
    integration fidelity.
    """
    provider = HttpProviderGateway(base_url, PitaiyaSigV1Signer())
    return CredentialManager(
        SQLiteCredentialStore(Database(db_path)),
        provider,
        ECDSAKeyGenerator(),
        PitaiyaSigV1Signer(),
        enrollment_token=token,
        version="0.1.0",
        now=lambda: clock[0],
    )


def test_initial_enrollment_stores_credentials_with_restricted_permissions(
    tmp_path: Path,
) -> None:
    """Enroll for the first time and assert persisted credentials, key/cert match and POSIX
    0600/0700 modes.

    Also reopens the store with a fresh manager to prove credentials are reused without
    re-enrolling.
    """
    stub = ProviderStub()
    clock = [stub.now]
    with MockServer(stub) as server:
        db_path = tmp_path / "state" / "ai-hub.sqlite3"
        manager = make_manager(db_path, server.url, clock)
        stored = manager.current()

        assert stub.enroll_calls == 1
        assert stored.api_key == API_KEY
        assert stored.renew_after == stub.now + timedelta(days=5)
        private_key = serialization.load_pem_private_key(
            stored.private_key_pem.encode(), password=None
        )
        assert isinstance(private_key, ec.EllipticCurvePrivateKey)
        assert public_key_from_pem(stored.certificate_pem).public_numbers() == (
            private_key.public_key().public_numbers()
        )

        if os.name == "posix":
            assert stat.S_IMODE(os.stat(db_path).st_mode) == 0o600
            assert stat.S_IMODE(os.stat(db_path.parent).st_mode) == 0o700

        reopened = make_manager(db_path, server.url, clock)
        assert reopened.current() == stored
        assert stub.enroll_calls == 1


def test_renewal_only_from_day_five_with_new_key_and_old_signature(tmp_path: Path) -> None:
    """Advance the test clock to just before day 5 and then to day 5 around renew_if_due().

    Verifies renewal is skipped before renew_after and, once due, rotates the key while
    keeping api_key.
    """
    stub = ProviderStub()
    clock = [stub.now]
    with MockServer(stub) as server:
        db_path = tmp_path / "ai-hub.sqlite3"
        manager = make_manager(db_path, server.url, clock)
        initial = manager.current()

        clock[0] = stub.now + timedelta(days=4, hours=23)
        assert manager.renew_if_due() is False
        assert stub.renew_calls == 0

        clock[0] = stub.now + timedelta(days=5)
        assert manager.renew_if_due() is True
        assert stub.renew_calls == 1
        assert not server.errors

        updated = manager.current()
        assert updated.api_key == API_KEY
        assert updated.certificate_pem != initial.certificate_pem
        assert (
            public_key_from_pem(updated.certificate_pem).public_numbers().x
            != public_key_from_pem(initial.certificate_pem).public_numbers().x
        )


def test_renewal_uses_five_day_fallback_when_server_omits_renew_after(tmp_path: Path) -> None:
    """Omit renew_after in the provider response and verify stored renew_after is now + 5
    days.

    Confirms the 5-day fallback triggers renewal at the expected time.
    """
    stub = ProviderStub(omit_renew_after=True)
    clock = [stub.now]
    with MockServer(stub) as server:
        manager = make_manager(tmp_path / "ai-hub.sqlite3", server.url, clock)
        stored = manager.current()
        assert stored.renew_after == stub.now + timedelta(days=5)
        clock[0] = stored.renew_after
        assert manager.renew_if_due() is True


def test_renewal_401_raises_revoked_and_keeps_old_credentials(tmp_path: Path) -> None:
    """Return 401 on renewal after credentials are stored and assert
    RevokedInstallationError is raised.

    Verifies failed rotation never overwrites or corrupts the previously valid
    credentials.
    """
    stub = ProviderStub()
    clock = [stub.now]
    with MockServer(stub) as server:
        db_path = tmp_path / "ai-hub.sqlite3"
        manager = make_manager(db_path, server.url, clock)
        initial = manager.current()
        clock[0] = stub.now + timedelta(days=5)
        stub.renew_status = 401

        with pytest.raises(RevokedInstallationError):
            manager.renew_if_due()

        assert manager.current() == initial


def test_enrollment_403_is_permanent_and_saves_nothing(tmp_path: Path) -> None:
    """Return 403 on initial enrollment and assert PermanentRequestError (not
    RevokedInstallationError) and an empty store.

    Distinguishes enrollment refusal from revoked-installation handling and avoids
    persisting partial state.
    """
    stub = ProviderStub()
    clock = [stub.now]
    stub.enroll_status = 403
    db_path = tmp_path / "ai-hub.sqlite3"
    with MockServer(stub) as server:
        manager = make_manager(db_path, server.url, clock)
        with pytest.raises(PermanentRequestError):
            manager.current()

    assert SQLiteCredentialStore(Database(db_path)).load() is None
