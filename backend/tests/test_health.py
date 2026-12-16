from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine

from app.core.config import Settings
from app.core.database import create_db_engine
from app.main import create_app


def test_app_startup_initializes_isolated_database_and_health_succeeds(tmp_path: Path) -> None:
    db_file = tmp_path / "startup_test.db"
    isolated_engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")

    test_settings = Settings(
        app_name="disputeline-api",
        app_env="development",
        database_url=f"sqlite:///{db_file.as_posix()}",
        frontend_origin="http://localhost:5173",
    )
    app = create_app(app_settings=test_settings, db_engine=isolated_engine)

    try:
        with TestClient(app) as client:
            assert "demo_accounts" in set(inspect(isolated_engine).get_table_names())

            response = client.get("/health")
            assert response.status_code == 200
            assert response.json() == {
                "status": "healthy",
                "service": "disputeline-api",
                "environment": "development",
                "database": {"status": "healthy"},
            }

            db_response = client.get("/health/db")
            assert db_response.status_code == 200
            assert db_response.json() == {
                "status": "healthy",
                "database": "connected",
            }
    finally:
        isolated_engine.dispose()


def test_health_reports_unhealthy_when_database_check_fails(tmp_path: Path) -> None:
    # Point to a directory path instead of a file so SQLite connection fails deterministically.
    broken_dir = tmp_path / "not_a_db_file"
    broken_dir.mkdir(parents=True, exist_ok=True)
    broken_engine: Engine = create_engine(f"sqlite:///{broken_dir.as_posix()}")

    app = create_app(
        app_settings=Settings(
            app_name="disputeline-api",
            app_env="development",
            database_url=f"sqlite:///{(tmp_path / 'unused.db').as_posix()}",
        ),
        db_engine=broken_engine,
    )

    try:
        client = TestClient(app, raise_server_exceptions=False)
        response = client.get("/health")
        assert response.status_code == 503
        payload = response.json()
        assert payload["status"] == "unhealthy"
        assert payload["service"] == "disputeline-api"
        assert payload["database"]["status"] == "unhealthy"
        assert payload["database"]["error"] is not None

        db_response = client.get("/health/db")
        assert db_response.status_code == 503
        db_payload = db_response.json()
        assert db_payload["status"] == "unhealthy"
        assert db_payload["database"] == "disconnected"
        assert db_payload["error"] is not None
    finally:
        broken_engine.dispose()
