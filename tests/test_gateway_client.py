"""Unit tests for GatewayClient error mapping and poll envelope parsing."""

import httpx
import pytest

from src.features.jobs.infrastructure.external_services.gateway_client import GatewayClient
from src.shared.domain.exceptions.transport import (
    PermanentRequestError,
    RevokedInstallationError,
    TransientRequestError,
)


def _client(handler: httpx.MockTransport) -> GatewayClient:
    """Build a GatewayClient with the given httpx.MockTransport and fixed paths.

    Keeps transport tests focused on response parsing and error mapping without real
    sockets.
    """
    http = httpx.Client(transport=handler)
    return GatewayClient(
        "http://gateway.test",
        "/v1/ai-jobs",
        "/v1/ai-jobs/results",
        lambda _m, _t, _b: {"Authorization": "test"},
        client=http,
    )


def test_network_error_maps_to_transient() -> None:
    """Simulate an httpx.ConnectError in MockTransport and assert TransientRequestError."""

    def raise_connect(request: httpx.Request) -> httpx.Response:
        """Raise httpx.ConnectError("connection refused") to emulate a failed TCP
        connection.
        """
        raise httpx.ConnectError("connection refused", request=request)

    client = _client(httpx.MockTransport(raise_connect))
    with pytest.raises(TransientRequestError):
        client.fetch_jobs()


@pytest.mark.parametrize(
    "status,expected",
    [
        (503, TransientRequestError),
        (500, TransientRequestError),
        (401, RevokedInstallationError),
        (403, RevokedInstallationError),
        (400, PermanentRequestError),
        (404, PermanentRequestError),
    ],
)
def test_http_statuses_map_to_domain_errors(status: int, expected: type[Exception]) -> None:
    """Feed parametrized HTTP statuses through GatewayClient.fetch_jobs and assert the
    domain exception type.

    Covers 5xx transient, 401/403 revoked and 4xx permanent classification.
    """
    transport = httpx.MockTransport(lambda _req: httpx.Response(status, json={}))
    client = _client(transport)
    with pytest.raises(expected):
        client.fetch_jobs()


def test_poll_envelopes_and_invalid_payloads() -> None:
    """Feed 204, empty, envelope, bare-list, unexpected-object and non-JSON responses to
    fetch_jobs.

    Verifies supported poll response shapes and PermanentRequestError on malformed
    payloads.
    """
    payloads: list[httpx.Response] = [
        httpx.Response(204),
        httpx.Response(200, content=b""),
        httpx.Response(200, json={"jobs": [{"job_id": "a"}]}),
        httpx.Response(200, json=[{"job_id": "b"}]),
    ]
    transport = httpx.MockTransport(lambda _req: payloads.pop(0))
    client = _client(transport)
    assert client.fetch_jobs() == []
    assert client.fetch_jobs() == []
    assert client.fetch_jobs() == [{"job_id": "a"}]
    assert client.fetch_jobs() == [{"job_id": "b"}]

    invalid = _client(httpx.MockTransport(lambda _r: httpx.Response(200, json={"bad": 1})))
    with pytest.raises(PermanentRequestError):
        invalid.fetch_jobs()

    not_json = _client(httpx.MockTransport(lambda _r: httpx.Response(200, content=b"<html>")))
    with pytest.raises(PermanentRequestError):
        not_json.fetch_jobs()
