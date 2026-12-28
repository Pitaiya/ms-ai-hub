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
        self.credentials = credentials
        self.consumer = consumer
        self._provider_gateway = provider_gateway
        self._gateway_client = gateway_client

    def close(self) -> None:
        self._provider_gateway.close()
        self._gateway_client.close()


def build_hub(
    settings: HubSettings,
    *,
    handler: JobHandler | None = None,
    client: httpx.Client | None = None,
) -> Hub:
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
        return manager.signed_headers(settings.audience, method, target, body)

    def maintain_credentials() -> None:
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
