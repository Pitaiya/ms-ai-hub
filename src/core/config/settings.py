"""Immutable HubSettings dataclass and environment-variable loader."""

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class HubSettings:
    provider_url: str = "http://localhost:8080"
    gateway_url: str = "http://localhost:8080"
    enrollment_token: str = ""
    cluster: str | None = None
    version: str = "0.1.0"
    kind: str = "ai-hub"
    audience: str = "ms-ai-hub"
    jobs_path: str = "/v1/ai-jobs"
    results_path: str = "/v1/ai-jobs/results"
    sqlite_path: str = "./data/ai-hub.sqlite3"
    poll_interval_seconds: float = 5.0
    request_timeout_seconds: float = 30.0
    backoff_base_seconds: float = 1.0
    backoff_max_seconds: float = 60.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "HubSettings":
        """Build HubSettings from environment variables, falling back to field defaults.

        Exists so deployments can override URLs, paths, timeouts and intervals per
        environment without code changes; gateway_url defaults to provider_url.
        """
        source = os.environ if env is None else env
        provider_url = source.get("AI_HUB_PROVIDER_URL", cls.provider_url)
        return cls(
            provider_url=provider_url,
            gateway_url=source.get("AI_HUB_GATEWAY_URL", provider_url),
            enrollment_token=source.get("AI_HUB_ENROLLMENT_TOKEN", ""),
            cluster=source.get("AI_HUB_CLUSTER") or None,
            version=source.get("AI_HUB_VERSION", cls.version),
            kind="ai-hub",
            audience=source.get("AI_HUB_AUDIENCE", cls.audience),
            jobs_path=source.get("AI_HUB_JOBS_PATH", cls.jobs_path),
            results_path=source.get("AI_HUB_RESULTS_PATH", cls.results_path),
            sqlite_path=source.get("AI_HUB_SQLITE_PATH", cls.sqlite_path),
            poll_interval_seconds=float(
                source.get("AI_HUB_POLL_INTERVAL_SECONDS", cls.poll_interval_seconds)
            ),
            request_timeout_seconds=float(
                source.get("AI_HUB_REQUEST_TIMEOUT_SECONDS", cls.request_timeout_seconds)
            ),
            backoff_base_seconds=float(
                source.get("AI_HUB_BACKOFF_BASE_SECONDS", cls.backoff_base_seconds)
            ),
            backoff_max_seconds=float(
                source.get("AI_HUB_BACKOFF_MAX_SECONDS", cls.backoff_max_seconds)
            ),
        )
