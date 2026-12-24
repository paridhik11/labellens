"""Durable delivery, atomic claims, crash recovery, bounded child processes and exact draft serialization."""
from __future__ import annotations

import json
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import BackgroundTasks

from src.api import checks, job_queue, worker
from src.api.db import init_db, make_engine, make_session_factory
from src.api.models import AskResult, JobTask


@pytest.fixture
def database(tmp_path: Path) -> Iterator[tuple[str, Any]]:
    """Use a real file database so persistence and cross-connection claiming are exercised."""
    url = f"sqlite:///{tmp_path / 'queue.db'}"
    engine = make_engine(url)
    init_db(engine)
    yield url, make_session_factory(engine)
    engine.dispose()


def queued(factory: Any, operation: str = "ask", payload: dict | None = None) -> str:
    """Create a committed job and a durable task that can be claimed after reopening the database."""
    with factory() as session:
        job = checks.new_job(session, operation, None, "anonymous")
        job_queue.enqueue(session, job.job_id, operation, payload or {})
        return job.job_id


def test_persistence_and_atomic_claim(database: tuple[str, Any]) -> None:
    """Two independent connections racing for persisted work must produce exactly one owner."""
    url, factory = database
    job_id = queued(factory)

    def take(owner: str) -> str | None:
        """Claim through a fresh engine, simulating a separate worker process connection."""
        engine = make_engine(url)
        try:
            with make_session_factory(engine)() as session:
                task = job_queue.claim(session, owner)
                return task.job_id if task else None
        finally:
            engine.dispose()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(take, ["worker-a", "worker-b"]))
    assert results.count(job_id) == 1 and results.count(None) == 1
    with factory() as session:
        assert session.get(JobTask, job_id).state == "running"


def test_expired_claim_fails_once_without_replaying(database: tuple[str, Any]) -> None:
    """Uncertain nonterminal work ends explicitly; it is never silently queued again."""
    _url, factory = database
    job_id = queued(factory, "check")
    with factory() as session:
        task = job_queue.claim(session, "dead-worker", now=1)
        assert task.job_id == job_id
        assert job_queue.recover(session, now=1000) == 1
        assert checks.latest_job(session, job_id).state == "failed"
        assert checks.latest_job(session, job_id).error["error"] == "job_interrupted"
        assert job_queue.recover(session, now=2000) == 0
        assert job_queue.claim(session, "other-worker") is None


@pytest.mark.parametrize("operation", ["generate", "scan", "public_scan"])
def test_malformed_task_can_be_reconciled(database: tuple[str, Any], operation: str) -> None:
    """Missing delivery payload fields cannot prevent expired work reaching a visible failure."""
    _url, factory = database
    job_id = queued(factory, operation)
    with factory() as session:
        job_queue.claim(session, "dead-worker", now=1)
        assert job_queue.recover(session, now=1000) == 1
        assert checks.latest_job(session, job_id).state == "failed"
        assert session.get(JobTask, job_id).state == "failed"


def test_committed_result_survives_crash_before_delivery_finish(database: tuple[str, Any]) -> None:
    """A result tied to this job is recovered instead of reporting failure or repeating the action."""
    _url, factory = database
    job_id = queued(factory)
    with factory() as session:
        job_queue.claim(session, "dead-worker", now=1)
        session.add(AskResult(job_id=job_id, payload={"answer": "stored test result"}, created_at="test"))
        session.commit()
        assert job_queue.recover(session, now=1000) == 1
        assert checks.latest_job(session, job_id).state == "done"
        assert session.get(JobTask, job_id).state == "done"


def test_queue_capacity_is_shared_and_rejection_is_terminal(
    database: tuple[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Backpressure is stored in the database and a rejected request does not leave a pending job."""
    _url, factory = database
    monkeypatch.setattr(job_queue, "CAPACITY", 1)
    queued(factory)
    with factory() as session:
        job = checks.new_job(session, "ask", None, "anonymous")
        with pytest.raises(Exception, match="queue is full"):
            job_queue.enqueue(session, job.job_id, "ask", {})
        assert checks.latest_job(session, job.job_id).state == "failed"


def test_durable_dispatch_does_not_depend_on_http_background_callback(
    database: tuple[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Durable delivery is committed even when the web response never runs its background callbacks."""
    _url, factory = database
    monkeypatch.setenv("LABELLENS_JOB_MODE", "external")
    background = BackgroundTasks()
    with factory() as session:
        job = checks.new_job(session, "ask", None, "anonymous")
        job_queue.dispatch(SimpleNamespace(), background, session, job.job_id, "ask", {}, print)
        assert background.tasks == []
        assert session.get(JobTask, job.job_id).state == "queued"
    monkeypatch.setenv("LABELLENS_JOB_MODE", "invalid")
    with pytest.raises(ValueError):
        job_queue.mode()


def test_child_timeout_is_terminated_and_visible(
    database: tuple[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Actually launch a stalled process and verify bounded termination and a stored failure."""
    url, factory = database
    job_id = queued(factory)

    def command(_url: str, _task: JobTask) -> list[str]:
        """Substitute a sleeping test process for the application child, preserving real process supervision."""
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    monkeypatch.setattr(worker, "task_command", command)
    monkeypatch.setitem(job_queue.TIMEOUTS, "ask", 0.2)
    started = time.monotonic()
    assert worker.run_once(url)
    assert time.monotonic() - started < 5
    with factory() as session:
        assert checks.latest_job(session, job_id).state == "failed"
        assert session.get(JobTask, job_id).state == "failed"


def test_real_child_failure_is_terminal(database: tuple[str, Any]) -> None:
    """A real isolated app child with malformed test work fails instead of leaving a perpetual queued job."""
    url, factory = database
    job_id = queued(factory, "scan", {"scan_id": "missing", "user_id": "missing"})
    assert worker.run_once(url)
    with factory() as session:
        assert checks.latest_job(session, job_id).state == "failed"
    assert not worker.run_once(url)


def test_supervisor_restarts_dead_worker_and_stops_cleanly(
    database: tuple[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kill the delivery process and observe its replacement, then shut down without a new orphan."""
    url, _factory = database
    supervisor = worker.WorkerSupervisor(url)
    original = worker.start_worker
    attempts = []

    def transient_start(db_url: str) -> Any:
        """Fail one spawn attempt to verify the monitor survives a transient operating system failure."""
        attempts.append(db_url)
        if len(attempts) == 1:
            raise OSError("simulated transient process limit")
        return original(db_url)

    monkeypatch.setattr(worker, "start_worker", transient_start)
    try:
        old = supervisor.process
        old.kill()
        old.wait(timeout=5)
        end = time.monotonic() + 5
        while supervisor.process is old and time.monotonic() < end:
            time.sleep(0.05)
        assert supervisor.process is not old and supervisor.process.poll() is None
        assert len(attempts) >= 2
    finally:
        supervisor.close()
    assert not supervisor.thread.is_alive() and supervisor.process.poll() is not None
    with pytest.raises(ValueError):
        worker.start_worker("sqlite://")


def test_draft_plan_round_trip_preserves_reference_and_bytes() -> None:
    """Persist the exact version/label snapshot using JSON without pickle or lossy image/matrix conversion."""
    pytest.importorskip("zxingcpp")
    from src.api.artwork import Plan
    from src.api.engine import Revision
    from src.common.schemas import ProductRecord
    from src.export.label_model import Element, Label, reference_sha256

    label = Label(100, 60, (Element("image", "image", (1, 2, 3, 4), png=b"test-image-bytes"),),
                  "test-version", "test-editor", "test reason", test_data=True)
    revision = Revision("KEEP", "test", None, {}, ProductRecord(product_id="test", name="Test"),
                        ({"field": "name"},), label, {})
    plan = Plan("art-test", "test-version", "chg-test", "lbl-test", "test", "test-editor", True, None,
                revision, {"action": "KEEP"}, [], 1, None, "tpl-test", 1, "https://example.org/test-version")
    encoded = json.loads(json.dumps(job_queue.encode_plan(plan)))
    decoded = job_queue.decode_plan(encoded)
    assert decoded == plan
    assert reference_sha256(decoded.revision.label) == reference_sha256(label)
    encoded["revision"]["label"]["elements"][0]["png"] = "invalid%%%"
    with pytest.raises(ValueError):
        job_queue.decode_plan(encoded)
