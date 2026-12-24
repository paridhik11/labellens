"""FastAPI entry point.

The endpoints in routes.py use SQLite. Contract mock responses, when requested by demo paths, carry
the header `X-Mock: true` (mock_server.py). Run with `uvicorn src.api.main:app`.

Environment: LABELLENS_DB_URL (default sqlite:///data/api/labellens.db), LABELLENS_SEED=0 to skip the demo seed.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.api import auth, job_queue
from src.api.body_limit import FORM_OVERHEAD as FORM_OVERHEAD
from src.api.body_limit import UploadBodyLimitMiddleware
from src.api.db import init_db, make_engine, make_session_factory
from src.api.engine import RealEngine
from src.api.errors import ApiError
from src.api.extractor import extract_with_cv
from src.api.live_dailymed import LiveService
from src.api.medicine import MedicineService
from src.api.mock_server import register_mocks
from src.api.printverify import RealPrintEngine
from src.api.quality import DEFAULT as QUALITY_THRESHOLDS
from src.api.quality import assess_photo
from src.api.routes import router
from src.api.seed import seed_demo
from src.checker.settings import CheckerSettings, RetrievalSettings
from src.common.config import AuthSettings
from src.rag.service import RagService, frozen_threshold


def create_app(db_url: str | None = None, seed: bool | None = None) -> FastAPI:
    """Build the app. The database is opened (and seeded) when the app starts, not when this module is imported."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(db_url)
        init_db(engine)
        app.state.engine = engine
        app.state.session_factory = make_session_factory(engine)
        app.state.auth_settings = AuthSettings.from_env()
        if app.state.auth_settings.mode == "secure":
            import secrets

            app.state.dummy_password_hash = auth.PASSWORDS.hash(secrets.token_urlsafe(32))
        app.state.extractor = extract_with_cv  # tests replace it with a stub
        app.state.artwork_engine = RealEngine()  # Parth's renderer, imported on first use; tests replace it
        app.state.quality_gate = lambda path: assess_photo(path, QUALITY_THRESHOLDS)  # tests replace it
        app.state.quality_thresholds = QUALITY_THRESHOLDS
        # default retrieval: plain hybrid RRF. LABELLENS_CHECKER_RETRIEVAL=e5b selects the frozen E5b system (Step 25c);
        # a check falls back to plain hybrid, and says so in retrieval_config, when E5b cannot be loaded.
        method = os.environ.get("LABELLENS_CHECKER_RETRIEVAL", "hybrid_rrf")
        app.state.checker_settings = CheckerSettings(retrieval=RetrievalSettings(method=method))
        app.state.ai_provider = None  # tests put a fake provider here; None means Ollama (src/rag/settings.AI_MODEL)
        app.state.rag = RagService(threshold=frozen_threshold())  # Step 23: E5b retrieval loads on the first question
        app.state.print_engine = RealPrintEngine()  # CV pieces behind verify_print; tests replace it
        app.state.public_reader = None  # None: the OCR child process (src/api/public_scan.py); tests stub it
        app.state.medicine = MedicineService()  # Step 25a: ten reference products, E5b name matcher (lazy)
        app.state.live = LiveService()  # CR-28: live DailyMed lookup (tests pass fixtures and a stub retriever)
        app.state.edit_provider = None  # optional LLM text parser, off by default (src/change/parser.py)
        if seed if seed is not None else os.environ.get("LABELLENS_SEED", "1") != "0":
            with app.state.session_factory() as session:
                seed_demo(session)
        process = None
        if job_queue.mode() == "durable":
            from src.api.worker import WorkerSupervisor

            process = WorkerSupervisor(str(engine.url))
        app.state.worker = process
        try:
            yield
        finally:
            if process is not None:
                process.close()
            engine.dispose()

    app = FastAPI(title="LabelLens API", version="0.1.0", lifespan=lifespan)

    app.add_middleware(UploadBodyLimitMiddleware)

    @app.exception_handler(ApiError)
    async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(exc.body(), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": [str(p) for p in e["loc"]], "message": e["msg"]} for e in exc.errors()]
        body = {"error": "validation_error", "message": "The request is invalid.", "details": {"errors": errors}}
        return JSONResponse(body, status_code=422)

    @app.get("/health", operation_id="getHealth", tags=["common"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(router)
    app.include_router(auth.router)
    register_mocks(app)
    return app


app = create_app()
