"""Durable SQLite worker. Each task runs in a bounded child process, separate from the HTTP server."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from typing import Any

from src.api import checks, job_queue
from src.api.db import DEFAULT_DB_URL, init_db, make_engine, make_session_factory
from src.api.models import AuthCredential, JobTask


def start_worker(db_url: str) -> subprocess.Popen:
    """Start a supervised worker for a persistent SQLite database, with no recursive web-worker startup."""
    if db_url in ("sqlite://", "sqlite:///:memory:"):
        raise ValueError("Durable jobs require a file database; use explicit inline mode for isolated tests")
    env = {**os.environ, "LABELLENS_JOB_MODE": "external"}
    return subprocess.Popen([sys.executable, "-m", "src.api.worker", "--db-url", db_url], env=env)


def stop_worker(process: subprocess.Popen) -> None:
    """Give the worker time to terminate its active child and preserve queued tasks for restart."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


class WorkerSupervisor:
    """Restart a dead delivery process while keeping all accepted tasks in the shared database."""

    def __init__(self, db_url: str) -> None:
        """Launch the worker and a small process monitor tied to the web application's lifespan."""
        self.db_url = db_url
        self.stopping = threading.Event()
        self.process = start_worker(db_url)
        self.thread = threading.Thread(target=self._monitor, daemon=True, name="labellens-worker-monitor")
        self.thread.start()

    def _monitor(self) -> None:
        """Restart unexpected exits; queued work remains eligible and expired claims are reconciled."""
        while not self.stopping.wait(0.5):
            if self.process.poll() is not None:
                try:
                    self.process = start_worker(self.db_url)
                except OSError:
                    logging.getLogger(__name__).exception("Worker restart failed; retrying in 0.5 seconds")

    def close(self) -> None:
        """Stop monitoring before stopping the worker, preventing an accidental shutdown restart."""
        self.stopping.set()
        self.thread.join(timeout=2)
        stop_worker(self.process)


def execute(app: Any, task: JobTask) -> None:
    """Dispatch only the fixed set of application operations; queue payloads never name Python callables."""
    from src.api import artwork, ask_jobs, live_jobs, printverify, public_scans, scans
    from src.api.models import User
    from src.checker.settings import CheckerSettings, RetrievalSettings

    p, job_id = task.payload, task.job_id
    with app.state.session_factory() as session:
        row = checks.latest_job(session, job_id)
        if app.state.auth_settings.mode == "secure" and row.created_by not in ("anonymous", "public"):
            credential = session.get(AuthCredential, row.created_by)
            user = session.get(User, row.created_by)
            if credential is None or credential.disabled or user is None:
                raise PermissionError("The queued account is no longer enabled")
            if task.operation in ("scan", "generate") and user.role not in ("editor", "admin"):
                raise PermissionError("The queued account no longer has write access")
    if task.operation == "scan":
        scans.run_scan_job(app, job_id, p["scan_id"], p["user_id"])
    elif task.operation == "generate":
        artwork.run_generate_job(app, job_id, job_queue.decode_plan(p["plan"]))
    elif task.operation == "check":
        settings = CheckerSettings(**{**p["settings"], "retrieval": RetrievalSettings(**p["settings"]["retrieval"])})
        checks.run_check_job(app, job_id, p["kind"], p["version_id"], p["user_id"], settings)
    elif task.operation == "print_verify":
        printverify.run_verify_job(app, job_id, **p)
    elif task.operation == "public_scan":
        public_scans.try_acquire()
        public_scans.run_job(app, job_id, p["scan_id"])
    elif task.operation == "live_fetch":
        live_jobs.try_acquire()
        live_jobs.run_fetch_job(app, job_id, p["setid"], p["version"])
    elif task.operation == "ask":
        ask_jobs.run_ask_job(app, job_id, **p)
    else:
        raise ValueError("Unsupported queued operation")


async def run_task(db_url: str, job_id: str, owner: str) -> None:
    """Initialize real application services for exactly one claimed task, without starting another worker."""
    os.environ["LABELLENS_JOB_MODE"] = "external"
    from src.api.main import create_app

    app = create_app(db_url, seed=False)
    async with app.router.lifespan_context(app):
        with app.state.session_factory() as session:
            task = session.get(JobTask, job_id)
            if task is None or task.state != "running" or task.owner != owner or task.deadline <= time.time():
                raise RuntimeError("The task claim is no longer valid")
            # On Unix the child enforces its own deadline even if its supervising worker is killed.
            if hasattr(signal, "SIGALRM"):
                signal.signal(signal.SIGALRM, signal.SIG_DFL)
                signal.alarm(max(1, int(task.deadline - time.time())))
            execute(app, task)


def task_command(db_url: str, task: JobTask) -> list[str]:
    """Build a fixed worker command; user payloads are read from the database rather than the command line."""
    return [sys.executable, "-m", "src.api.worker", "--db-url", db_url,
            "--run-task", task.job_id, "--owner", task.owner]


def run_once(db_url: str, stop: threading.Event | None = None) -> bool:
    """Claim and bound one task, then record its terminal outcome even after a crash or timeout."""
    engine = make_engine(db_url)
    owner = uuid.uuid4().hex
    try:
        with make_session_factory(engine)() as session:
            job_queue.recover(session)
            task = job_queue.claim(session, owner)
            if task is None:
                return False
            error = None
            process = None
            try:
                process = subprocess.Popen(task_command(db_url, task),
                                           env={**os.environ, "LABELLENS_JOB_MODE": "external"})
                end = time.monotonic() + job_queue.TIMEOUTS[task.operation]
                while process.poll() is None:
                    if time.monotonic() >= end or (stop and stop.is_set()):
                        error = "The worker was stopped or the job exceeded its runtime limit. Retry the job."
                        stop_worker(process)
                        break
                    time.sleep(0.1)
                if process.returncode:
                    error = error or "The job process stopped unexpectedly. Retry the job."
            except Exception as failure:
                error = f"The job process could not run ({type(failure).__name__}). Retry the job."
            finally:
                if process is not None and process.poll() is None:
                    stop_worker(process)
                job_queue.finish(session, task.job_id, owner, error)
            return True
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    """Poll durable tasks until stopped, or execute one already claimed child task."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-url", default=os.environ.get("LABELLENS_DB_URL", DEFAULT_DB_URL))
    parser.add_argument("--run-task")
    parser.add_argument("--owner")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    if args.run_task:
        asyncio.run(run_task(args.db_url, args.run_task, args.owner))
        return 0
    engine = make_engine(args.db_url)
    init_db(engine)
    engine.dispose()
    stop = threading.Event()

    def request_stop(_signal: int, _frame: Any) -> None:
        """Ask the polling loop to terminate its active child before exiting."""
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    while not stop.is_set():
        worked = run_once(args.db_url, stop)
        if args.once:
            return 0
        if not worked:
            stop.wait(0.25)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
