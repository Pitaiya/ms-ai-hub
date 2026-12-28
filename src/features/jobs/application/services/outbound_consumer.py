"""OutboundConsumer implementing claim-before-run, persisted result delivery, backoff and pause."""

import logging
import random
import threading
import time
from collections.abc import Callable
from typing import Any

from src.features.jobs.application.ports import JobGateway, JobHandler
from src.features.jobs.domain.entities.job import AiJob
from src.features.jobs.domain.repositories.job_store import JobStore
from src.shared.domain.exceptions.transport import (
    PermanentRequestError,
    RequestFailedError,
    RevokedInstallationError,
    TransientRequestError,
)


class UnconfiguredJobHandler:
    def handle(self, job: AiJob) -> dict[str, Any]:
        """Return a skipped ai-job-result explaining that no AI job handler is configured
        yet.

        Default placeholder used until LLM/Git handlers are wired in later tasks.
        """
        return {
            "schema_version": 1,
            "job_id": job.job_id,
            "status": "skipped",
            "reason": "no AI job handler configured",
        }


class OutboundConsumer:
    def __init__(
        self,
        store: JobStore,
        gateway: JobGateway,
        handler: JobHandler,
        *,
        sleep: Callable[[float], None] = time.sleep,
        random_value: Callable[[], float] = random.random,
        before_cycle: Callable[[], None] | None = None,
        backoff_base: float = 1.0,
        backoff_max: float = 60.0,
        poll_interval: float = 5.0,
        logger: logging.Logger | None = None,
    ) -> None:
        """Inject job store, gateway, handler, sleep/random functions, lifecycle hook and
        limits.

        Dependency injection of sleep and random_value makes backoff and retry tests
        fast and deterministic.
        """
        self._store = store
        self._gateway = gateway
        self._handler = handler
        self._sleep = sleep
        self._random_value = random_value
        self._before_cycle = before_cycle
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max
        self._poll_interval = poll_interval
        self._logger = logger or logging.getLogger("ms_ai_hub.consumer")
        self._attempt = 0

    def _next_backoff(self) -> float:
        """Compute min(backoff_max, backoff_base * 2**attempt) times a [0.5, 1.5) jitter
        factor and increment the consecutive-failure counter.

        Caps retry delay while spreading retries across time to avoid synchronized load
        spikes.
        """
        exponential = min(self._backoff_max, self._backoff_base * (2**self._attempt))
        self._attempt += 1
        return exponential * (0.5 + self._random_value())

    def _deliver(self, result: dict[str, Any]) -> bool:
        """Attempt to deliver one persisted result: mark delivered on 2xx, stop on
        permanent 4xx without retrying forever, sleep with backoff and return False on
        transient errors, and raise RevokedInstallationError on 401/403.

        Retries only delivery, never job execution, preserving idempotency.
        """
        job_id = str(result["job_id"])
        try:
            self._gateway.deliver_result(result)
        except RevokedInstallationError as exc:
            raise RevokedInstallationError(
                f"result delivery refused for job {job_id} (installation revoked or unauthorized)"
            ) from exc
        except TransientRequestError as exc:
            self._logger.warning("result delivery failed transiently for job %s: %s", job_id, exc)
            self._sleep(self._next_backoff())
            return False
        except PermanentRequestError as exc:
            self._logger.error("result delivery rejected permanently for job %s: %s", job_id, exc)
            return True

        self._store.mark_delivered(job_id)
        return True

    def _flush_pending(self) -> bool:
        """Deliver all persisted pending results in creation order, halting on the first
        transient failure so later results are not reordered past a failing gateway.

        Recovers undelivered work left behind by a crash or restart.
        """
        for result in self._store.pending_results():
            if not self._deliver(result):
                return False
        return True

    def run_once(self) -> None:
        """Execute one consumer cycle: before_cycle maintenance, flush pending deliveries,
        poll jobs, skip invalid payloads, atomically claim each job_id before calling
        the handler, persist the result and attempt delivery.

        Claim-before-run plus SQLite dedup guarantees a job_id is never executed twice;
        401/403 errors propagate as RevokedInstallationError to stop the loop.
        """
        if self._before_cycle is not None:
            try:
                self._before_cycle()
            except RevokedInstallationError as exc:
                raise RevokedInstallationError(
                    "certificate maintenance refused (installation revoked or unauthorized)"
                ) from exc
            except TransientRequestError as exc:
                self._logger.warning("certificate maintenance failed transiently: %s", exc)
                self._sleep(self._next_backoff())
                return
            except PermanentRequestError as exc:
                self._logger.error("certificate maintenance rejected: %s", exc)
                self._sleep(self._next_backoff())
                return

        if not self._flush_pending():
            return

        try:
            raw_jobs = self._gateway.fetch_jobs()
        except RevokedInstallationError as exc:
            raise RevokedInstallationError(
                "job poll refused (installation revoked or unauthorized, HTTP 401/403)"
            ) from exc
        except TransientRequestError as exc:
            self._logger.warning("job poll failed transiently, backing off: %s", exc)
            self._sleep(self._next_backoff())
            return
        except PermanentRequestError as exc:
            self._logger.error("job poll rejected: %s", exc)
            return

        self._attempt = 0
        for raw_job in raw_jobs:
            try:
                job = AiJob.from_dict(raw_job)
            except ValueError as exc:
                self._logger.warning("skipping invalid ai-job payload: %s", exc)
                continue

            if not self._store.claim(job.job_id):
                continue

            try:
                produced = self._handler.handle(job)
            except RequestFailedError:
                raise
            except Exception as exc:
                produced = {"status": "failed", "reason": f"job handler raised an error: {exc}"}

            result: dict[str, Any] = {**produced, "schema_version": 1, "job_id": job.job_id}
            self._store.save_result(job.job_id, result)
            self._deliver(result)

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        """Loop run_once with poll_interval waits until stop_event is set, logging and
        exiting cleanly on RevokedInstallationError (HTTP 401/403).

        Provides the long-running outbound worker entry behavior without busy-waiting.
        """
        stop = stop_event if stop_event is not None else threading.Event()
        self._logger.info("ms-ai-hub outbound consumer started")
        while not stop.is_set():
            try:
                self.run_once()
            except RevokedInstallationError as exc:
                self._logger.error(
                    "Outbound consumption paused: installation revoked or unauthorized"
                    " (HTTP 401/403). %s",
                    exc,
                )
                return
            stop.wait(self._poll_interval)
