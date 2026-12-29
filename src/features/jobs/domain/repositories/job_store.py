"""JobStore Protocol port for idempotent claims, results, cooldowns and open PR tracking."""

from datetime import datetime
from typing import Any, Protocol


class JobStore(Protocol):
    def claim(self, job_id: str) -> bool:
        """Define the port for atomically claiming a job_id before running it.

        Returns True only for the first claim so duplicates are never executed twice.
        """
        ...

    def save_result(self, job_id: str, result: dict[str, Any]) -> None:
        """Define the port for persisting a job result in a pending-delivery state.

        Ensures results survive restarts until delivery is confirmed.
        """
        ...

    def pending_results(self) -> list[dict[str, Any]]:
        """Define the port for listing persisted results not yet delivered."""
        ...

    def mark_delivered(self, job_id: str) -> None:
        """Define the port for marking a job's result as successfully delivered.

        Prevents future redelivery attempts of completed results.
        """
        ...

    def set_cooldown(self, key: str, until: datetime) -> None:
        """Define the port for recording (or updating) a cooldown deadline per key.

        Supports governance windows that limit repeated diagnostics/fixes per subject.
        """
        ...

    def cooldown_until(self, key: str) -> datetime | None:
        """Define the port for reading the cooldown deadline of a key, if any."""
        ...

    def add_open_pr(self, repo: str, url: str) -> None:
        """Define the port for tracking an open pull request URL per repository.

        Idempotent by (repo, url) so counting open PRs cannot double-count retries.
        """
        ...

    def remove_open_pr(self, repo: str, url: str) -> None:
        """Define the port for removing a tracked pull request once closed or merged."""
        ...

    def count_open_prs(self, repo: str) -> int:
        """Define the port for counting currently tracked open PRs for a repository.

        Backs the open-PR cap required by governance rules.
        """
        ...
