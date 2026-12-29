"""Signed HTTP GatewayClient polling ai-jobs and posting ai-job-results with flexible envelopes."""

import json
from typing import Any

import httpx

from src.features.jobs.application.ports import AuthHeaders
from src.shared.domain.exceptions.transport import (
    PermanentRequestError,
    RevokedInstallationError,
    TransientRequestError,
)


class GatewayClient:
    def __init__(
        self,
        base_url: str,
        jobs_path: str,
        results_path: str,
        auth_headers: AuthHeaders,
        *,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        """Configure gateway base URL, poll/result paths, signing callback, timeout and
        client.

        Paths and base URL are configurable so gateway routing can differ per
        environment.
        """
        self._base_url = base_url.rstrip("/")
        self._jobs_path = jobs_path
        self._results_path = results_path
        self._auth_headers = auth_headers
        self._timeout = timeout
        self._client = client or httpx.Client()

    def close(self) -> None:
        """Close the underlying HTTP client to release network resources."""
        self._client.close()

    def _request(self, method: str, target: str, body: bytes) -> httpx.Response:
        """Sign and send an HTTP request, mapping network/5xx errors to
        TransientRequestError, 401/403 to RevokedInstallationError and other 4xx to
        PermanentRequestError.

        Signs the exact body and target so PITAIYA-SIG-V1 verification matches on the
        server.
        """
        headers = self._auth_headers(method, target, body)
        if body:
            headers["Content-Type"] = "application/json"
        try:
            response = self._client.request(
                method,
                self._base_url + target,
                content=body,
                headers=headers,
                timeout=self._timeout,
            )
        except httpx.TransportError as exc:
            raise TransientRequestError(f"network error on {method} {target}: {exc}") from exc

        if response.status_code in (401, 403):
            raise RevokedInstallationError(f"HTTP {response.status_code} on {method} {target}")
        if response.status_code >= 500:
            raise TransientRequestError(f"HTTP {response.status_code} on {method} {target}")
        if response.status_code >= 400:
            raise PermanentRequestError(f"HTTP {response.status_code} on {method} {target}")
        return response

    def fetch_jobs(self) -> list[dict[str, Any]]:
        """GET the configured jobs path and parse 204/empty body as [], or a bare JSON list
        or {"jobs": [...]} envelope into a list of job dicts.

        Rejects unexpected envelopes or non-JSON bodies with PermanentRequestError.
        """
        response = self._request("GET", self._jobs_path, b"")
        if response.status_code == 204 or not response.content:
            return []
        try:
            payload = response.json()
        except ValueError as exc:
            raise PermanentRequestError("poll response is not valid JSON") from exc

        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
            items = payload["jobs"]
        else:
            raise PermanentRequestError("unexpected poll response envelope")
        return [item for item in items if isinstance(item, dict)]

    def deliver_result(self, result: dict[str, Any]) -> None:
        """Serialize an ai-job-result dict as compact JSON and POST it to results_path.

        Raises mapped transport exceptions so the consumer controls retry or pause
        behavior.
        """
        body = json.dumps(result, separators=(",", ":")).encode("utf-8")
        self._request("POST", self._results_path, body)
