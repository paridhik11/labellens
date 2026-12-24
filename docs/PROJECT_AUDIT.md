# Project audit, step 1

Date: 2026-12-22. Scope: initial architecture, setup and approval review of the cloned repository.

## Remediation update, 2026-12-24

The subsequent authentication and worker task replaces default identity headers with Argon2 password
sessions and persistent, supervised jobs. Secure API verification passed 20 stages and password-based
Professional browser verification passed 31 checks; anonymous Public verification passed 4 checks.
See `docs/AUTH_AND_JOBS.md` and `reports/secure_validation/` for the newer setup and evidence.
EXIF normalization fixes rotated and mirrored inputs; per-condition synthetic results and limits are
in `docs/PHOTO_ORIENTATION_RESULTS.md`. Real phone accuracy, deployment operations, human-review
policy and retention remain open. The earlier observations below describe the state at the initial audit.

The initial observations below are preserved as an audit trail. The creator-approval gap and stale UI
tests are fixed. The local demo environment now matches its direct dependency pins, the required
retrieval indexes are built, setup/configuration docs are aligned, and upload bodies are bounded
before parsing. Native preview generation has a timeout and atomic-cleanup coverage.

The final main suite passed 1,138 tests with 2 skipped. Strict API verification passed 20 stages;
the Professional browser workflow passed 31 checks and the Public photo-confirmation smoke check
passed 4 checks. These are software checks, not recognition accuracy. See `docs/REPRODUCIBILITY.md`
and `reports/local_validation/` for commands, outputs, environment qualifications and artifacts.

At the end of Step 2, demo identity headers and worker durability also remained limitations. The later
task above addresses those defaults. The audit has not become a production-security certification.

## Initial snapshot

This is a first-pass audit, not a claim that every line or every Markdown report has been reviewed.
The tracked repository contains 184 Markdown files, 374 Python files and 103 `tests/test_*.py` files.
Historical reports contain measurements from earlier machines; they are not results from this audit.
No application code, evaluation grades, thresholds or schemas were changed in this step.

## How the project fits together

The professional workspace uploads a device label, extracts its text and barcode, compares it with a
versioned product record, and retrieves regulation passages to explain findings. Structured changes
produce a revised template-based draft. A separate reviewer checks that exact version before local
publication and export. Print verification compares a photograph against the approved reference.

The public medicine workflow matches packaging against a separate DailyMed catalog. It asks a person
to confirm a proposed match, retrieves that product's label passages and optionally asks a local
language model for a cited answer. Live DailyMed lookup extends the catalog when internet is available.

| Area | Implementation | Important boundary |
| --- | --- | --- |
| Web pages | Static HTML, CSS and JavaScript in `ui/` | Current implementation differs from the older Next.js plan |
| HTTP API | FastAPI in `src/api/` | Demo user identity comes from `X-User-Id` |
| Persistence | SQLAlchemy models and SQLite append-only triggers | Version history is preserved; this is not a PostgreSQL implementation |
| Retrieval | Own BM25/TF-IDF, dense embeddings, hybrid ranking in `src/ir/` | Device and medicine corpora stay separate |
| Inspection | `src/checker/` | Rules decide findings; retrieval supplies evidence |
| Image reading | `src/cv/` | Recognition confidence is not proof that text was read correctly |
| Draft generation | `src/gen/`, `src/export/`, API adapter | Deterministic templates, explicit identifiers, DRAFT markings |
| Cited answers | `src/rag/` | Unsupported generation falls back to passages or abstention |

Read sources include the repository guidance, README, workflow, product and generation documents,
known limits, task list, demo instructions, relevant contract sections, checker/RAG specifications,
module READMEs, recent learning-log entries and the corresponding startup, storage, retrieval,
upload, review and publication code. Historical experiments and every UI function remain to be
reviewed in later steps.

## Confirmed findings and priorities

### 1. High: user identity is a demo stub

`src/api/routes.py:current_user` accepts a known user ID supplied by the caller. The role is loaded
from the database, but there is no login or verification that the caller owns that identity.
The README explicitly documents this. Reviewer separation cannot be relied on for a shared deployment.

Next action: define an explicit local demo mode and use verified identity for a shared deployment.
Preserve the existing role and exact-version approval checks behind that identity boundary.

### 2. High: creator self-approval is not checked for every version

`src/api/reviews.py:record_review` rejects a change author approving their own change only when the
label version has a `change_id`. It does not compare the approver with `LabelVersion.created_by`.
An isolated service-level reproduction created an uploaded label as `usr_demo_admin`, attached a
matching passed inspection, and approved it as the same admin. This used an in-memory database and
did not issue an approval in the demo database.

Actual output:

```text
Same creator and approver: True
Approval decision: approve
```

Next action: add regression tests for an admin creator without a change, a creator different from
the change author, and a permitted independent reviewer; enforce creator separation consistently.

### 3. High setup priority: the current shell does not select the project environment

`python3` selects Python 3.14.4 and cannot import pytest. The base Conda Python is 3.13.9 and its
test collection reported missing `python-multipart`. A pre-existing environment at
`/opt/anaconda3/envs/labellens-cv/bin/python` has Python 3.12.16, the API packages and RapidOCR.
It is suitable for baseline checks, but some installed package versions differ from the demo pins.

Next action: document and verify a project-local Python 3.12 environment on macOS, including
`pip check`, instead of relying on a different interpreter for each command.

### 4. High setup priority: none of the expected regulation dense caches is present

`src/rag/indexes.py:required_files` lists eight regulation cache files; zero are present locally.
BM25 works independently. E5b, dense search and the model-based public matcher still need model/cache
checks and warm-up before claiming the full application works. Model downloads and index builds
were not performed in this audit.

Next action: check available model snapshots and cache compatibility, then build the missing
indexes and exercise real retrieval. Keep the frozen retrieval configuration unchanged.

### 5. Medium: setup paths disagree

`make setup` installs `requirements.txt`, which includes PaddleOCR but omits the `rapidocr-onnxruntime`
package imported by the actual OCR wrapper. `requirements-demo.txt` does include RapidOCR.
`.env.example` advertises `DATABASE_URL` for PostgreSQL, while the API uses `LABELLENS_DB_URL` and
SQLite-specific statements. README setup is Windows-specific despite this checkout being on macOS.

Next action: make the supported demo install and configuration unambiguous; test a clean install.

### 6. Medium: jobs run inside the API process

Routes schedule extraction, generation, checks and AI requests using FastAPI `BackgroundTasks`.
Rows persist job progress, but no restart recovery mechanism was established in the code reviewed.
The public-scan and live-fetch concurrency controls are process-local semaphores, so their two-job
limits are not shared by multiple server workers.

Next action: test a restart during work; record interrupted jobs explicitly or introduce a durable
worker if shared deployment is required. Check resource limits before enabling multiple workers.

### 7. Medium: stored uploads and results need a retention policy

Uploads have content-based names and per-file size/pixel limits. Reviewed storage paths do not
provide an overall disk quota or automatic expiry policy. Append-only history and anonymous uploads
can grow storage over time. Existing request limits and two-scan concurrency control do not bound
total disk use.

Next action: define retention and storage quotas, preserving artifact and approval history correctly.

### 8. Correctness limit: selected OCR-confusable characters compare equal

`src/cv/consistency.py` deliberately treats 0/O, 1/I, 5/S and 8/B as equivalent during barcode/text
comparison. The checker spec acknowledges that corresponding real misprints can be missed.

Next action: add explicit ambiguous-reading cases and decide when a person must review differences.
Do not silently change comparison rules or claim an accuracy improvement without evaluation.

### 9. Correctness limit: passing a check does not mean every check succeeded

`src/api/store.py:add_check_result` sets `passed` when there are zero critical findings. Review-level
findings, untrusted symbols and rules needing a person can remain. This is an explicit contract
decision in `docs/CHECKER_SPEC.md`, not an accidental missing condition.

Next action: verify that the review UI clearly presents unresolved coverage and human-review work.
Changing approval policy requires a concrete decision and matching contract/tests.

### 10. Confirmed test failure: an outdated UI rendering expectation

`tests/test_final_polish_ui.py:test_pro_finding_cards_replace_field_buttons` requires the literal
`findingCardsHtml(v, false)` in `ui/pro/pro.js`. The current Check screen uses
`consolidatedCheckHtml(v, c)`; the read-only review screen still uses `findingCardsHtml(v, true)`.
The baseline therefore fails even though the newer renderer contains field finding cards.
This establishes a stale assertion, but does not by itself establish that the rendered UI is correct.

Next action: verify the current Check and Review screens with representative findings, then update
the test to cover the intended behavior without reintroducing obsolete rendering.

### 11. Documentation and verification gaps

Older documents describe Next.js, ten reference medicines, mock endpoints and obsolete setup paths.
The current UI is static, the README describes 30 products, and the current contract has zero
unimplemented operations. Root pytest configuration collects `tests/`, while additional CV and
generation tests live under `src/cv/` and `src/gen/`. CI installs a smaller dependency set on Python
3.11, so a green CI run alone does not verify the documented Python 3.12 demo with real models.

Next action: identify authoritative current docs, label historical plans, and verify both test
locations plus browser workflows and the running real API.

## Existing product limitations

`docs/KNOWN_LIMITS.md` already records poor real-photo name extraction, untrusted symbols,
small evaluation sets, limited abstention performance, slow optional AI responses, a small curated
medicine catalog, simulated rather than real print-photo validation, one template family and
DRAFT-only exports. Those findings have not been remeasured here. They need separately scoped
experiments with human references, not arbitrary threshold changes or invented success metrics.

## Baseline observations

Commands were run from the repository root. These are local software checks, not recognition or
regulatory evaluation metrics.

```text
$ python3 -m pytest -q -m 'not slow'
/opt/homebrew/opt/python@3.14/bin/python3.14: No module named pytest

$ ruff check src tests
All checks passed!
```

An in-memory FastAPI TestClient smoke check and a real lexical search returned:

```text
Health: 200 {'status': 'ok'}
Products: 200
Unimplemented contract operations: 0
BM25 retrieval hits: 3
```

The environment/index probe returned:

```text
Dense index files present: 0 of 8
Tesseract available: True
API available: True
OCR available: True
```

The first Python 3.12 test attempt was interrupted and is not a completed suite result:

```text
177 passed, 1 skipped, 5 deselected in 67.40s (0:01:07)
```

Completed diagnostic run, exact command:

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 /opt/anaconda3/envs/labellens-cv/bin/python -m pytest -q -m 'not slow' -o faulthandler_timeout=60
```

Actual failure and final result lines:

```text
_________________ test_pro_finding_cards_replace_field_buttons _________________

    def test_pro_finding_cards_replace_field_buttons() -> None:
        assert "Evidence for this field" not in PRO and "'field-evidence'" not in PRO
>       assert "findingCardsHtml(v, false)" in PRO and "findingCardsHtml(v, true)" in PRO

tests/test_final_polish_ui.py:68: AssertionError
FAILED tests/test_final_polish_ui.py::test_pro_finding_cards_replace_field_buttons
1 failed, 1102 passed, 2 skipped, 5 deselected in 128.30s (0:02:08)
```

No CV accuracy evaluation, slow model test, full browser walkthrough, live external-service check
or additional `src/cv`/`src/gen` test run was completed in this step. The smoke check used TestClient,
not a listening HTTP server. The application has not yet been established as fully working.

## Proposed next step

Fix the independently reproduced approval-creator gap with targeted tests, then establish the
local runtime and verify the real professional workflow. Follow with upload/job resilience,
public medicine workflows, full CV/generation checks, browser tests and documentation alignment.
Each step should state what was actually tested and preserve existing human grades and frozen
experiment settings. The repository working agreement requires `continue` between steps.
