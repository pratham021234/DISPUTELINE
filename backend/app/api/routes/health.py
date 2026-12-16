from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.engine import Engine

from app.core.config import Settings, get_settings
from app.core.database import check_database_connection, engine
from app.schemas.health import (
    DatabaseHealth,
    DatabaseHealthResponse,
    HealthResponse,
)

router = APIRouter(tags=["health"])


def get_db_engine() -> Engine:
    """Dependency returning the active SQLAlchemy engine."""
    return engine


@router.get("/health", response_model=HealthResponse, response_model_exclude_none=True)
def health_check(
    response: Response,
    app_settings: Settings = Depends(get_settings),
    db_engine: Engine = Depends(get_db_engine),
) -> HealthResponse:
    """Report overall API and live database connectivity status."""
    db_ok, db_error = check_database_connection(db_engine)
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(
            status="unhealthy",
            service=app_settings.app_name,
            environment=app_settings.app_env,
            database=DatabaseHealth(status="unhealthy", error=db_error),
        )

    return HealthResponse(
        status="healthy",
        service=app_settings.app_name,
        environment=app_settings.app_env,
        database=DatabaseHealth(status="healthy"),
    )


@router.get("/health/db", response_model=DatabaseHealthResponse, response_model_exclude_none=True)
def database_health_check(
    response: Response,
    db_engine: Engine = Depends(get_db_engine),
) -> DatabaseHealthResponse:
    """Dedicated database connectivity check endpoint."""
    db_ok, db_error = check_database_connection(db_engine)
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return DatabaseHealthResponse(
            status="unhealthy",
            database="disconnected",
            error=db_error,
        )

    return DatabaseHealthResponse(
        status="healthy",
        database="connected",
    )
