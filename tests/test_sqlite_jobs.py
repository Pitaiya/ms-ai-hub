"""Tests for SQLite job claim atomicity, pending delivery state, cooldowns and open PR counts."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.core.database.sqlite import Database
from src.features.jobs.infrastructure.persistence.sqlite_job_store import SQLiteJobStore


def test_claim_is_atomic_and_survives_reopen(tmp_path: Path) -> None:
    """Claim job-1 twice and from a reopened SQLiteJobStore on the same file.

    Verifies claim succeeds once and deduplication persists on disk.
    """
    db_path = tmp_path / "state" / "jobs.sqlite3"
    store = SQLiteJobStore(Database(db_path))

    assert store.claim("job-1") is True
    assert store.claim("job-1") is False

    reopened = SQLiteJobStore(Database(db_path))
    assert reopened.claim("job-1") is False
    assert reopened.claim("job-2") is True


def test_results_stay_pending_until_marked_delivered(tmp_path: Path) -> None:
    """Save a result for a claimed job, read it from a reopened store and then mark it
    delivered.

    Confirms pending_delivery state survives reopen until explicitly marked delivered.
    """
    db_path = tmp_path / "jobs.sqlite3"
    store = SQLiteJobStore(Database(db_path))
    result = {"schema_version": 1, "job_id": "job-1", "status": "skipped", "reason": "test"}

    assert store.claim("job-1") is True
    assert store.pending_results() == []
    store.save_result("job-1", result)
    assert store.pending_results() == [result]
    assert SQLiteJobStore(Database(db_path)).pending_results() == [result]

    store.mark_delivered("job-1")
    assert store.pending_results() == []


def test_cooldown_windows_store_and_update_per_key(tmp_path: Path) -> None:
    """Set cooldowns for two keys, read them from a reopened store and overwrite one
    deadline.

    Verifies per-key persistence and upsert behavior of cooldown windows.
    """
    db_path = tmp_path / "jobs.sqlite3"
    store = SQLiteJobStore(Database(db_path))
    base = datetime(2026, 12, 28, 10, 0, tzinfo=UTC)
    until = base + timedelta(minutes=15)

    assert store.cooldown_until("payments:error-rate-anomaly") is None
    store.set_cooldown("payments:error-rate-anomaly", until)
    store.set_cooldown("other", until + timedelta(minutes=5))

    reopened = SQLiteJobStore(Database(db_path))
    assert reopened.cooldown_until("payments:error-rate-anomaly") == until
    assert reopened.cooldown_until("other") == until + timedelta(minutes=5)
    assert (reopened.cooldown_until("payments:error-rate-anomaly") or base) > (
        base + timedelta(minutes=5)
    )

    later = base + timedelta(minutes=30)
    store.set_cooldown("payments:error-rate-anomaly", later)
    assert store.cooldown_until("payments:error-rate-anomaly") == later


def test_open_prs_are_counted_per_repo_and_deduplicated_by_url(tmp_path: Path) -> None:
    """Insert duplicate and distinct PR URLs across two repos, then remove one after
    reopening the store.

    Confirms per-repo counting, URL deduplication and removal work as intended.
    """
    db_path = tmp_path / "jobs.sqlite3"
    store = SQLiteJobStore(Database(db_path))
    url_a1 = "https://github.com/acme/payments/pull/1"
    url_a2 = "https://github.com/acme/payments/pull/2"
    url_b1 = "https://github.com/acme/other/pull/1"

    store.add_open_pr("acme/payments", url_a1)
    store.add_open_pr("acme/payments", url_a1)
    store.add_open_pr("acme/payments", url_a2)
    store.add_open_pr("acme/other", url_b1)

    assert store.count_open_prs("acme/payments") == 2
    assert store.count_open_prs("acme/other") == 1

    reopened = SQLiteJobStore(Database(db_path))
    reopened.remove_open_pr("acme/payments", url_a1)
    assert reopened.count_open_prs("acme/payments") == 1
    assert reopened.count_open_prs("acme/other") == 1
