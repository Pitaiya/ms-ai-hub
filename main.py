"""Healthcheck FastAPI application exposing /healthz for platform probes."""

from fastapi import FastAPI

app = FastAPI(title="ms-ai-hub")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Return {"status": "ok"} for GET /healthz.

    Lightweight HTTP liveness/readiness probe endpoint kept for platform health checks.
    """
    return {"status": "ok"}
