from __future__ import annotations

from collections.abc import Generator
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.routes.confirmations import router as confirmations_router
from app.api.routes.conversations import router as conversations_router
from app.api.routes.drafts import router as drafts_router
from app.api.routes.health import get_db_engine
from app.api.routes.health import router as health_router
from app.api.routes.ops import router as ops_router
from app.api.routes.transactions import router as transactions_router
from app.core.config import Settings, get_settings
from app.core.database import create_session_factory, get_db, init_db
from app.core.database import engine as default_engine
from app.services.exceptions import DisputeLineError


def create_app(
    app_settings: Settings | None = None,
    db_engine: Engine | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = app_settings or get_settings()
    resolved_engine = db_engine or default_engine

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        """Ensure required database tables exist on startup without destroying data."""
        init_db(resolved_engine)
        yield

    application = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        description="DisputeLine synthetic banking dispute intake and operations API.",
        lifespan=lifespan,
    )

    if app_settings is not None:
        application.dependency_overrides[get_settings] = lambda: resolved_settings

    if db_engine is not None:
        session_factory = create_session_factory(resolved_engine)

        def _get_test_db() -> Generator[Session, None, None]:
            db = session_factory()
            try:
                yield db
            finally:
                db.close()

        application.dependency_overrides[get_db_engine] = lambda: resolved_engine
        application.dependency_overrides[get_db] = _get_test_db

    @application.exception_handler(DisputeLineError)
    async def handle_disputeline_error(
        _request: Request,
        exc: DisputeLineError,
    ) -> JSONResponse:
        error_payload: dict[str, object] = {
            "code": exc.code,
            "message": exc.message,
        }
        if exc.details:
            error_payload["details"] = exc.details
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": error_payload},
        )

    @application.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        # Omit raw user input from error responses so sensitive values are never echoed back.
        safe_fields = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "type": err.get("type", "validation_error"),
                "msg": err.get("msg", "Invalid input"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "REQUEST_VALIDATION_FAILED",
                    "message": "Request validation failed.",
                    "details": {"fields": safe_fields},
                }
            },
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request,
        _exc: Exception,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_SERVER_ERROR",
                    "message": "An unexpected internal error occurred.",
                }
            },
        )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[resolved_settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    application.include_router(conversations_router)
    application.include_router(transactions_router)
    application.include_router(drafts_router)
    application.include_router(confirmations_router)
    application.include_router(ops_router)
    return application


app = create_app()
