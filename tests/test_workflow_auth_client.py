"""The demo checker signs in as separate real users, rather than relying on demo identity headers."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from scripts import demo_flow
from src.api import auth
from src.api.main import create_app
from src.common.config import workflow_account


def test_workflow_client_preserves_verified_actor_separation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use real login/CSRF code over an in-process HTTP transport with separate cookie jars."""
    monkeypatch.setenv("LABELLENS_AUTH_MODE", "secure")
    monkeypatch.setenv("LABELLENS_PUBLIC_BASE_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("LABELLENS_EDITOR_USER", "editor")
    monkeypatch.setenv("LABELLENS_EDITOR_PASSWORD", "workflow-editor-password")
    monkeypatch.setenv("LABELLENS_REVIEWER_USER", "reviewer")
    monkeypatch.setenv("LABELLENS_REVIEWER_PASSWORD", "workflow-reviewer-password")
    clients = []
    app = create_app("sqlite://")
    with TestClient(app):
        with app.state.session_factory() as session:
            auth.provision(session, "editor", "Editor", "editor", workflow_account("editor")[1])
            auth.provision(session, "reviewer", "Reviewer", "reviewer", workflow_account("reviewer")[1])

        def transport() -> TestClient:
            """Provide a fresh cookie jar while using the real shared application and database."""
            client = TestClient(app, base_url="http://127.0.0.1:8000")
            clients.append(client)
            return client

        monkeypatch.setattr(demo_flow.requests, "Session", transport)
        try:
            api = demo_flow.Api("http://127.0.0.1:8000")
            assert api.ok("GET", "/me")["user_id"] == "editor"
            assert api.ok("GET", "/me", user=demo_flow.REVIEWER)["user_id"] == "reviewer"
            assert api.call("POST", "/products", json={"name": "Test"}).status_code == 201
            assert api.call("POST", "/products", user=demo_flow.REVIEWER, json={"name": "Test"}).status_code == 403
            assert api.ok("GET", "/me")["role"] == "editor"
            with pytest.raises(ValueError):
                workflow_account("unsupported")
            with pytest.raises(demo_flow.StageError):
                api.account("unconfigured")
        finally:
            for client in clients:
                client.close()
