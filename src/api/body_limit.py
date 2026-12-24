"""Bound upload bodies before multipart parsing can spool an unbounded file to disk."""
from __future__ import annotations

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.api import uploads
from src.api.errors import ApiError

FORM_OVERHEAD = 64 * 1024


class UploadBodyLimitMiddleware:
    """Buffer at most one capped upload body, then replay it to the multipart parser."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap the application without changing its lifespan or non-upload requests."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Reject an oversized declared or streamed upload before calling the application."""
        path = scope.get("path", "").rstrip("/")
        upload_path = path in ("/scans", "/public/scans") or (
            path.startswith("/label-versions/") and path.endswith("/print-verifications")
        )
        guarded_path = upload_path or path == "/auth/login"
        if scope["type"] != "http" or scope["method"] != "POST" or not guarded_path:
            await self.app(scope, receive, send)
            return
        limit = 4096 if path == "/auth/login" else uploads.MAX_BYTES + FORM_OVERHEAD
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isascii() and declared.isdigit():
            normalized = declared.lstrip("0") or "0"
            if len(normalized) > len(str(limit)) or int(normalized) > limit:
                await self._reject(scope, receive, send)
                return
        body = bytearray()
        disconnected = False
        while True:
            message = await receive()
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                await self._reject(scope, receive, send)
                return
            body.extend(chunk)
            if message["type"] == "http.disconnect":
                disconnected = True
                break
            if not message.get("more_body", False):
                break
        messages: list[Message] = [{"type": "http.request", "body": bytes(body), "more_body": disconnected}]
        if disconnected:
            messages.append({"type": "http.disconnect"})
        pending = iter(messages)

        async def replay() -> Message:
            """Return the bounded original request messages before delegating later disconnect reads."""
            message = next(pending, None)
            return message if message is not None else await receive()

        await self.app(scope, replay, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Keep the existing upload error envelope and 422 status for all upload routes."""
        if scope["path"].rstrip("/") == "/auth/login":
            error = ApiError(413, "request_too_large", "The login request is too large.")
        else:
            error = ApiError(
                422, "file_too_large", f"The upload is larger than {uploads.MAX_BYTES // (1024 * 1024)} MB.",
            )
        await JSONResponse(error.body(), status_code=error.status)(scope, receive, send)
