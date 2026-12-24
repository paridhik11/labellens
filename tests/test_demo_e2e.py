"""The real-demo verification command must distinguish live results from substitute data."""
from __future__ import annotations

import pytest

from scripts import demo_e2e


@pytest.mark.parametrize(
    ("statuses", "mocks", "strict", "expected"),
    [
        (["PASS", "PASS"], [], True, 0),
        (["PASS", "FAIL"], [], False, 1),
        (["PASS", "FAIL"], [], True, 1),
        (["PASS", "FALLBACK"], [], False, 0),
        (["PASS", "FALLBACK"], [], True, 1),
        (["PASS (mock)"], [], True, 1),
        (["PASS"], ["GET /products"], True, 1),
        (["PASS (mock)"], ["GET /products"], False, 0),
        ([], [], True, 1),
    ],
)
def test_verification_exit_code(
    statuses: list[str], mocks: list[str], strict: bool, expected: int,
) -> None:
    """Strict verification rejects failed, substituted and empty runs while preserving rehearsal behavior."""
    stages = [demo_e2e.f.Stage(str(i), status, "test fixture", 0.0) for i, status in enumerate(statuses)]
    assert demo_e2e.verification_exit_code(stages, mocks, strict) == expected
