"""Request limits apply before multipart parsing, including streamed and print-verification uploads."""
from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from src.api import uploads
from src.api.body_limit import UploadBodyLimitMiddleware
from src.api.main import FORM_OVERHEAD, create_app
from src.api.models import Job


@pytest.mark.parametrize("path", ["/scans", "/public/scans", "/label-versions/test/print-verifications"])
@pytest.mark.parametrize("declared_size", [None, "1", "999999999"])
def test_upload_body_limit_stops_parsing_before_job_creation(
    path: str, declared_size: str | None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Count received bytes rather than trusting a supplied header or parsing a large multipart body."""
    monkeypatch.setattr(uploads, "MAX_BYTES", 128)
    def stream() -> Iterator[bytes]:
        """Provide an upload larger than the limit without relying on its declared size."""
        for _ in range(4):
            yield b"x" * (FORM_OVERHEAD + 128)

    headers = {"content-type": "multipart/form-data; boundary=test", "X-User-Id": "usr_demo_editor"}
    if declared_size is not None:
        headers["content-length"] = declared_size
    with TestClient(create_app("sqlite://", seed=True)) as client:
        response = client.post(path, content=stream(), headers=headers)
        assert response.status_code == 422
        assert response.json()["error"] == "file_too_large"
        with client.app.state.session_factory() as session:
            assert session.query(Job).count() == 0


def test_small_body_and_non_upload_requests_are_not_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ordinary requests still reach validation and the health endpoint after enabling upload limits."""
    monkeypatch.setattr(uploads, "MAX_BYTES", 128)
    with TestClient(create_app("sqlite://", seed=True)) as client:
        assert client.get("/health").json() == {"status": "ok"}
        response = client.post("/public/scans", content=b"small", headers={"content-type": "text/plain"})
        assert response.status_code == 422
        assert response.json()["error"] == "validation_error"


@pytest.mark.parametrize("oversize", [False, True])
def test_asgi_reader_bounds_stream_and_replays_body(oversize: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise actual ASGI chunks: stop before the tail on overflow and replay small bodies exactly."""
    monkeypatch.setattr(uploads, "MAX_BYTES", 128)
    chunks = [b"first", b"x" * (FORM_OVERHEAD + 128) if oversize else b"second", b"tail"]
    read = []
    sent = []
    downstream = []

    async def receive() -> Message:
        """Deliver successive chunks without having TestClient combine them into one message."""
        i = len(read)
        read.append(i)
        return {"type": "http.request", "body": chunks[i], "more_body": i < len(chunks) - 1}

    async def send(message: Message) -> None:
        """Record the middleware's error response for inspection."""
        sent.append(message)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        """Capture the bounded body received by the application."""
        downstream.append(await receive())

    scope: Scope = {"type": "http", "method": "POST", "path": "/public/scans", "headers": []}
    asyncio.run(UploadBodyLimitMiddleware(app)(scope, receive, send))
    if oversize:
        assert read == [0, 1] and downstream == []
        assert sent[0]["status"] == 422
    else:
        assert read == [0, 1, 2]
        assert downstream == [{"type": "http.request", "body": b"firstsecondtail", "more_body": False}]
