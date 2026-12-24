# Password authentication and durable jobs

The default application uses password accounts and revocable server-side sessions. Public medicine searches
remain anonymous. This is a single professional workspace: authenticated staff share its products and files.
It is not a tenant isolation system, an SSO integration or a medical production certification.

## Setup

Use Python 3.12 and the requirements in `requirements-demo.txt`. The new dependency `argon2-cffi==25.1.0`
provides maintained Argon2id password hashing rather than an application-written password algorithm.

Copy `.env.example` to ignored `.env`. Set `LABELLENS_PUBLIC_BASE_URL` to the exact browser origin, including
the port, and choose the same `LABELLENS_DB_URL` for provisioning, the API and an external worker.
`scripts/run_demo.py` selects `sqlite:///data/api/demo.db` itself, so use that URL when provisioning demo accounts.
Keep `.env` readable only by its owner (`chmod 600 .env`). Do not commit it or screenshots of its passwords.

```sh
.venv312/bin/python -m src.api.auth_cli my_editor --name "Editor" --role editor
.venv312/bin/python -m src.api.auth_cli my_reviewer --name "Reviewer" --role reviewer
.venv312/bin/python scripts/run_demo.py --port 8000 --no-golden
```

The CLI asks for a password twice without echo. Passwords must have 12 to 256 characters. Running it again
resets the account, updates its role and revokes existing sessions. Seeded demonstration users have no usable
password until provisioned. No HTTP registration or default password exists.

On this workstation, separate `local_editor`, `local_reviewer` and `local_admin` accounts were provisioned in
the demo database. Their generated passwords are in ignored, owner-readable `.env`, for local verification.
They are not repository defaults. Use `http://127.0.0.1:8043/ui/pro/index.html` while the validation server runs.

For a remote deployment, configure HTTPS, its exact public origin and `LABELLENS_COOKIE_SECURE=1`.
The application refuses remote plaintext session configuration. Put it behind a managed HTTPS service,
arrange database and artifact backups, and restrict access to the provisioning CLI and environment files.

## Session behavior

`POST /auth/login` accepts `{user_id, password}`. It returns the verified user and a CSRF token, and sets a
random HttpOnly, SameSite=Strict cookie. The database holds a fingerprint rather than the usable cookie.
Sessions last eight hours. Login rotates the current cookie; logout and account reset revoke it in the database.
Disabled credentials are checked again on authenticated requests and before professional queued work runs.

`GET /auth/session` returns mode, authentication state and, for a live session, user and CSRF token.
Authenticated writes must include `X-CSRF-Token`; credential requests with a conflicting Origin are rejected.
CSRF means cross-site request forgery: an unrelated page trying to perform an action using your browser cookie.
`POST /auth/logout` requires the same protections. The browser keeps CSRF state in memory and does not store
passwords in browser storage. Account and source-address login failures are throttled in shared SQLite counters.
Forwarded addresses are not trusted. Set proxy rate limits separately if placing many users behind one proxy.

Secure mode ignores `X-User-Id`. Role buttons cannot turn an editor into a reviewer. Creator self-approval
remains prohibited. `--demo-auth` is an explicit loopback-only identity-header demonstration mode, not secure
authentication. Tests select that mode explicitly for historical fixtures; dedicated auth tests select secure mode.

Implementation references: [argon2-cffi password API](https://argon2-cffi.readthedocs.io/en/stable/howto.html)
and [OWASP session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).
These references are guidance, not an independent security audit of this application.

## Durable delivery

`LABELLENS_JOB_MODE=durable` is the default. The HTTP process commits the task payload to SQLite before
returning acceptance and starts a supervised worker. SQLite serializes claims so two workers cannot claim
the same queued task. Each task executes in a separate child process with a runtime limit. The parent worker
enforces termination; on Unix the child also sets a deadline alarm. The monitor restarts a dead worker and
retries transient process-spawn errors. Only predefined operation names can be dispatched.

Pending tasks survive API and worker restarts. Expired running claims become explicit failures, unless a
result committed for that exact job can be recovered. Uncertain non-idempotent work is not automatically replayed.
For example, if a worker dies during artwork creation, it cannot silently generate a second version. Review
the failed job and retry deliberately. This is not a universal exactly-once execution guarantee.

The queue accepts at most 16 active tasks globally, and two public scans or live fetches per kind. A full queue
returns 429 with a terminal job record, not an indefinitely pending job. One worker processes one task at a
time. Runtime limits are 90 seconds for public scans, 180 for scan/generate/check/print verification, 240 for
answers and 600 for live fetches. These are execution limits, excluding queue wait. Disabling an account
prevents queued professional tasks from starting. Active work is not interrupted by a later role change.

Use `LABELLENS_JOB_MODE=external` when a process manager owns the worker lifecycle, then run `make worker`.
It reads the same `.env` and also accepts `--db-url`. Explicit `inline` mode is for isolated unit tests and has
no persistence guarantee. Durable mode rejects an in-memory database.

For production operations, still arrange monitoring, disk space and retention policies, tested backups,
HTTPS termination, deployment supervision, credential recovery and a security review. Terminal task payloads
and audit history currently remain on disk. MFA, SSO, password-recovery email and multiple tenants are not implemented.

## Verification

The strict API checker and browser harness can use separate local accounts from `.env` through
`LABELLENS_EDITOR_USER/PASSWORD` and `LABELLENS_REVIEWER_USER/PASSWORD`. This is optional local testing
configuration; the web login uses the database, not those environment passwords.

```sh
.venv312/bin/python scripts/demo_e2e.py --strict --base http://127.0.0.1:8000
node --env-file=.env ui/tools/pro_e2e.cjs
```

The browser harness also needs `PLAYWRIGHT_DIR`, `PW_CHANNEL`, `BASE`, `HEADLESS` and `PY` as recorded in
the validation report. Unit tests cover cookie replay, expiry, CSRF, role separation, throttling, persistent
claims, killed and stalled real child processes, and crash reconciliation. A functional pass does not mean
the OCR made no mistakes or every retrieved rule is sufficient for compliance.
