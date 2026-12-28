"""AiJob dataclass and ai-job schema_version=1 payload validation."""

import re
from dataclasses import dataclass
from typing import Any

_SERVICE_ID_RE = re.compile(r"^[a-z][a-z0-9-]*$")
_KINDS = ("alert_diagnostic", "debt_autofix")
_KILLSWITCH = ("off", "diagnose", "autofix")


@dataclass(frozen=True)
class AiJob:
    job_id: str
    kind: str
    service_id: str
    repo: str
    payload: dict[str, Any]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AiJob":
        """Validate a raw ai-job dict against the schema_version=1 contract (job_id, kind,
        kebab-case service_id, repo, org_killswitch and exclusive alert/debt payloads).

        Raises ValueError on malformed jobs so invalid work is skipped before claiming.
        """
        if data.get("schema_version") != 1:
            raise ValueError("ai-job schema_version must be 1")
        job_id = data.get("job_id")
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("ai-job job_id must be a non-empty string")
        kind = data.get("kind")
        if kind not in _KINDS:
            raise ValueError(f"ai-job kind must be one of {_KINDS}")
        service_id = data.get("service_id")
        if not isinstance(service_id, str) or not _SERVICE_ID_RE.match(service_id):
            raise ValueError("ai-job service_id must be kebab-case")
        repo = data.get("repo")
        if not isinstance(repo, str) or not repo:
            raise ValueError("ai-job repo must be a non-empty string")
        if data.get("org_killswitch") not in _KILLSWITCH:
            raise ValueError(f"ai-job org_killswitch must be one of {_KILLSWITCH}")

        if kind == "alert_diagnostic":
            if not isinstance(data.get("alert"), dict) or "debt" in data:
                raise ValueError("alert_diagnostic requires alert and forbids debt")
        elif not isinstance(data.get("debt"), dict) or "alert" in data:
            raise ValueError("debt_autofix requires debt and forbids alert")

        return AiJob(job_id=job_id, kind=str(kind), service_id=service_id, repo=repo, payload=data)
