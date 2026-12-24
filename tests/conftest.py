"""Shared fixtures. The sentence reranker never loads its real cross-encoder in tests."""
from __future__ import annotations

from collections.abc import Iterator

import pytest

from src.rag import rerank


@pytest.fixture(autouse=True)
def _explicit_test_modes(_session_test_modes: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Legacy unit fixtures explicitly use demo identity and inline jobs; auth tests override this."""
    monkeypatch.setenv("LABELLENS_AUTH_MODE", "demo")
    monkeypatch.setenv("LABELLENS_JOB_MODE", "inline")


@pytest.fixture(scope="session", autouse=True)
def _session_test_modes() -> Iterator[None]:
    """Set explicit modes before module-scoped legacy app fixtures start, restoring them on exit."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LABELLENS_AUTH_MODE", "demo")
        patch.setenv("LABELLENS_JOB_MODE", "inline")
        yield


class _NoModel:
    """Stands in for an unavailable cross-encoder, so the pipeline takes its old chunk-quote fallback."""

    def score(self, pairs: list[tuple[str, str]]) -> list[float]:
        raise RuntimeError("no cross-encoder in tests")


@pytest.fixture(autouse=True)
def _no_real_cross_encoder() -> Iterator[None]:
    rerank.set_scorer(_NoModel())
    yield
    rerank.set_scorer(None)
