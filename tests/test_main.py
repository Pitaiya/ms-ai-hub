"""Test verifying the /healthz FastAPI healthcheck response."""

from fastapi.testclient import TestClient

from main import app


def test_healthz_returns_ok() -> None:
    """Call /healthz via FastAPI TestClient and assert HTTP 200 with {"status": "ok"}.

    Protects the platform health probe from regressions.
    """
    response = TestClient(app).get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
