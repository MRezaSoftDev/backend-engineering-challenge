"""Shared integration-test fixtures. Use a disposable local database only."""

from pathlib import Path

import pytest

from app.db import connect

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


@pytest.fixture
def reset_data():
    """Opt-in fixture: recreate schema and restore seed state for one test."""
    with connect(autocommit=True) as db:
        db.execute((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
        db.execute((ROOT / "db" / "seed.sql").read_text(encoding="utf-8"))
