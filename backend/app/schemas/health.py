from __future__ import annotations

from pydantic import BaseModel


class DatabaseHealth(BaseModel):
    """Database connectivity status detail."""

    status: str
    error: str | None = None


class HealthResponse(BaseModel):
    """Response payload for GET /health."""

    status: str
    service: str
    environment: str
    database: DatabaseHealth


class DatabaseHealthResponse(BaseModel):
    """Response payload for GET /health/db."""

    status: str
    database: str
    error: str | None = None
