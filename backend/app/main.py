from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.engine import Engine

from app.api.routes.health import get_db_engine
from app.api.routes.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.database import engine as default_engine
from app.core.database import init_db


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

    if db_engine is not None:
        application.dependency_overrides[get_db_engine] = lambda: resolved_engine

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[resolved_settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    return application


app = create_app()
