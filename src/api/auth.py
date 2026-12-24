"""Argon2 passwords and revocable, same-origin cookie sessions for the professional workspace."""
from __future__ import annotations

import hashlib
import secrets
import time
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from src.api.errors import ApiError
from src.api.models import AuthCredential, AuthSession, LoginThrottle, User
from src.api.store import get_user, record_audit
from src.common.config import AuthSettings

COOKIE = "labellens_session"
WINDOW_S = 15 * 60
PASSWORDS = PasswordHasher()
router = APIRouter(prefix="/auth", tags=["authentication"])


class LoginCreate(BaseModel):
    """A bounded login request; account provisioning is restricted to the server CLI."""

    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


def fingerprint(token: str) -> str:
    """Store a token fingerprint rather than a usable session cookie."""
    return hashlib.sha256(token.encode()).hexdigest()


def provision(session: Session, user_id: str, name: str, role: str, password: str) -> None:
    """Create/reset a local account with an Argon2 password and invalidate all prior sessions."""
    if not user_id or len(user_id) > 128 or not name or role not in ("editor", "reviewer", "admin"):
        raise ValueError("Provide a user id, name and editor/reviewer/admin role")
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password between 12 and 256 characters")
    user = session.get(User, user_id)
    if user is None:
        user = User(user_id=user_id, name=name, role=role)
        session.add(user)
    else:
        user.name, user.role = name, role
    session.flush()
    credential = session.get(AuthCredential, user_id)
    encoded = PASSWORDS.hash(password)
    if credential is None:
        session.add(AuthCredential(user_id=user_id, password_hash=encoded, disabled=False))
    else:
        credential.password_hash, credential.disabled = encoded, False
    session.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
    record_audit(session, "system", "auth.account_provisioned", "user", user_id)
    session.commit()


def session_row(request: Request, session: Session) -> AuthSession:
    """Require a live server-side session and an enabled account, ignoring identity headers."""
    token = request.cookies.get(COOKIE, "")
    row = session.get(AuthSession, fingerprint(token)) if len(token) <= 128 and token else None
    credential = session.get(AuthCredential, row.user_id) if row else None
    if row is None or row.expires_at <= time.time() or credential is None or credential.disabled:
        raise ApiError(401, "authentication_required", "Sign in to the professional workspace.")
    return row


def check_origin(request: Request, settings: AuthSettings) -> None:
    """Reject cross-origin credential requests rather than trusting a client-supplied identity."""
    origin = request.headers.get("origin")
    if origin is not None and origin != settings.origin:
        raise ApiError(403, "origin_forbidden", "This request must come from the workspace origin.")


def authenticated_user(request: Request, session: Session) -> User:
    """Resolve the current user and require a CSRF token for cookie-authenticated writes."""
    settings: AuthSettings = request.app.state.auth_settings
    if settings.mode == "demo":
        if request.client is None or request.client.host not in ("127.0.0.1", "::1", "testclient"):
            raise ApiError(403, "demo_local_only", "Demo identities are limited to local connections.")
        user_id = request.headers.get("X-User-Id")
        if not user_id:
            raise ApiError(401, "unknown_user", "The X-User-Id header is required in demo mode.")
        return get_user(session, user_id)
    row = session_row(request, session)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        check_origin(request, settings)
        supplied = request.headers.get("X-CSRF-Token", "")
        if not supplied.isascii() or not secrets.compare_digest(supplied, row.csrf_token):
            raise ApiError(403, "csrf_required", "Refresh the page before sending this request.")
    return get_user(session, row.user_id)


def user_json(user: User) -> dict[str, str]:
    """Expose identity and role, never password hashes or session tokens."""
    return {"user_id": user.user_id, "name": user.name, "role": user.role}


def throttle_keys(request: Request, user_id: str) -> list[tuple[str, int]]:
    """Limit both account failures and source-address failures without trusting forwarded headers."""
    host = request.client.host if request.client else "unknown"
    return [(fingerprint("user:" + user_id), 5), (fingerprint("ip:" + host), 20)]


@router.post("/login", operation_id="loginSession")
def login(body: LoginCreate, request: Request) -> JSONResponse:
    """Verify a password, rotate the cookie, and return the session's CSRF token."""
    settings: AuthSettings = request.app.state.auth_settings
    if settings.mode != "secure":
        raise ApiError(409, "demo_mode", "Password login is disabled in explicit demo mode.")
    check_origin(request, settings)
    now = time.time()
    keys = throttle_keys(request, body.user_id)
    with request.app.state.session_factory() as session:
        for key, limit in keys:
            row = session.get(LoginThrottle, key)
            if row and row.window_start > now - WINDOW_S and row.failures >= limit:
                raise ApiError(429, "login_throttled", "Too many failed sign-in attempts. Try again later.")
        credential = session.get(AuthCredential, body.user_id)
        encoded = credential.password_hash if credential else request.app.state.dummy_password_hash
        try:
            valid = PASSWORDS.verify(encoded, body.password)
        except (VerificationError, InvalidHashError):
            valid = False
        if not valid or credential is None or credential.disabled:
            for key, _limit in keys:
                stmt = insert(LoginThrottle).values(key=key, failures=1, window_start=now)
                stmt = stmt.on_conflict_do_update(
                    index_elements=[LoginThrottle.key],
                    set_={"failures": LoginThrottle.failures + 1},
                    where=LoginThrottle.window_start > now - WINDOW_S,
                )
                session.execute(delete(LoginThrottle).where(
                    LoginThrottle.key == key, LoginThrottle.window_start <= now - WINDOW_S,
                ))
                session.execute(stmt)
            session.commit()
            raise ApiError(401, "invalid_credentials", "The user id or password is incorrect.")
        session.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
        previous = request.cookies.get(COOKIE)
        if previous:
            session.execute(delete(AuthSession).where(AuthSession.token_hash == fingerprint(previous)))
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        session.add(AuthSession(token_hash=fingerprint(token), user_id=body.user_id, csrf_token=csrf,
                                expires_at=now + settings.session_seconds))
        session.execute(delete(LoginThrottle).where(LoginThrottle.key == keys[0][0]))
        if PASSWORDS.check_needs_rehash(credential.password_hash):
            credential.password_hash = PASSWORDS.hash(body.password)
        user = get_user(session, body.user_id)
        record_audit(session, user.user_id, "auth.login", "user", user.user_id)
        session.commit()
        response = JSONResponse({"authenticated": True, "mode": "secure", "user": user_json(user), "csrf_token": csrf})
    response.set_cookie(COOKIE, token, max_age=settings.session_seconds, httponly=True,
                        secure=settings.cookie_secure, samesite="strict", path="/")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/session", operation_id="getAuthSession")
def get_session(request: Request) -> JSONResponse:
    """Return session state for UI startup without exposing the authentication cookie."""
    settings: AuthSettings = request.app.state.auth_settings
    result: dict[str, Any] = {"mode": settings.mode, "authenticated": False}
    if settings.mode == "secure":
        with request.app.state.session_factory() as session:
            try:
                row = session_row(request, session)
                result.update(
                    authenticated=True, user=user_json(get_user(session, row.user_id)), csrf_token=row.csrf_token,
                )
            except ApiError:
                pass
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post("/logout", operation_id="logoutSession")
def logout(request: Request) -> JSONResponse:
    """Revoke the server-side session, so replaying an old cookie cannot log back in."""
    with request.app.state.session_factory() as session:
        user = authenticated_user(request, session)
        token = request.cookies.get(COOKIE, "")
        session.execute(delete(AuthSession).where(AuthSession.token_hash == fingerprint(token)))
        record_audit(session, user.user_id, "auth.logout", "user", user.user_id)
        session.commit()
    response = JSONResponse({"authenticated": False}, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE, path="/", secure=request.app.state.auth_settings.cookie_secure, samesite="strict")
    return response
