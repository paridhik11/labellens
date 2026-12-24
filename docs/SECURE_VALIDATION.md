# Secure workflow validation, Step 3

Local session: 2026-12-24, macOS, Python 3.12.16, `.venv312`. This environment inherits the existing
`labellens-cv` environment through system site packages; it is not a clean isolated installation.
`argon2-cffi==25.1.0` was installed for maintained password hashing and added to both requirements files.
Remote CI and a deployed HTTPS service were not run. No human grades, common extraction schemas,
retrieval configuration or held-out retrieval thresholds were changed.

## Files and reasons

| File | Reason |
|---|---|
| `src/common/config.py` | Read secure session settings and optional local workflow credentials. |
| `src/api/auth.py` | Verify Argon2 passwords, issue and revoke sessions, enforce CSRF and login limits. |
| `src/api/auth_cli.py` | Provision or reset accounts using a hidden password prompt. |
| `src/api/models.py` | Store credentials, sessions, login counters and persistent delivery state separately from immutable business history. |
| `src/api/main.py` | Initialize authentication and own the supervised worker lifecycle. |
| `src/api/routes.py` | Require verified professional identity and submit all job kinds to the persistent queue. |
| `src/api/body_limit.py` | Bound login JSON to 4096 actual bytes in addition to upload limits. |
| `src/api/db.py` | Allow a bounded SQLite busy wait for concurrent writers. |
| `src/api/store.py` | Use full random UUIDs for anonymous scan and job capabilities. |
| `src/api/public_scans.py` | Accept full-length issued public scan ids and historical ids. |
| `src/api/job_queue.py` | Persist payloads, serialize claims, limit capacity and reconcile interrupted work. |
| `src/api/worker.py` | Execute jobs in bounded children and restart a dead delivery process. |
| `src/api/mock_server.py` | Keep authentication operations out of demonstration mock dispatch. |
| `src/cv/image_io.py` | Normalize camera orientation before pixel interpretation. |
| `src/cv/extract.py` | Use displayed image orientation for extraction. |
| `src/api/public_scan_worker.py` | Use the same orientation for medicine OCR. |
| `src/ndc/barcode.py` | Use displayed orientation for public barcode pixels. |
| `ui/js/auth.js` | Add login, expiry handling and server-side logout to professional pages. |
| `ui/js/professional-app.js` | Initialize the advanced view with the verified account and hide its demo selector. |
| `ui/js/render-d7.js` | Describe the actual signed-in account in the advanced review screen. |
| `ui/js/api.js` | Send cookies and CSRF rather than identity headers in secure mode. |
| `ui/pro/pro-api.js` | Apply the same authenticated requests to the main professional workflow. |
| `ui/pro/pro.js` | Display verified roles and disable role impersonation. |
| `ui/pro/index.html` | Load the shared login client. |
| `ui/professional/index.html` | Load the same client for the advanced professional view. |
| `ui/tools/pro_e2e.cjs` | Log in and switch between separate real accounts during browser verification. |
| `ui/tools/auth_smoke.cjs` | Verify wrong-password feedback, advanced login, usable logout and rejection of a replayed cookie. |
| `scripts/demo_flow.py` | Maintain distinct authenticated HTTP clients and poll protected jobs with their actor. |
| `scripts/run_demo.py` | Default to password sessions and offer explicit local demo authentication. |
| `scripts/cv_experiments/exif_eval.py` | Measure the frozen orientation comparison and retain actual OCR strings. |
| `tests/conftest.py` | Make historical demo/inline fixtures explicit, including module-scoped apps. |
| `tests/test_auth.py` | Verify sessions, revocation, roles, CSRF, limits, configuration and provisioning. |
| `tests/test_job_queue.py` | Verify persistence, atomic claims, process crashes, timeout and result recovery. |
| `tests/test_workflow_auth_client.py` | Verify separate editor/reviewer cookie jars against real login handlers. |
| `tests/test_exif_images.py` | Check exact pixels for all eight metadata orientations and unchanged ordinary inputs. |
| `tests/test_exif_eval.py` | Check benchmark bookkeeping separately from real OCR measurements. |
| `requirements.txt` | Declare the password-hashing dependency. |
| `requirements-demo.txt` | Pin the same dependency for reproducible local setup. |
| `.github/workflows/ci.yml` | Include password hashing in the CI test environment. |
| `.env.example` | Document secure defaults and optional separate workflow accounts. |
| `Makefile` | Provide an external worker command. |
| `docs/contracts/openapi.yaml` | Describe session endpoints and secure authentication. |
| `README.md` | Replace obsolete default identity-header setup with secure setup links. |
| `docs/AUTH_AND_JOBS.md` | Explain provisioning, session behavior, job recovery and deployment limits. |
| `docs/PHOTO_ORIENTATION_RESULTS.md` | Report actual per-condition measurements with narrow scope. |
| `docs/PROJECT_AUDIT.md` | Preserve the initial audit while recording subsequent remediation. |
| `docs/REPRODUCIBILITY.md` | Identify Step 2 results as the earlier baseline. |
| `docs/LEARNING_LOG.md` | Record the shortened numbered Step Report. |
| `reports/exif_protocol.json` | Freeze split, conditions, metric and comparison before measurement. |
| `reports/exif_development.json` | Preserve development OCR outputs and counts. |
| `reports/exif_validation.json` | Preserve the single validation run and protocol fingerprint. |
| `reports/secure_validation/` | Store exact verification output, browser result tables and representative screenshots. |

The local `.env` is ignored, has owner-only permissions, and contains generated local test credentials.
It is deliberately absent from Git diffs and reports. Database and generated artifacts are also ignored.

## Tests and checks

Exact expanded test command:

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 .venv312/bin/python -m pytest -q tests src/cv src/gen -o faulthandler_timeout=120 > reports/secure_validation/pytest.log 2>&1
```

Actual final output:

```text
1574 passed, 2 skipped, 3 warnings in 309.51s (0:05:09)
```

The three warnings are Starlette deprecations about the test-only HTTP transport accepting a timeout.
After the final Advanced-view UI adjustments, the exact focused regression command was:

```sh
.venv312/bin/python -m pytest tests/test_final_polish_ui.py tests/test_auth.py tests/test_api_mock_fallback.py -q --tb=short > reports/secure_validation/final_regression.log 2>&1
```

Actual output:

```text
..........................s....                                          [100%]
30 passed, 1 skipped in 2.69s
```

Exact commands and actual output lines for remaining checks:

```sh
.venv312/bin/python -m ruff check src tests scripts/demo_flow.py scripts/cv_experiments/exif_eval.py
# All checks passed!
.venv312/bin/python -m pip check
# No broken requirements found.
.venv312/bin/python -m src.ir.step18_config check
# config intact
git diff --check
# no output, exit 0
```

Node syntax checks passed for the login client, advanced controller, review renderer and authentication harness.
The 30 focused tests overlap the expanded suite; do not add these counts together.

## Real secure workflow commands and results

Start the server:

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 .venv312/bin/python scripts/run_demo.py --port 8043 --no-golden
```

This selected secure authentication and durable delivery. Separate local editor and reviewer accounts had
been provisioned in the demo database. The actual API verification command was:

```sh
set -o pipefail; HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 .venv312/bin/python scripts/demo_e2e.py --strict --base http://127.0.0.1:8043 | tee reports/secure_validation/api.log
```

Actual final output:

```text
20 passed, 0 used fallback data, 0 failed
stages answered from mock JSON: none
stages that used seeded data instead of the real result: none
strict verification: PASS (all stages real)
```

Ollama was unavailable. The answer job correctly returned retrieved passages with `model_unavailable`;
this is documented abstention behavior, not evidence of a successful generative model answer.

Actual browser commands:

```sh
set -o pipefail; PLAYWRIGHT_DIR=/Users/parthagarwal/.cache/codex-runtimes/codex-primary-runtime/dependencies/node PW_CHANNEL=chrome BASE=http://127.0.0.1:8043 PY=/Users/parthagarwal/Projects/labelens/.venv312/bin/python HEADLESS=1 OUT=/tmp/labellens-secure-pro HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 node --env-file=.env ui/tools/pro_e2e.cjs | tee reports/secure_validation/pro.log
set -o pipefail; PLAYWRIGHT_DIR=/Users/parthagarwal/.cache/codex-runtimes/codex-primary-runtime/dependencies/node PW_CHANNEL=chrome BASE=http://127.0.0.1:8043 OUT=/tmp/labellens-secure-public HEADLESS=1 node ui/tools/public_smoke.cjs | tee reports/secure_validation/public.log
```

Actual final output:

```text
31 steps, 0 FAIL
4 checks, 0 FAIL
```

The additional Advanced-view authentication check used:

```sh
set -o pipefail; PLAYWRIGHT_DIR=/Users/parthagarwal/.cache/codex-runtimes/codex-primary-runtime/dependencies/node PW_CHANNEL=chrome BASE=http://127.0.0.1:8043 OUT=/tmp/labellens-secure-auth node --env-file=.env ui/tools/auth_smoke.cjs | tee reports/secure_validation/auth.log
```

Actual output:

```text
PASS anonymous advanced page requires sign-in
PASS wrong password displays an error without entering the workspace
PASS verified account shown with no identity selector
PASS sign-out returns to login and rejects the previous cookie
4 authentication checks, 0 FAIL
```

Its first run found the fixed LIVE API badge intercepting clicks on Sign out. The button was moved to the
account header and the above run passed using actual clicks, without bypassing browser hit testing.
The application was then gracefully restarted on the final source code. The same browser command passed
again, recorded in `reports/secure_validation/auth_after_restart.log`, with provisioned accounts preserved.
The read-only checks recorded in `reports/secure_validation/restart.log` returned:

```text
Health: {'status': 'ok'}
Authentication: {'mode': 'secure', 'authenticated': False}
Identity header without login: 401
Login operation: loginSession
```

The professional run used actual password forms and independent reviewer login. Most checks use real
browser requests. The timeout and unreachable-server scenarios deliberately intercept responses to check
error handling; camera scenarios simulate denial or a device. Print verification used a digital raster of
the exported PDF, not a photograph of a physical print. The public image is DailyMed artwork with simulated
camera conditions, not a phone capture. JSON result tables and two representative screenshots are stored
alongside the logs; all browser screenshots also remain in the two `/tmp` output directories for this session.

After the runs, the live SQLite queue had 18 done tasks and one failed scan. The failed scan was the expected
blur rejection from the fake-camera scenario (`retake_photo`), not a stalled delivery. Six operation kinds
were exercised: ask, check, generate, print_verify, public_scan and scan. Live DailyMed fetching was not
exercised against the remote service in this validation.

## Photo results and defensible claims

See `docs/PHOTO_ORIENTATION_RESULTS.md` for the exact commands, per-condition counts and limitations.
The photo-condition expected-line recall increased from 10/36 to 30/36 on a small frozen synthetic split.
All eight pixel orientations are unit-tested. This is a specific metadata handling fix, not a universal
accuracy score or a replacement for a real-phone benchmark.

An interview-safe description is: implemented password sessions with CSRF protection and independent review,
persistent SQLite job delivery with process isolation and crash reconciliation, and an orientation correction
validated on a frozen synthetic benchmark. Use test counts only as software validation. Production operations,
real-photo accuracy, retention, multi-tenant isolation and a running local generative model remain separate work.
