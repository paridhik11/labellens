"""Secure identity, password sessions, revocation, CSRF and explicit demo compatibility."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from src.api import auth, auth_cli
from src.api.main import create_app
from src.api.models import AuthCredential, AuthSession
from src.common.config import AuthSettings

PASSWORD = "unit-test-password-only"
ORIGIN = "http://127.0.0.1:8000"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Use real Argon2 and server-side sessions; legacy test-mode identity is explicitly disabled."""
    monkeypatch.setenv("LABELLENS_AUTH_MODE", "secure")
    monkeypatch.setenv("LABELLENS_PUBLIC_BASE_URL", ORIGIN)
    monkeypatch.delenv("LABELLENS_COOKIE_SECURE", raising=False)
    with TestClient(create_app("sqlite://", seed=True), base_url=ORIGIN) as client:
        with client.app.state.session_factory() as session:
            auth.provision(session, "editor", "Editor", "editor", PASSWORD)
            auth.provision(session, "reviewer", "Reviewer", "reviewer", PASSWORD)
        yield client


def sign_in(client: TestClient, user_id: str = "editor") -> dict:
    """Perform a real password login and return the browser-visible session metadata."""
    response = client.post("/auth/login", json={"user_id": user_id, "password": PASSWORD}, headers={"origin": ORIGIN})
    assert response.status_code == 200, response.text
    return response.json()


def test_headers_cannot_impersonate_a_user(client: TestClient) -> None:
    """A known demo admin id cannot authenticate a request in secure mode."""
    assert client.get("/me", headers={"X-User-Id": "usr_demo_admin"}).status_code == 401
    assert client.get("/auth/session").json() == {"mode": "secure", "authenticated": False}
    body = sign_in(client)
    assert body["user"]["role"] == "editor"
    assert client.get("/me", headers={"X-User-Id": "usr_demo_admin"}).json()["user_id"] == "editor"
    assert client.post("/ask", json={"question": "date format"}).status_code == 403
    assert client.get("/auth/session").json()["csrf_token"] == body["csrf_token"]


def test_passwords_and_session_tokens_are_not_stored_in_plaintext(client: TestClient) -> None:
    """Stored password/session representations are not reusable login credentials."""
    response = client.post("/auth/login", json={"user_id": "editor", "password": PASSWORD})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert response.headers["cache-control"] == "no-store"
    token = client.cookies.get(auth.COOKIE)
    with client.app.state.session_factory() as session:
        credential = session.get(AuthCredential, "editor")
        assert credential.password_hash.startswith("$argon2id$") and PASSWORD not in credential.password_hash
        row = session.scalars(select(AuthSession)).one()
        assert row.token_hash == auth.fingerprint(token) and row.token_hash != token


def test_mutations_require_csrf_and_same_origin(client: TestClient) -> None:
    """A valid cookie alone and a cross-origin request cannot create product records."""
    signed = sign_in(client)
    assert client.post("/products", json={"name": "Test"}).status_code == 403
    headers = {"X-CSRF-Token": signed["csrf_token"], "Origin": "https://other.example"}
    assert client.post("/products", json={"name": "Test"}, headers=headers).status_code == 403
    headers["Origin"] = ORIGIN
    assert client.post("/products", json={"name": "Test"}, headers=headers).status_code == 201
    signed = sign_in(client, "reviewer")
    refused = client.post("/products", json={"name": "Test"}, headers={"X-CSRF-Token": signed["csrf_token"]})
    assert refused.status_code == 403


def test_logout_revokes_cookie_and_login_rotates_it(client: TestClient) -> None:
    """Old cookies cannot survive a new login or a completed logout."""
    sign_in(client)
    old = client.cookies.get(auth.COOKIE)
    signed = sign_in(client)
    assert client.cookies.get(auth.COOKIE) != old
    with client.app.state.session_factory() as session:
        assert session.get(AuthSession, auth.fingerprint(old)) is None
    current = client.cookies.get(auth.COOKIE)
    assert client.post("/auth/logout", headers={"X-CSRF-Token": signed["csrf_token"]}).status_code == 200
    client.cookies.set(auth.COOKIE, current)
    assert client.get("/me").status_code == 401


@pytest.mark.parametrize("disable", [False, True])
def test_expired_or_disabled_sessions_fail(client: TestClient, disable: bool) -> None:
    """Account disabling and expiry are checked on every request, not just at login."""
    sign_in(client)
    with client.app.state.session_factory() as session:
        if disable:
            session.get(AuthCredential, "editor").disabled = True
        else:
            session.scalars(select(AuthSession)).one().expires_at = 0
        session.commit()
    assert client.get("/me").status_code == 401
    assert client.get("/auth/session").json()["authenticated"] is False


def test_wrong_credentials_are_generic_and_throttled(client: TestClient) -> None:
    """Unknown and known accounts get the same error; repeated failures are bounded."""
    bad = {"user_id": "editor", "password": "wrong"}
    known = client.post("/auth/login", json=bad)
    unknown = client.post("/auth/login", json={**bad, "user_id": "missing"})
    assert known.status_code == unknown.status_code == 401
    assert known.json() == unknown.json()
    for _ in range(4):
        assert client.post("/auth/login", json=bad).status_code == 401
    assert client.post("/auth/login", json=bad).status_code == 429
    assert client.post("/auth/login", json={"user_id": "reviewer", "password": PASSWORD},
                       headers={"origin": "https://other.example"}).status_code == 403


def test_reset_revokes_sessions_and_rejects_weak_passwords(client: TestClient) -> None:
    """Changing credentials invalidates every live login without modifying label history."""
    sign_in(client)
    with client.app.state.session_factory() as session:
        with pytest.raises(ValueError):
            auth.provision(session, "editor", "Editor", "editor", "short")
        with pytest.raises(ValueError):
            auth.provision(session, "", "Editor", "editor", PASSWORD)
        auth.provision(session, "editor", "Editor", "reviewer", "replacement-test-password")
    assert client.get("/me").status_code == 401
    assert client.post("/auth/login", json={"user_id": "editor", "password": PASSWORD}).status_code == 401


def test_login_size_and_malformed_csrf_fail_safely(client: TestClient) -> None:
    """Bound login bodies before parsing and refuse malformed security headers without a server error."""
    response = client.post("/auth/login", content=b"x" * 5000, headers={"Content-Type": "application/json"})
    assert response.status_code == 413 and response.json()["error"] == "request_too_large"
    sign_in(client)
    assert client.post("/products", json={"name": "Test"}, headers=[(b"X-CSRF-Token", b"\xff")]).status_code == 403
    with client.app.state.session_factory() as session:
        session.get(AuthCredential, "editor").password_hash = "damaged"
        session.commit()
    assert client.post("/auth/login", json={"user_id": "editor", "password": PASSWORD}).status_code == 401


def test_secure_configuration_and_explicit_local_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Defaults fail closed, deployment cookies require HTTPS, and demo headers stay local."""
    monkeypatch.delenv("LABELLENS_AUTH_MODE", raising=False)
    monkeypatch.setenv("LABELLENS_PUBLIC_BASE_URL", "https://labels.example")
    assert AuthSettings.from_env().cookie_secure
    monkeypatch.setenv("LABELLENS_COOKIE_SECURE", "0")
    with pytest.raises(ValueError):
        AuthSettings.from_env()
    monkeypatch.setenv("LABELLENS_AUTH_MODE", "typo")
    with pytest.raises(ValueError):
        AuthSettings.from_env()
    monkeypatch.setenv("LABELLENS_AUTH_MODE", "demo")
    with TestClient(create_app("sqlite://"), client=("203.0.113.1", 12345)) as client:
        assert client.get("/me", headers={"X-User-Id": "usr_demo_admin"}).status_code == 403
        assert client.post("/auth/login", json={"user_id": "x", "password": "x"}).status_code == 409


def test_provision_cli_uses_hidden_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Provisioning accepts no password argument and rejects mismatched confirmation."""
    monkeypatch.setenv("LABELLENS_DB_URL", f"sqlite:///{tmp_path / 'auth.db'}")
    monkeypatch.setattr(auth_cli.getpass, "getpass", lambda _prompt: PASSWORD)
    assert auth_cli.main(["operator", "--name", "Operator", "--role", "admin"]) == 0
    values = iter([PASSWORD, "different"])
    monkeypatch.setattr(auth_cli.getpass, "getpass", lambda _prompt: next(values))
    with pytest.raises(SystemExit):
        auth_cli.main(["operator", "--name", "Operator", "--role", "admin"])
