"""End-to-end and unit tests for consumer dedup, delivery retry, backoff and revocation pause."""

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from src.core.config.settings import HubSettings
from src.core.container.container import build_hub
from src.core.database.sqlite import Database
from src.features.jobs.application.services.outbound_consumer import OutboundConsumer
from src.features.jobs.domain.entities.job import AiJob
from src.features.jobs.infrastructure.external_services.gateway_client import GatewayClient
from src.features.jobs.infrastructure.persistence.sqlite_job_store import SQLiteJobStore
from src.shared.domain.exceptions.transport import (
    RevokedInstallationError,
    TransientRequestError,
)
from tests.support import (
    CertificateAuthority,
    MockServer,
    assert_valid_pitaiya_signature,
    parse_csr,
)

TOKEN = "enrollment-token-abcdef"
API_KEY = "api-key-0123456789abcdef0123456789"


def job_payload(job_id: str, kind: str = "alert_diagnostic") -> dict[str, Any]:
    """Build a schema_version=1 ai-job fixture with alert (default) or debt body depending
    on kind.

    Produces valid contract-shaped jobs so tests exercise realistic payloads.
    """
    payload: dict[str, Any] = {
        "schema_version": 1,
        "job_id": job_id,
        "kind": kind,
        "service_id": "payments",
        "repo": "acme/payments",
        "org_killswitch": "diagnose",
    }
    if kind == "alert_diagnostic":
        payload["alert"] = {
            "name": "error-rate-anomaly",
            "criticality": "high",
            "started_at": "2026-12-27T10:00:00Z",
        }
    else:
        payload["debt"] = {
            "fingerprint": "payments:todo:src/charge.go",
            "title": "TODO in retry",
            "severity": "high",
        }
    return payload


class RecordingHandler:
    def __init__(self, on_call: Any = None) -> None:
        """Initialize an empty call log and optional callback run on every handled job.

        The callback lets tests trigger stop events mid-handling.
        """
        self.calls: list[str] = []
        self._on_call = on_call

    def handle(self, job: AiJob) -> dict[str, Any]:
        """Record job.job_id, run the optional on_call hook and return a fixed skipped
        result.

        Provides a deterministic JobHandler double to assert execution count.
        """
        self.calls.append(job.job_id)
        if self._on_call is not None:
            self._on_call(job)
        return {
            "schema_version": 1,
            "job_id": job.job_id,
            "status": "skipped",
            "reason": "handled by stub",
        }


class FakeGateway:
    def __init__(self) -> None:
        """Initialize scripted queues for poll/deliver outcomes and counters of calls and
        deliveries.

        Enables tests to script exact sequences of results and exceptions without HTTP.
        """
        self.poll_script: list[Any] = []
        self.deliver_script: list[Any] = []
        self.poll_calls = 0
        self.delivered: list[dict[str, Any]] = []

    def fetch_jobs(self) -> list[dict[str, Any]]:
        """Increment poll_calls, pop the next scripted poll item (or return []) and raise
        it if it is an Exception.

        Simulates transient errors, revocation errors and job batches deterministically.
        """
        self.poll_calls += 1
        item = self.poll_script.pop(0) if self.poll_script else []
        if isinstance(item, Exception):
            raise item
        return item

    def deliver_result(self, result: dict[str, Any]) -> None:
        """Record result in delivered and raise the next scripted deliver item if it is an
        Exception.

        Simulates delivery-only transient or permanent failures without re-running
        handlers.
        """
        self.delivered.append(result)
        if self.deliver_script:
            item = self.deliver_script.pop(0)
            if isinstance(item, Exception):
                raise item


def _rfc3339(value: datetime) -> str:
    """Format a datetime as an ISO 8601 string with Z suffix instead of +00:00."""
    return value.isoformat().replace("+00:00", "Z")


class FullStackServer:
    """Serves provider enrollment/renewal and the job gateway on one HTTP server."""

    def __init__(
        self,
        *,
        poll_script: list[tuple[int, Any]] | None = None,
        result_script: list[tuple[int, Any]] | None = None,
        renew_after_past: bool = False,
        renew_status: int = 200,
        custom_jobs_path: str = "/v1/ai-jobs",
        custom_results_path: str = "/v1/ai-jobs/results",
    ) -> None:
        """Initialize the test CA, scripted poll/result HTTP replies, renewal behavior and
        custom job paths.

        Also records api_key values seen by stub endpoints so tests can assert
        enrollment occurred.
        """
        self.ca = CertificateAuthority()
        self.poll_script = poll_script if poll_script is not None else [(204, None)]
        self.result_script = result_script or [(200, {"status": "ok"})]
        self.renew_after_past = renew_after_past
        self.renew_status = renew_status
        self.custom_jobs_path = custom_jobs_path
        self.custom_results_path = custom_results_path
        self.api_keys_seen: list[str] = []

    def _next(self, script: list[tuple[int, Any]]) -> tuple[int, Any]:
        """Pop the next scripted reply when more than one remain, otherwise repeat the last
        reply.

        Keeps sticky responses (like constant 401s) active across repeated polls.
        """
        if len(script) > 1:
            return script.pop(0)
        return script[0]

    def __call__(
        self, method: str, target: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, Any]:
        """Handle enrollment, renewal, job poll and result POST routes with realistic
        contract responses.

        Signs certificates for incoming CSRs, honors scripted poll/result statuses and
        asserts the expected API key header on gateway endpoints.
        """
        path = target.split("?", 1)[0]
        if path == "/v1/enrollments":
            data = json.loads(body)
            pub = parse_csr(data["csr"]).public_key()
            assert isinstance(pub, ec.EllipticCurvePublicKey)
            now = datetime.now(UTC)
            renew_after = (
                now - timedelta(days=1) if self.renew_after_past else now + timedelta(days=5)
            )
            self.api_keys_seen.append(API_KEY)
            return 201, {
                "schema_version": 1,
                "certificate": self.ca.issue(pub),
                "chain": self.ca.pem,
                "expires_at": _rfc3339(now + timedelta(days=7)),
                "renew_after": _rfc3339(renew_after),
                "api_key": API_KEY,
            }
        if path == "/v1/renewals":
            if self.renew_status != 200:
                return self.renew_status, {"error": "unauthorized"}
            data = json.loads(body)
            pub = parse_csr(data["csr"]).public_key()
            assert isinstance(pub, ec.EllipticCurvePublicKey)
            now = datetime.now(UTC)
            return 200, {
                "schema_version": 1,
                "certificate": self.ca.issue(pub),
                "chain": self.ca.pem,
                "expires_at": _rfc3339(now + timedelta(days=7)),
                "renew_after": _rfc3339(now + timedelta(days=5)),
            }
        if method == "GET" and path == self.custom_jobs_path:
            assert headers.get("Pitaiya-Api-Key") == API_KEY
            return self._next(self.poll_script)
        if method == "POST" and path == self.custom_results_path:
            assert headers.get("Pitaiya-Api-Key") == API_KEY
            return self._next(self.result_script)
        return 404, {"error": "not found"}


def _settings(base_url: str, db_path: Path, **overrides: Any) -> HubSettings:
    """Build HubSettings pointing both provider and gateway at base_url with fast poll
    intervals.

    Merges overrides (paths, audience, etc.) so individual tests customize only what
    they assert.
    """
    values: dict[str, Any] = {
        "provider_url": base_url,
        "gateway_url": base_url,
        "enrollment_token": TOKEN,
        "sqlite_path": str(db_path),
        "poll_interval_seconds": 0.01,
    }
    values.update(overrides)
    return HubSettings(**values)


def test_end_to_end_dedup_and_signed_requests_on_custom_paths(tmp_path: Path) -> None:
    """Run two full consumer cycles against a mock HTTP server with duplicate job_ids and
    custom paths.

    Verifies claim dedup (job-1 handled once), signed GET/POST requests on the
    configured paths with audience ms-ai-hub, and that delivered results leave no
    pending rows.
    """
    jobs_path = "/v1/ai-jobs?limit=5"
    results_path = "/v1/ai-jobs/results"
    stub = FullStackServer(
        poll_script=[
            (200, {"jobs": [job_payload("job-1"), job_payload("job-1"), job_payload("job-2")]}),
            (200, {"jobs": [job_payload("job-1")]}),
        ],
        custom_jobs_path="/v1/ai-jobs",
    )
    with MockServer(stub) as server:
        settings = _settings(
            server.url,
            tmp_path / "state" / "hub.sqlite3",
            jobs_path=jobs_path,
            results_path=results_path,
        )
        handler = RecordingHandler()
        hub = build_hub(settings, handler=handler)
        try:
            hub.consumer.run_once()
            hub.consumer.run_once()
        finally:
            hub.close()

        assert handler.calls == ["job-1", "job-2"]
        assert stub.api_keys_seen  # enrolled before polling
        result_posts = [
            r for r in server.requests if r.method == "POST" and r.target == results_path
        ]
        assert len(result_posts) == 2
        for post in result_posts:
            assert_valid_pitaiya_signature(
                post.headers,
                audience="ms-ai-hub",
                method="POST",
                target=results_path,
                body=post.body,
            )
        poll_gets = [r for r in server.requests if r.method == "GET"]
        assert poll_gets and all(r.target == jobs_path for r in poll_gets)
        assert_valid_pitaiya_signature(
            poll_gets[0].headers,
            audience="ms-ai-hub",
            method="GET",
            target=jobs_path,
            body=b"",
        )
        assert not server.errors

        job_store = SQLiteJobStore(Database(tmp_path / "state" / "hub.sqlite3"))
        assert job_store.pending_results() == []
        assert job_store.claim("job-1") is False


def test_poll_accepts_204_bare_list_and_envelope(tmp_path: Path) -> None:
    """Feed 204, bare-list and {"jobs": []} poll responses through a real hub.

    Verifies GatewayClient envelope flexibility is wired end to end and only the valid
    job runs.
    """
    stub = FullStackServer(
        poll_script=[
            (204, None),
            (200, [job_payload("job-9")]),
            (200, {"jobs": []}),
        ]
    )
    with MockServer(stub) as server:
        handler = RecordingHandler()
        hub = build_hub(_settings(server.url, tmp_path / "hub.sqlite3"), handler=handler)
        try:
            hub.consumer.run_once()
            hub.consumer.run_once()
            hub.consumer.run_once()
        finally:
            hub.close()
        assert handler.calls == ["job-9"]


def test_run_forever_processes_job_once_across_restart(tmp_path: Path) -> None:
    """Stop run_forever after the first handled job, then open a second hub on the same
    SQLite file.

    Confirms SQLite claim deduplication survives a simulated process restart.
    """
    db_path = tmp_path / "hub.sqlite3"
    stub = FullStackServer(poll_script=[(200, [job_payload("job-rt")])])
    with MockServer(stub) as server:
        stop = threading.Event()
        handler = RecordingHandler(on_call=lambda _job: stop.set())
        hub = build_hub(_settings(server.url, db_path), handler=handler)
        try:
            hub.consumer.run_forever(stop)
        finally:
            hub.close()
        assert handler.calls == ["job-rt"]

        second_handler = RecordingHandler()
        hub2 = build_hub(_settings(server.url, db_path), handler=second_handler)
        try:
            hub2.consumer.run_once()
        finally:
            hub2.close()
        assert second_handler.calls == []


def test_transient_delivery_failure_retries_only_delivery(tmp_path: Path) -> None:
    """Script two transient delivery failures before a successful POST and step run_once
    three times.

    Proves only result delivery is retried (handler ran once), backoff sleeps are [0.5,
    1.0] and the stored result is marked delivered at the end.
    """
    store = SQLiteJobStore(Database(tmp_path / "jobs.sqlite3"))
    gateway = FakeGateway()
    gateway.poll_script = [[job_payload("job-1")]]
    gateway.deliver_script = [
        TransientRequestError("503"),
        TransientRequestError("connection reset"),
        None,
    ]
    sleeps: list[float] = []
    handler = RecordingHandler()
    consumer = OutboundConsumer(
        store,
        gateway,
        handler,
        sleep=sleeps.append,
        random_value=lambda: 0.0,
        backoff_base=1.0,
        backoff_max=60.0,
    )

    consumer.run_once()
    assert store.pending_results() != []
    consumer.run_once()
    consumer.run_once()

    assert handler.calls == ["job-1"]
    assert len(gateway.delivered) == 3
    assert len({json.dumps(r, sort_keys=True) for r in gateway.delivered}) == 1
    assert store.pending_results() == []
    assert sleeps[:2] == [0.5, 1.0]


def test_backoff_is_exponential_with_jitter_and_resets_after_success(tmp_path: Path) -> None:
    """Drive consecutive transient poll failures then a success, and check sleeps with
    min/max jitter.

    Verifies exponential growth, reset of the attempt counter after success, and the
    backoff_max cap.
    """
    store = SQLiteJobStore(Database(tmp_path / "jobs.sqlite3"))
    gateway = FakeGateway()
    gateway.poll_script = [
        TransientRequestError("down 1"),
        TransientRequestError("down 2"),
        TransientRequestError("down 3"),
        TransientRequestError("down 4"),
        [],
        TransientRequestError("down again"),
    ]
    sleeps: list[float] = []
    consumer = OutboundConsumer(
        store,
        gateway,
        RecordingHandler(),
        sleep=sleeps.append,
        random_value=lambda: 0.0,
        backoff_base=2.0,
        backoff_max=100.0,
    )
    for _ in range(6):
        consumer.run_once()

    assert sleeps == [1.0, 2.0, 4.0, 8.0, 1.0]

    jitter_values: list[float] = []
    capped = OutboundConsumer(
        SQLiteJobStore(Database(tmp_path / "capped.sqlite3")),
        gateway,
        RecordingHandler(),
        sleep=jitter_values.append,
        random_value=lambda: 1.0,
        backoff_base=10.0,
        backoff_max=30.0,
    )
    gateway.poll_script = [TransientRequestError("x") for _ in range(3)]
    for _ in range(3):
        capped.run_once()
    assert jitter_values == [15.0, 30.0, 45.0]


@pytest.mark.parametrize("status", [401, 403])
def test_poll_401_or_403_pauses_loop_with_clear_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, status: int
) -> None:
    """Return the parametrized 401/403 status on poll and run run_forever without a preset
    stop.

    Asserts run_forever exits after one poll and logs a paused/revoked error message.
    """
    stub = FullStackServer(poll_script=[(status, {"error": "unauthorized"})])
    with MockServer(stub) as server:
        hub = build_hub(_settings(server.url, tmp_path / "hub.sqlite3"))
        try:
            with caplog.at_level(logging.ERROR, logger="ms_ai_hub.consumer"):
                hub.consumer.run_forever(threading.Event())
        finally:
            hub.close()

        polls = [r for r in server.requests if r.method == "GET"]
        assert len(polls) == 1
        assert any("paused" in rec.message and "revoked" in rec.message for rec in caplog.records)


def test_delivery_403_pauses_loop_without_retry_or_rerun(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Script a 403 response to result delivery and run run_forever.

    Verifies no redelivery retry, no re-execution of the job and immediate pause with a
    log.
    """
    stub = FullStackServer(
        poll_script=[(200, [job_payload("job-1")])],
        result_script=[(403, {"error": "forbidden"})],
    )
    with MockServer(stub) as server:
        handler = RecordingHandler()
        hub = build_hub(_settings(server.url, tmp_path / "hub.sqlite3"), handler=handler)
        try:
            with caplog.at_level(logging.ERROR, logger="ms_ai_hub.consumer"):
                hub.consumer.run_forever(threading.Event())
        finally:
            hub.close()

        posts = [r for r in server.requests if r.method == "POST" and "/results" in r.target]
        polls = [r for r in server.requests if r.method == "GET"]
        assert len(posts) == 1
        assert len(polls) == 1
        assert handler.calls == ["job-1"]
        assert "paused" in caplog.text


def test_revocation_during_renewal_pauses_before_polling(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Force renew_after into the past and return 401 on renewal, then run run_forever.

    Confirms revocation during credential maintenance stops the cycle before any job
    poll.
    """
    stub = FullStackServer(renew_after_past=True, renew_status=401)
    with MockServer(stub) as server:
        hub = build_hub(_settings(server.url, tmp_path / "hub.sqlite3"))
        try:
            with caplog.at_level(logging.ERROR, logger="ms_ai_hub.consumer"):
                hub.consumer.run_forever(threading.Event())
        finally:
            hub.close()

        polls = [r for r in server.requests if r.method == "GET"]
        renewals = [r for r in server.requests if r.target == "/v1/renewals"]
        assert len(renewals) == 1
        assert len(polls) == 0
        assert "paused" in caplog.text and "revoked" in caplog.text


def test_consumer_stops_on_revoked_exception_from_before_cycle(tmp_path: Path) -> None:
    """Pass a before_cycle hook that raises RevokedInstallationError and assert run_once
    propagates it.

    Verifies consumer-level handling of revoked maintenance callbacks independent of
    HTTP.
    """

    def revoke() -> None:
        """Raise RevokedInstallationError("401") to simulate a refused maintenance hook."""
        raise RevokedInstallationError("401")

    consumer = OutboundConsumer(
        SQLiteJobStore(Database(tmp_path / "j.sqlite3")),
        FakeGateway(),
        RecordingHandler(),
        before_cycle=revoke,
    )
    with pytest.raises(RevokedInstallationError):
        consumer.run_once()


def test_gateway_client_signs_with_configured_audience(tmp_path: Path) -> None:
    """Wire a GatewayClient with audience custom-gateway and custom poll path against a
    verifying stub.

    Confirms signing audience and target include the configured path/query so custom
    gateways work.
    """
    seen: list[tuple[str, bytes]] = []
    enroll = FullStackServer()

    def _check(method: str, target: str, headers: dict[str, str], body: bytes) -> tuple[int, Any]:
        """Route enrollment to the shared stub and verify PITAIYA-SIG-V1 signatures for
        custom-gateway on other calls.

        Records verified (method, body) tuples so the test can assert exactly one poll
        occurred.
        """
        if target == "/v1/enrollments":
            return enroll(method, target, headers, body)
        seen.append((method, body))
        assert_valid_pitaiya_signature(
            headers,
            audience="custom-gateway",
            method=method,
            target=target,
            body=body,
        )
        return 200, []

    with MockServer(_check) as server:
        hub = build_hub(_settings(server.url, tmp_path / "s.sqlite3", audience="custom-gateway"))
        client = GatewayClient(
            server.url,
            "/custom/poll?a=1",
            "/custom/results",
            lambda method, target, body: hub.credentials.signed_headers(
                "custom-gateway", method, target, body
            ),
        )
        try:
            assert client.fetch_jobs() == []
        finally:
            client.close()
            hub.close()
        assert seen == [("GET", b"")]
