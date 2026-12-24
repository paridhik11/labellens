# Local reliability and reproducibility report

Validation session: 2026-12-23 to 2026-12-24, macOS, Python 3.12.16.

This is the Step 2 baseline. The later secure authentication, persistent-worker and orientation task
is recorded in `docs/SECURE_VALIDATION.md`, `docs/AUTH_AND_JOBS.md` and
`docs/PHOTO_ORIENTATION_RESULTS.md`. Its evidence is separate in `reports/secure_validation/`.

This records working software paths and remaining limits. It does not establish clinical accuracy,
regulatory compliance, production readiness or the highest retrieval score. The retrieval configuration,
human grades and held-out experiment settings were not changed.

## What changed

| File | Reason |
| --- | --- |
| `src/api/reviews.py` | Refuse approval by a label version's creator, including admins and uploads without a change request. |
| `tests/test_api_endpoints.py` | Cover creator refusal and independent reviewer acceptance for uploaded/generated labels with/without changes. |
| `src/api/body_limit.py` | Bound the whole upload before multipart parsing, independently of Content-Length, including print verification. |
| `src/api/main.py` | Register that upload guard and correct the obsolete mock-only entry-point description. |
| `tests/test_upload_limits.py` | Cover misleading/missing size headers, all upload routes, bounded ASGI chunks and ordinary requests. |
| `src/gen/render.py` | Limit native PDF-preview work to 120 seconds instead of waiting indefinitely. |
| `tests/test_render_timeout.py` | Verify that a preview timeout cleans temporary output and saves no partial draft. |
| `tests/test_final_polish_ui.py` | Replace an obsolete rendering assertion and execute Check/Review renderers against critical, review, passed and unchecked cases. |
| `scripts/demo_e2e.py` | Add strict verification that fails on mocks, seeded substitute data or failed stages. |
| `tests/test_demo_e2e.py` | Verify strict and rehearsal exit behavior, including an empty run. |
| `ui/tools/pro_e2e.cjs` | Check citations in the current consolidated cards, including collapsed details and citations attached to findings. |
| `ui/tools/public_smoke.cjs` | Make the real-photo confirmation and cited-answer browser smoke check repeatable. |
| `Makefile` | Use one selected project interpreter; expose demo, full-path tests and separate model checks. |
| `requirements.txt` | Include the RapidOCR backend actually imported by the code and PDF export test support. |
| `requirements-demo.txt` | Include dotenv for documented env-file loading and align Ruff with the available, tested CV pin. |
| `.env.example` | Document actual SQLite/API settings rather than an unused PostgreSQL API configuration. |
| `.github/workflows/ci.yml` | Check Python 3.11/3.12, constrained dependencies and the additional vision/generation test locations. |
| `docs/contracts/DATA_MODEL.md`, `docs/contracts/openapi.yaml` | Document creator separation consistently with the enforced approval rule. |
| `README.md` | Correct the implementation stack and provide macOS/Linux setup and validation commands. |
| `docs/PROJECT_AUDIT.md` | Preserve the initial findings and point to the current remediation status. |
| `docs/LEARNING_LOG.md` | Record the step, exact commands and observed results. |
| `reports/local_validation/` | Preserve strict API output and browser result tables. |
| `docs/REPRODUCIBILITY.md` | This evidence record and the limits on defensible project claims. |

## Local environment

The project environment is `.venv312`. It was initially created with `--system-site-packages` from
the existing CV environment, then `pip install -r requirements-demo.txt` installed the matching
direct dependency pins into the project environment as needed. This is not a clean-machine install
with fully isolated transitive dependencies. All direct demo pins were checked against installed
versions and matched, and `pip check` reported no broken requirements.

The first pinned install could not resolve Ruff 0.17.4 in this environment. The demo now uses
0.17.5, already used by `requirements-cv.txt` and the passing lint checks. Uvicorn was missing from
the inherited environment and was installed at the demo's existing 0.54.0 pin. The original shared
environment was not downgraded; the project environment holds its own matching FAISS and sentence-transformers.

Regulation indexes for BGE-large and BGE-small were built from locally cached model weights.
The public product matcher and its 618 label passages were indexed too. The build ended with
`all indexes present`. Generated indexes, models and demo database/files stay git-ignored.

The demo runs on `http://127.0.0.1:8042` with E5b retrieval. Ollama was not running; the optional
AI path returned the documented `model_unavailable` fallback with cited passages.

## Exact commands and observed result lines

Final main suite in the aligned project environment, including real-model tests:

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 .venv312/bin/python -m pytest -q -o faulthandler_timeout=120
```

```text
1138 passed, 2 skipped in 385.85s (0:06:25)
```

Expanded baseline covering the additional module-local tests, before the final upload guard and
dependency alignment (not an additional disjoint set of 1,512 tests):

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 /opt/anaconda3/envs/labellens-cv/bin/python -m pytest -q tests src/cv src/gen -m 'not slow' -o faulthandler_timeout=120
```

```text
1512 passed, 2 skipped, 5 deselected in 873.81s (0:14:33)
```

After adding the native-preview timeout, the legacy renderer's actual PDF checks were rerun:

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 .venv312/bin/python -m pytest -q src/gen/test_render.py
```

```text
10 passed in 204.50s (0:03:24)
```

Dependency and lint checks:

```sh
.venv312/bin/python -m pip check
make lint
```

```text
No broken requirements found.
All checks passed!
```

Real API workflow (full output: `reports/local_validation/demo_e2e.log`):

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 .venv312/bin/python scripts/demo_e2e.py --strict --base http://127.0.0.1:8042
```

```text
20 passed, 0 used fallback data, 0 failed
stages answered from mock JSON: none
stages that used seeded data instead of the real result: none
strict verification: PASS (all stages real)
```

The optional AI stage used its supported extractive fallback. It did not substitute seeded results.
The real stages include upload, extraction, human field corrections, inspection, confirmed changes,
barcode regeneration, re-check, separate reviewer approval, local publication and hash-verified export.

Professional browser workflow, using the installed Chrome channel:

```sh
PLAYWRIGHT_DIR=/Users/parthagarwal/.cache/codex-runtimes/codex-primary-runtime/dependencies/node PW_CHANNEL=chrome BASE=http://127.0.0.1:8042 PY=/Users/parthagarwal/Projects/labelens/.venv312/bin/python HEADLESS=1 OUT=/tmp/labellens-pro-validation-final HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 node ui/tools/pro_e2e.cjs
```

```text
31 steps, 0 FAIL
```

The initial browser run found a stale assertion about citation text in collapsed details. That
failure prevented later dependent export checks from running. After checking both actual rule
citations and field-search passages correctly, the complete workflow passed. Result table:
`reports/local_validation/pro_results.json`. This script also deliberately simulates AI timeout,
API unreachability and camera permissions to test error handling; those scenarios are not claims
about a successful generated AI answer or a real phone camera.

The public browser smoke check uses `demo_photos/public/04_barcode_aspirin.jpg` through the real
upload route, with no response stubs. It verifies the proposed product, hidden reference information
before Confirm, reference display after Confirm, and cited warning passages. Result table:
`reports/local_validation/public_results.json`. The image is simulated-camera DailyMed artwork.

The saved portable command was also run with this machine's `PLAYWRIGHT_DIR`, `PW_CHANNEL=chrome`,
`BASE=http://127.0.0.1:8042` and `OUT=/tmp/labellens-public-validation-final`:

```text
PASS real photo scan proposes Aspirin
PASS reference information stays hidden before confirmation
PASS explicit confirmation displays the reference label
PASS warnings show cited label passages, with no page errors or mock responses
4 checks, 0 FAIL
```

Representative screenshots were opened and inspected:
[Professional export](../reports/local_validation/pro_export.png),
[Public confirmation](../reports/local_validation/public_confirmation.png).
The complete Professional screenshots remain under `/tmp/labellens-pro-validation-final` on this machine.

After the final browser-check update, focused Python regressions were run again:

```sh
.venv312/bin/python -m pytest -q tests/test_final_polish_ui.py tests/test_demo_e2e.py tests/test_upload_limits.py tests/test_render_timeout.py
```

```text
35 passed in 1.82s
```

## Retrieval evidence

`make eval-sample` ran the four existing systems on the small demonstration set of eight queries.
The result was TF-IDF/BM25 nDCG@10 0.924, dense 0.992, hybrid 0.986. This is a functional smoke test
on a tiny sample, not a new held-out result or evidence of improved real-world accuracy.
`python -m src.ir.step18_config check` returned `config intact`.

The existing fresh-set retrieval result remains in `results/step18_final.md`: E5b nDCG@10 0.783
against plain hybrid 0.701. Those are historical LLM-graded results with the caveats in that report.
This hardening work did not produce a new retrieval gain and did not tune on those held-out queries.

## Reproduce on another machine

Follow the platform setup in README, install system Tesseract and Poppler for their respective
photo-reading and independent export checks, and install Playwright/Chromium for browser checks.
Set `PLAYWRIGHT_DIR` to the directory containing Playwright's `node_modules`; the absolute paths
above identify this machine's validation, not paths required by the application.

Start the demo:

```sh
.venv312/bin/python scripts/run_demo.py --port 8042
```

Once the URLs and warm-up messages appear, run the strict API check above. For the public browser
check, use:

```sh
PLAYWRIGHT_DIR=/path/to/playwright-project PW_CHANNEL=chrome BASE=http://127.0.0.1:8042 node ui/tools/public_smoke.cjs
```

Use `make test-all` for both root and module-local tests, and `make test-models` for the marked model
checks. First model downloads and index builds take time. Offline flags work only after models are cached.
The expanded GitHub Actions workflow was validated as YAML locally; it has not been pushed or run remotely.

## Defensible project claims and remaining work

The evidence supports a course project with custom lexical retrieval, dense/hybrid search, cited
answers, deterministic label revision, append-only history and exact-artifact review controls.
It also supports these reliability fixes and the observed local API/browser checks.

It does not support calling the project production-ready, authenticating medicines, certifying
labels, claiming perfect photo recognition, or presenting the small sample's score as test accuracy.
At this baseline user identities came from a demo header and durable workers were pending; the later
task replaces those defaults. Real-photo name extraction, symbol recognition, formal resolution of
human-review findings, storage retention and fresh human-referenced evaluation remain work.
Published local test labels still say DRAFT.
Real phone-camera and physical-print accuracy were not measured in this session.

For interviews, explain why rules decide findings while retrieval supplies evidence, why a newer
version cannot reuse an approval, why a high retrieval score is not proof of relevance, and why
the system sends uncertain readings to a person. The recorded outputs make those design choices
demonstrable without overstating the results.

Implementation references: [Python environments](https://docs.python.org/3.12/library/venv.html),
[FastAPI background tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/).
