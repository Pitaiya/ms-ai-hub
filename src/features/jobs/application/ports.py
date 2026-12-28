from typing import Any, Protocol

from src.features.jobs.domain.entities.job import AiJob


class AuthHeaders(Protocol):
    def __call__(self, method: str, target: str, body: bytes) -> dict[str, str]: ...


class JobGateway(Protocol):
    def fetch_jobs(self) -> list[dict[str, Any]]: ...

    def deliver_result(self, result: dict[str, Any]) -> None: ...


class JobHandler(Protocol):
    def handle(self, job: AiJob) -> dict[str, Any]: ...
