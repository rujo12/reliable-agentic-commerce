"""Pytest configuration.

Environment is set BEFORE any application import so the cached Settings pick up
the test profile: a throwaway SQLite database, an accelerated freshness SLO, and
no autostart so tests drive the system deterministically.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_rac.db")
os.environ.setdefault("EVENT_BUS", "inprocess")
os.environ.setdefault("APP_ENV", "production")
os.environ.setdefault("GENERATOR_AUTOSTART", "false")
os.environ.setdefault("DEMO_STALE_AFTER_SECONDS", "2")
os.environ.setdefault("RAC_SEED", "0")

import pytest


@pytest.fixture(autouse=True)
def _clean_db_file():
    yield
