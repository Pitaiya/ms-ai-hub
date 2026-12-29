"""Jobs application Protocol ports for signing callbacks, gateway transport and job handlers."""

from typing import Any, Protocol

from src.features.jobs.domain.entities.job import AiJob


class AuthHeaders(Protocol):
    def __call__(self, method: str, target: str, body: bytes) -> dict[str, str]:
        """Define the callable port that signs an outbound HTTP request for method, target
        and body.

        Decouples GatewayClient from credential storage and signing implementation.
        """
        ...


class JobGateway(Protocol):
    def fetch_jobs(self) -> list[dict[str, Any]]:
        """Define the port that polls the gateway and returns raw ai-job dicts.

        Lets OutboundConsumer work with fake gateways in unit tests.
        """
        ...

    def deliver_result(self, result: dict[str, Any]) -> None:
        """Define the port that delivers one ai-job-result dict to the gateway.

        Separates result delivery from job fetching for independent retry handling.
        """
        ...


class JobHandler(Protocol):
    def handle(self, job: AiJob) -> dict[str, Any]:
        """Define the port that executes one claimed AiJob and returns its result dict.

        Isolates future LLM/Git execution (PTY-47+) from deduplication and delivery
        logic.
        """
        ...
