"""Composition root building Hub from settings and wiring concrete adapters."""

import httpx

from src.core.config.settings import HubSettings
from src.core.database.sqlite import Database
from src.core.security.crypto import ECDSAKeyGenerator
from src.core.security.signing import PitaiyaSigV1Signer
from src.features.identity.application.services.credential_manager import CredentialManager
from src.features.identity.infrastructure.external_services.provider_gateway import (
    HttpProviderGateway,
)
from src.features.identity.infrastructure.persistence.sqlite_credential_store import (
    SQLiteCredentialStore,
)
from src.features.jobs.application.ports import JobHandler
from src.features.jobs.application.services.outbound_consumer import (
    OutboundConsumer,
    UnconfiguredJobHandler,
)
from src.features.jobs.infrastructure.external_services.gateway_client import GatewayClient
from src.features.jobs.infrastructure.persistence.sqlite_job_store import SQLiteJobStore


class Hub:
    def __init__(
        self,
        credentials: CredentialManager,
        consumer: OutboundConsumer,
        *,
        provider_gateway: HttpProviderGateway,
        gateway_client: GatewayClient,
    ) -> None:
        """Store the credential manager, consumer and HTTP gateways owned by the hub.

        Keeps runtime components reachable from one object so close() can release their
        network resources together.
        """
        self.credentials = credentials
        self.consumer = consumer
        self._provider_gateway = provider_gateway
        self._gateway_client = gateway_client

    def close(self) -> None:
        """Close the HTTP clients of both the provider gateway and gateway client.

        Exists so callers (e.g. main() finally block) release sockets cleanly on
        shutdown.
        """
        self._provider_gateway.close()
        self._gateway_client.close()


def build_hub(
    settings: HubSettings,
    *,
    handler: JobHandler | None = None,
    client: httpx.Client | None = None,
) -> Hub:
    """Wire settings, SQLite stores, key generator, signer, HTTP gateways and consumer.

    Acts as the dependency-injection composition root so application and domain classes
    receive ports and never instantiate infrastructure themselves.
    """
    database = Database(settings.sqlite_path)
    credential_store = SQLiteCredentialStore(database)
    job_store = SQLiteJobStore(database)
    keys = ECDSAKeyGenerator()
    signer = PitaiyaSigV1Signer()
    http_client = client or httpx.Client()

    provider_gateway = HttpProviderGateway(
        settings.provider_url,
        signer,
        timeout=settings.request_timeout_seconds,
        client=http_client,
    )
    manager = CredentialManager(
        credential_store,
        provider_gateway,
        keys,
        signer,
        enrollment_token=settings.enrollment_token,
        kind=settings.kind,
        version=settings.version,
        cluster=settings.cluster,
    )

    def auth_headers(method: str, target: str, body: bytes) -> dict[str, str]:
        """Produce PITAIYA-SIG-V1 headers for the configured audience using stored
        credentials.

        Bridges GatewayClient to CredentialManager so gateway code stays unaware of
        certificate storage and signing details.
        """
        return manager.signed_headers(settings.audience, method, target, body)

    def maintain_credentials() -> None:
        """Ensure credentials exist (enrolling if needed) and renew them when due.

        Runs before each consumer cycle so jobs are polled with a valid certificate.
        """
        manager.current()
        manager.renew_if_due()

    gateway_client = GatewayClient(
        settings.gateway_url,
        settings.jobs_path,
        settings.results_path,
        auth_headers,
        timeout=settings.request_timeout_seconds,
        client=http_client,
    )
    consumer = OutboundConsumer(
        job_store,
        gateway_client,
        handler or UnconfiguredJobHandler(),
        before_cycle=maintain_credentials,
        backoff_base=settings.backoff_base_seconds,
        backoff_max=settings.backoff_max_seconds,
        poll_interval=settings.poll_interval_seconds,
    )
    return Hub(
        manager,
        consumer,
        provider_gateway=provider_gateway,
        gateway_client=gateway_client,
    )
