from __future__ import annotations

from pathlib import Path

import pytest

import cagip.db as db


@pytest.fixture
def local_database(monkeypatch):
    database_path = Path(__file__).resolve().parents[1] / "data" / "test-cagip.db"
    if database_path.exists():
        database_path.unlink()
    monkeypatch.setattr(db, "DATABASE_URL", f"sqlite:///{database_path.as_posix()}")
    db.get_engine.cache_clear()
    db.init_db()
    yield db.get_engine()
    db.get_engine().dispose()
    db.get_engine.cache_clear()
    if database_path.exists():
        database_path.unlink()

