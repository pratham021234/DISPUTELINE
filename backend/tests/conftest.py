from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.database import create_db_engine, create_session_factory, init_db


@pytest.fixture()
def temp_db_engine(tmp_path: Path) -> Generator[Engine, None, None]:
    """Provide an isolated temporary SQLite engine with initialized schema."""
    db_file = tmp_path / "test_disputeline.db"
    test_engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(test_engine)
    try:
        yield test_engine
    finally:
        test_engine.dispose()


@pytest.fixture()
def db_session(temp_db_engine: Engine) -> Generator[Session, None, None]:
    """Provide a SQLAlchemy session bound to the isolated test SQLite database."""
    session_factory = create_session_factory(temp_db_engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
