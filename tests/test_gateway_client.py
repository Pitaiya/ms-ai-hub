import httpx
import pytest

from src.features.jobs.infrastructure.external_services.gateway_client import GatewayClient
from src.shared.domain.exceptions.transport import (
    PermanentRequestError,
    RevokedInstallationError,
    TransientRequestError,
)


def _client(handler: httpx.MockTransport) -> GatewayClient:
    http = httpx.Client(transport=handler)
    return GatewayClient(
        "http://gateway.test",
        "/v1/ai-jobs",
        "/v1/ai-jobs/results",
        lambda _m, _t, _b: {"Authorization": "test"},
        client=http,
    )


def test_network_error_maps_to_transient() -> None:
    def raise_connect(request: httpx.Request) -> httpx.Response:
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
    transport = httpx.MockTransport(lambda _req: httpx.Response(status, json={}))
    client = _client(transport)
    with pytest.raises(expected):
        client.fetch_jobs()


def test_poll_envelopes_and_invalid_payloads() -> None:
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
