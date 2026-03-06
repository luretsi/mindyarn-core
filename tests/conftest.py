"""
Pytest configuration and shared fixtures for the MindYarn test suite.

Fixtures are organised by scope:
    session  – created once for the entire test run (expensive setup)
    module   – created once per test module
    function – default; recreated for every test function

Environment:
    Tests run with MINDYARN_ENV=testing, which disables JSON logging and
    uses in-memory / ephemeral service connections so no real Redis or
    ChromaDB instance is required for unit tests.
"""

from __future__ import annotations

import os
from typing import Any, Generator

import pytest

# ---------------------------------------------------------------------------
# Force testing environment before any app code is imported
# ---------------------------------------------------------------------------
os.environ.setdefault("MINDYARN_ENV", "testing")
os.environ.setdefault("MINDYARN_LOG_LEVEL", "WARNING")
os.environ.setdefault("MINDYARN_SECRET_KEY", "test-secret-key-that-is-long-enough-32ch")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./data/test_mindyarn.db")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/1")  # db=1 for tests


# ---------------------------------------------------------------------------
# Settings fixture
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def settings() -> Any:
    """Return a Settings instance pre-configured for testing."""
    # Clear the lru_cache so our env overrides take effect
    from config.settings import get_settings
    get_settings.cache_clear()
    return get_settings()


# ---------------------------------------------------------------------------
# Settings override helper
# ---------------------------------------------------------------------------


@pytest.fixture()
def override_settings(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """
    Fixture that clears the settings cache before and after the test,
    allowing individual tests to set env vars and get a fresh Settings.

    Usage::

        def test_something(override_settings, monkeypatch):
            monkeypatch.setenv("MINDYARN_ENV", "production")
            from config.settings import get_settings
            s = get_settings()
            assert s.mindyarn_env.value == "production"
    """
    from config.settings import get_settings
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Async test helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def event_loop_policy() -> None:
    """Use the default asyncio event loop policy (pytest-asyncio handles the rest)."""
    return None


# ---------------------------------------------------------------------------
# Agent fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def sample_customer_id() -> str:
    """A stable customer ID for use across tests."""
    return "cust-test-00000001"


@pytest.fixture()
def sample_agent_config() -> dict[str, Any]:
    """Minimal agent config dict for instantiating test agents."""
    return {
        "max_iterations": 5,
        "timeout": 10,
        "debug": True,
    }
