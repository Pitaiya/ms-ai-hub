"""HTTP adapter for ms-provider enrollment and renewal endpoints with error mapping."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from src.core.security.signing import PROVIDER_AUDIENCE
from src.features.identity.application.ports import RequestSigner
from src.features.identity.domain.entities.credentials import IssuedCredentials
from src.shared.domain.exceptions.transport import (
    PermanentRequestError,
    RevokedInstallationError,
    TransientRequestError,
)

ENROLL_TARGET = "/v1/enrollments"
RENEW_TARGET = "/v1/renewals"
RENEW_AFTER_FALLBACK = timedelta(days=5)


def _parse_time(value: Any, field: str) -> datetime:
    """Parse a non-empty ISO 8601 string into a timezone-aware datetime (UTC if naive).

    Raises PermanentRequestError on missing/malformed values so bad server dates never
    cause silent renewal miscalculation.
    """
    if not isinstance(value, str) or not value:
        raise PermanentRequestError(f"provider response missing or invalid {field}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise PermanentRequestError(f"provider response has invalid {field}: {value}") from exc
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


class HttpProviderGateway:
    def __init__(
        self,
        base_url: str,
        signer: RequestSigner,
        *,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        """Store the provider base URL (stripped of trailing slash), signer, timeout and
        client.

        Allows injecting a shared httpx.Client while defaulting to creating one.
        """
        self._base_url = base_url.rstrip("/")
        self._signer = signer
        self._timeout = timeout
        self._client = client or httpx.Client()

    def close(self) -> None:
        """Close the underlying HTTP client to release idle connections."""
        self._client.close()

    def _request(
        self, target: str, body: bytes, headers: dict[str, str], *, authenticated: bool
    ) -> dict[str, Any]:
        """POST JSON bytes to the provider and decode a JSON object response, translating
        errors into TransientRequestError (network/5xx), RevokedInstallationError
        (401/403 when authenticated) or PermanentRequestError (other 4xx/invalid JSON).

        Centralizes retry-vs-fail classification for enrollment and renewal.
        """
        all_headers = {**headers, "Content-Type": "application/json"}
        try:
            response = self._client.request(
                "POST",
                self._base_url + target,
                content=body,
                headers=all_headers,
                timeout=self._timeout,
            )
        except httpx.TransportError as exc:
            raise TransientRequestError(f"network error calling {target}: {exc}") from exc

        if authenticated and response.status_code in (401, 403):
            raise RevokedInstallationError(
                f"renewal refused (HTTP {response.status_code}: revoked or unauthorized)"
            )
        if response.status_code >= 500:
            raise TransientRequestError(f"provider HTTP {response.status_code} on {target}")
        if response.status_code not in (200, 201):
            raise PermanentRequestError(f"provider HTTP {response.status_code} on {target}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise PermanentRequestError("provider response is not valid JSON") from exc
        if not isinstance(payload, dict):
            raise PermanentRequestError("provider response must be a JSON object")
        return payload

    @staticmethod
    def _to_credentials(
        payload: dict[str, Any], *, now: datetime, fallback_api_key: str = ""
    ) -> IssuedCredentials:
        """Validate provider fields (certificate, chain, api_key, expires_at) into
        IssuedCredentials, defaulting renew_after to now + 5 days and api_key to
        fallback_api_key when omitted.

        Applies the contract's 5-day renewal fallback consistently for enroll and renew.
        """
        cert_pem = payload.get("certificate")
        if not isinstance(cert_pem, str) or not cert_pem:
            raise PermanentRequestError("provider response missing certificate")
        chain_pem = payload.get("chain", "")
        if not isinstance(chain_pem, str):
            raise PermanentRequestError("provider response has invalid chain")
        api_key = payload.get("api_key") or fallback_api_key
        if not isinstance(api_key, str) or not api_key:
            raise PermanentRequestError("provider response missing api_key")

        renew_after_raw = payload.get("renew_after")
        renew_after = (
            _parse_time(renew_after_raw, "renew_after")
            if renew_after_raw
            else now + RENEW_AFTER_FALLBACK
        )
        return IssuedCredentials(
            certificate_pem=cert_pem,
            chain_pem=chain_pem,
            api_key=api_key,
            expires_at=_parse_time(payload.get("expires_at"), "expires_at"),
            renew_after=renew_after,
        )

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
        """Build the schema_version=1 enrollment payload (token, CSR, kind,
        observer_version and optional cluster), serialize compactly and POST unsigned to
        /v1/enrollments.

        Includes kind='ai-hub' per PTY-40 and authenticates with the one-time enrollment
        token.
        """
        data: dict[str, Any] = {
            "schema_version": 1,
            "enrollment_token": enrollment_token,
            "csr": csr_pem,
            "observer_version": observer_version,
            "kind": kind,
        }
        if cluster:
            data["cluster"] = cluster
        body = json.dumps(data, separators=(",", ":")).encode("utf-8")
        payload = self._request(ENROLL_TARGET, body, {}, authenticated=False)
        return self._to_credentials(payload, now=now)

    def renew(
        self,
        *,
        csr_pem: str,
        private_key_pem: str,
        certificate_pem: str,
        api_key: str,
        now: datetime,
    ) -> IssuedCredentials:
        """POST a signed renewal CSR to /v1/renewals, signing the exact body with the old
        key/cert for audience ms-provider and preserving the current api_key if none is
        returned.

        Never sends private keys over the wire; proof of possession is the request
        signature.
        """
        body = json.dumps({"schema_version": 1, "csr": csr_pem}, separators=(",", ":")).encode(
            "utf-8"
        )
        headers = self._signer.sign(
            private_key_pem,
            certificate_pem,
            api_key,
            audience=PROVIDER_AUDIENCE,
            method="POST",
            target=RENEW_TARGET,
            body=body,
            timestamp=now,
        )
        payload = self._request(RENEW_TARGET, body, headers, authenticated=True)
        return self._to_credentials(payload, now=now, fallback_api_key=api_key)
