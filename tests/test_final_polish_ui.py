"""final_polish: static and node checks on the public and professional pages (no browser, no server)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[1] / "ui"
P2 = (UI / "js" / "render-p2.js").read_text(encoding="utf-8")
P3 = (UI / "js" / "render-p3.js").read_text(encoding="utf-8")
SCAN = (UI / "js" / "public-scan.js").read_text(encoding="utf-8")
LIVE = (UI / "js" / "live-dailymed.js").read_text(encoding="utf-8")
PRO = (UI / "pro" / "pro.js").read_text(encoding="utf-8")
node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _run(script: str) -> None:
    done = subprocess.run(["node", str(UI / "tools" / script)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


@node
def test_name_guess_checks_pass() -> None:
    _run("check_name_guess.cjs")


@node
def test_ask_panel_checks_pass() -> None:
    _run("check_ask_panel.cjs")


def test_no_percent_or_select_on_unsure_candidates() -> None:
    review = P2[P2.index("if (state === 'needs_review')"):P2.index("// 3. Success State")]
    assert "match_confidence * 100" not in review and ">\n                      Select\n" not in review
    assert "This is my pack" in review and "Not certain" in review
    assert ">Select</button>" not in LIVE and "Use this label" in LIVE


def test_authenticity_banner_shown_once_on_public_pages() -> None:
    page = (UI / "public" / "index.html").read_text(encoding="utf-8")
    assert page.count('<div class="notice-title">Authenticity not verified</div>') == 1
    assert "const authenticityBannerHtml = staticBanner ? ''" in P2


def test_label_citations_read_label_section() -> None:
    assert "'Label section: '" in P2 and "21 CFR ${escapeHtml(s.section" not in P2


def test_public_ask_pick_a_medicine_and_ai_wait() -> None:
    assert "Pick a medicine first" in P3 and "No label loaded for this name" not in P3
    assert "autoSearch" in P3 and "autoSearch" in LIVE
    assert "Model is loading, first run can take about a minute." in P3


def test_photo_lookup_never_auto_confirms() -> None:
    propose = SCAN[SCAN.index("function proposeLive"):SCAN.index("function lookupFromPhoto")]
    assert "Is this" in propose and 'data-testid="live-confirm"' in propose and 'data-testid="live-reject"' in propose
    assert "We couldn't identify this pack" in propose
    # fetching happens only in the Confirm click handler
    assert propose.count("fetchCandidate(") == 1 and "live-confirm\"]').addEventListener('click'" in propose


def test_pro_finding_cards_replace_field_buttons() -> None:
    assert "Evidence for this field" not in PRO and "'field-evidence'" not in PRO
    assert "consolidatedCheckHtml(v, c)" in PRO and "findingCardsHtml(v, true)" in PRO
    assert "'download-report'" in PRO and "function findingsReport" in PRO
    assert re.search(r"raw retrieval, unfiltered", PRO)
    assert "A.ask(q, productId())" in PRO


@node
@pytest.mark.parametrize(
    ("outcome", "severity", "status"),
    [("fail", "critical", "critical"), ("needs_human", "review", "review"),
     ("pass", None, "passed"), ("not_checked", None, "notchecked")],
)
def test_pro_check_and_review_render_real_findings(
    outcome: str, severity: str | None, status: str,
) -> None:
    """Execute the page renderers to check field states, escaping and independent read-only review."""
    fixture = {
        "record": {"name": "<script>unsafe</script>", "version": 1, "extra": {}},
        "version": {"version_id": "test-version", "artwork_version": 1},
        "check": {
            "check_id": "test-check", "kind": "inspection", "passed": severity != "critical",
            "critical_count": int(severity == "critical"), "review_count": int(severity == "review"),
            "info_count": 0, "coverage": [{"rule_id": "P-NAME", "outcome": outcome}],
            "findings": [] if severity is None else [{
                "rule_id": "P-NAME", "field": "name", "kind": "field_mismatch", "severity": severity,
                "message": "<img src=x onerror=alert(1)>", "observed": "Read name", "expected": "Expected name",
            }],
        },
    }
    hook = """
  const fixture = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  S.product = {record: fixture.record};
  S.checks[fixture.version.version_id] = fixture.check;
  console.log(JSON.stringify({
    check: consolidatedCheckHtml(fixture.version, fixture.check),
    review: findingCardsHtml(fixture.version, true)
  }));
"""
    assert PRO.count("\n  start();") == 1
    script = (
        "global.window = {ProApi: {}, addEventListener() {}}; "
        "global.document = {addEventListener() {}};\n" + PRO.replace("\n  start();", hook)
    )
    result = subprocess.run(
        ["node", "-e", script], input=json.dumps(fixture), capture_output=True, text=True, check=True, timeout=30,
    )
    rendered = json.loads(result.stdout)
    assert re.search(rf'data-field="name"[^>]*data-status="{status}"', rendered["check"])
    assert rendered["check"].count('data-testid="finding-card"') == 7
    assert 'data-testid="advanced-details"' in rendered["check"]
    for page in rendered.values():
        assert "&lt;script&gt;unsafe&lt;/script&gt;" in page and "<script>unsafe</script>" not in page
        assert "cards-run-check" not in page
        if severity:
            assert "&lt;img src=x onerror=alert(1)&gt;" in page
            assert "Read name" in page and "Expected name" in page
    if severity == "critical":
        assert "cannot be approved until it is fixed" in rendered["check"]
    else:
        assert "This does not mean the label meets the regulations" in rendered["check"]


def test_no_em_dash_in_changed_ui_files() -> None:
    for text in (P2, P3, SCAN, LIVE, PRO):
        assert "—" not in text
