"""Persistent, bounded task delivery; process death never silently replays a label mutation."""
from __future__ import annotations

import base64
import os
import time
from collections.abc import Callable
from dataclasses import asdict, fields
from typing import Any

from fastapi import BackgroundTasks
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from src.api import checks
from src.api.errors import ApiError
from src.api.models import AskResult, GeneratedArtwork, JobTask, PrintVerification, PublicScan, Scan

CAPACITY = 16
LIMITED = {"public_scan": 2, "live_fetch": 2}
TIMEOUTS = {"scan": 180, "generate": 180, "check": 180, "print_verify": 180,
            "public_scan": 90, "live_fetch": 600, "ask": 240}


def mode() -> str:
    """Select durable work by default; inline mode is explicit and intended for isolated tests."""
    value = os.getenv("LABELLENS_JOB_MODE", "durable")
    if value not in ("durable", "external", "inline"):
        raise ValueError("LABELLENS_JOB_MODE must be durable, external or inline")
    return value


def enqueue(session: Session, job_id: str, operation: str, payload: dict[str, Any]) -> None:
    """Persist work before its HTTP acknowledgement and atomically enforce shared queue capacity."""
    # Serialize admission with a SQLite write lock, including the capacity check.
    if session.new or session.dirty or session.deleted:
        raise RuntimeError("Queue admission requires committed business records")
    session.rollback()
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    active = JobTask.state.in_(("queued", "running"))
    count = session.scalar(select(func.count()).select_from(JobTask).where(active)) or 0
    kind_count = session.scalar(select(func.count()).select_from(JobTask).where(
        active, JobTask.operation == operation,
    )) or 0
    if count >= CAPACITY or kind_count >= LIMITED.get(operation, CAPACITY):
        session.rollback()
        checks.advance_job(session, job_id, "failed", 1.0,
                           error={"error": "busy", "message": "The job queue is full. Try again later."})
        raise ApiError(429, "busy", "The job queue is full. Try again later.")
    if operation not in TIMEOUTS:
        session.rollback()
        raise ValueError(f"Unknown queued operation {operation}")
    session.add(JobTask(job_id=job_id, operation=operation, payload=payload, state="queued", created_at=time.time()))
    session.commit()


def dispatch(
    app: Any, background: BackgroundTasks, session: Session, job_id: str, operation: str,
    payload: dict[str, Any], function: Callable[..., None], *args: Any,
) -> None:
    """Use synchronous test fixtures only when requested; normal requests durably enqueue their work."""
    if mode() == "inline":
        background.add_task(function, app, job_id, *args)
        return
    try:
        enqueue(session, job_id, operation, payload)
    finally:
        # The database admission limit replaces process-local request slots. The worker balances its own slot.
        if operation == "public_scan":
            from src.api.public_scans import release

            release()
        elif operation == "live_fetch":
            from src.api.live_jobs import release

            release()


def claim(session: Session, owner: str, now: float | None = None) -> JobTask | None:
    """Atomically claim one queued row, so separate worker processes cannot execute the same task."""
    now = time.time() if now is None else now
    session.rollback()
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    task = session.scalars(select(JobTask).where(JobTask.state == "queued").order_by(JobTask.created_at)).first()
    if task is None:
        session.rollback()
        return None
    result = session.execute(update(JobTask).where(
        JobTask.job_id == task.job_id, JobTask.state == "queued",
    ).values(state="running", owner=owner, deadline=now + TIMEOUTS[task.operation] + 15))
    session.commit()
    if result.rowcount != 1:
        return None
    session.refresh(task)
    return task


def committed_result(session: Session, task: JobTask) -> str | None:
    """Recover only results that explicitly name this task or its pinned generated version."""
    if task.operation == "generate":
        plan = task.payload.get("plan")
        if not isinstance(plan, dict) or not plan.get("artwork_id") or not plan.get("version_id"):
            return None
        row = session.scalars(select(GeneratedArtwork).where(
            GeneratedArtwork.artwork_id == plan["artwork_id"], GeneratedArtwork.version_id == plan["version_id"],
        )).first()
        return f"/artworks/{row.artwork_id}" if row else None
    if task.operation in ("scan", "public_scan"):
        model = Scan if task.operation == "scan" else PublicScan
        key = task.payload.get("scan_id")
        if not isinstance(key, str):
            return None
        row = session.scalars(select(model).where(model.scan_id == key).order_by(model.seq.desc())).first()
        prefix = "/scans/" if model is Scan else "/public/scans/"
        return prefix + key if row and row.job_id == task.job_id and row.state == "done" else None
    if task.operation == "ask":
        row = session.scalars(select(AskResult).where(AskResult.job_id == task.job_id)).first()
        return f"/jobs/{task.job_id}" if row else None
    if task.operation == "print_verify":
        row = session.scalars(select(PrintVerification).where(PrintVerification.job_id == task.job_id)).first()
        return f"/print-verifications/{row.verification_id}" if row else None
    return None


def finish(session: Session, job_id: str, owner: str, error: str | None = None) -> None:
    """Finalize delivery, preserving already committed business success across a worker crash."""
    task = session.get(JobTask, job_id)
    if task is None or task.owner != owner or task.state != "running":
        return
    latest = checks.latest_job(session, job_id)
    if latest is not None and latest.state not in ("done", "failed"):
        result_url = committed_result(session, task)
        if result_url:
            checks.advance_job(session, job_id, "done", 1.0, result_url=result_url)
        else:
            checks.advance_job(session, job_id, "failed", 1.0, error={
                "error": "job_interrupted",
                "message": error or "The worker stopped before completing this job. Retry it.",
            })
    latest = checks.latest_job(session, job_id)
    task.state = "done" if latest and latest.state == "done" else "failed"
    session.commit()


def recover(session: Session, now: float | None = None) -> int:
    """End expired claims explicitly; never replay uncertain artwork changes automatically."""
    now = time.time() if now is None else now
    stale = session.scalars(select(JobTask).where(JobTask.state == "running", JobTask.deadline < now)).all()
    for task in stale:
        finish(session, task.job_id, task.owner, "The worker was interrupted or exceeded its deadline. Retry the job.")
    return len(stale)


def encode_plan(plan: Any) -> dict[str, Any]:
    """Store the exact prepared draft as JSON, with embedded image bytes encoded explicitly, never pickled."""
    result = {field.name: getattr(plan, field.name) for field in fields(plan) if field.name != "revision"}
    revision = {field.name: getattr(plan.revision, field.name) for field in fields(plan.revision)
                if field.name not in ("record", "label")}
    label = asdict(plan.revision.label)
    for element in label["elements"]:
        element["png"] = base64.b64encode(element["png"]).decode("ascii")
    revision.update(record=plan.revision.record.model_dump(mode="json"), label=label)
    result["revision"] = revision
    return result


def decode_plan(payload: dict[str, Any]) -> Any:
    """Reconstruct only the known draft types, keeping version identity, layout and barcode bytes unchanged."""
    from src.api.artwork import Plan
    from src.api.engine import Revision
    from src.common.schemas import ProductRecord
    from src.export.label_model import Element, Label

    data = payload["revision"]
    label_data = data["label"]
    elements = tuple(Element(**{**element, "png": base64.b64decode(element["png"], validate=True),
                                "bbox_mm": tuple(element["bbox_mm"]), "matrix": tuple(element["matrix"])})
                     for element in label_data["elements"])
    label = Label(**{**label_data, "elements": elements,
                     "review_boxes": tuple(tuple(box) for box in label_data["review_boxes"])})
    revision = Revision(**{**data, "record": ProductRecord.model_validate(data["record"]), "label": label,
                           "change_log": tuple(data["change_log"])})
    return Plan(**{**payload, "revision": revision})
