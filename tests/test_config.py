"""Tests for mindyarn.config — Pydantic settings.

Covers:
- Default values
- Environment variable overrides
- Nested settings (database, redis, llm, vector_store, observability)
- TIER_LIMITS constants
- CustomerSettings overlay
- get_settings() singleton (lru_cache)
- Secret-key validation in production
- is_production / is_development / is_testing helpers
"""

from __future__ import annotations

import os
import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fresh_settings(**env_overrides):
    """Return a fresh Settings instance with the given env vars set.

    Clears the lru_cache so every call gets a clean instance.
    """
    from mindyarn.config import get_settings

    for key, val in env_overrides.items():
        os.environ[key] = val

    get_settings.cache_clear()
    settings = get_settings()

    # Reset env to avoid leaking into other tests
    for key in env_overrides:
        os.environ.pop(key, None)
    get_settings.cache_clear()

    return settings


# ---------------------------------------------------------------------------
# Basic defaults
# ---------------------------------------------------------------------------


class TestSettingsDefaults:
    def setup_method(self):
        from mindyarn.config import get_settings

        get_settings.cache_clear()
        # Ensure no lingering MINDYARN_ vars pollute defaults
        for key in list(os.environ.keys()):
            if key.startswith("MINDYARN_") and key not in (
                "MINDYARN_ENV",
                "MINDYARN_SECRET_KEY",
            ):
                os.environ.pop(key, None)

    def test_default_env_is_development(self):
        from mindyarn.config import Environment

        s = _fresh_settings(
            MINDYARN_ENV="development",
            MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!",
        )
        assert s.env == Environment.DEVELOPMENT

    def test_default_version(self):
        s = _fresh_settings(MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!")
        assert isinstance(s.version, str)
        assert len(s.version) > 0

    def test_default_port(self):
        s = _fresh_settings(MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!")
        assert s.port == 8000

    def test_default_log_level_is_info(self):
        from mindyarn.config import LogLevel

        s = _fresh_settings(MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!")
        assert s.log_level == LogLevel.INFO

    def test_nested_database_defaults(self):
        s = _fresh_settings(MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!")
        assert s.database is not None
        assert isinstance(s.database.pool_size, int)
        assert s.database.pool_size > 0

    def test_nested_redis_defaults(self):
        s = _fresh_settings(MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!")
        assert s.redis is not None
        assert isinstance(s.redis.url, str)
        assert "redis" in s.redis.url.lower()

    def test_nested_llm_defaults(self):
        s = _fresh_settings(MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!")
        assert s.llm is not None
        assert s.llm.max_tokens > 0

    def test_nested_observability_defaults(self):
        s = _fresh_settings(MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!")
        assert s.observability is not None
        assert isinstance(s.observability.service_name, str)


# ---------------------------------------------------------------------------
# Environment variable overrides
# ---------------------------------------------------------------------------


class TestSettingsEnvOverrides:
    def test_env_override(self):
        from mindyarn.config import Environment

        s = _fresh_settings(
            MINDYARN_ENV="testing",
            MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!",
        )
        assert s.env == Environment.TESTING

    def test_log_level_override(self):
        from mindyarn.config import LogLevel

        s = _fresh_settings(
            MINDYARN_LOG_LEVEL="DEBUG",
            MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!",
        )
        assert s.log_level == LogLevel.DEBUG

    def test_secret_key_override(self):
        my_key = "a-different-secret-key-with-32chars"
        s = _fresh_settings(MINDYARN_SECRET_KEY=my_key)
        assert s.secret_key == my_key

    def test_cors_origins_override(self):
        s = _fresh_settings(
            MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!",
            MINDYARN_CORS_ORIGINS='["https://app.example.com"]',
        )
        assert "https://app.example.com" in s.cors_origins


# ---------------------------------------------------------------------------
# Helper methods
# ---------------------------------------------------------------------------


class TestSettingsHelpers:
    def test_is_development(self):
        s = _fresh_settings(
            MINDYARN_ENV="development",
            MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!",
        )
        assert s.is_development() is True
        assert s.is_production() is False
        assert s.is_testing() is False

    def test_is_production(self):
        # Use a properly safe key to avoid the validator error
        s = _fresh_settings(
            MINDYARN_ENV="production",
            MINDYARN_SECRET_KEY="safe-production-secret-key-32bytes",
        )
        assert s.is_production() is True
        assert s.is_development() is False

    def test_is_testing(self):
        s = _fresh_settings(
            MINDYARN_ENV="testing",
            MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!",
        )
        assert s.is_testing() is True

    def test_get_tier_limits(self):
        from mindyarn.config import ResourceTier

        s = _fresh_settings(
            MINDYARN_SECRET_KEY="test-secret-key-that-is-32chars!!",
            MINDYARN_RESOURCE_TIER="basic",
        )
        limits = s.get_tier_limits()
        assert isinstance(limits, dict)
        assert "max_agents" in limits or len(limits) > 0


# ---------------------------------------------------------------------------
# Secret key validation
# ---------------------------------------------------------------------------


class TestSecretKeyValidation:
    def test_short_secret_key_raises(self):
        from pydantic import ValidationError

        from mindyarn.config import get_settings

        get_settings.cache_clear()
        os.environ["MINDYARN_SECRET_KEY"] = "short"
        with pytest.raises((ValidationError, ValueError)):
            get_settings()
        os.environ.pop("MINDYARN_SECRET_KEY", None)
        get_settings.cache_clear()

    def test_production_default_key_raises(self):
        from pydantic import ValidationError

        from mindyarn.config import get_settings

        get_settings.cache_clear()
        os.environ["MINDYARN_ENV"] = "production"
        os.environ["MINDYARN_SECRET_KEY"] = "CHANGE-ME-THIS-IS-NOT-SAFE-FOR-PRODUCTION"
        with pytest.raises((ValidationError, ValueError)):
            get_settings()
        os.environ.pop("MINDYARN_ENV", None)
        os.environ.pop("MINDYARN_SECRET_KEY", None)
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# TIER_LIMITS
# ---------------------------------------------------------------------------


class TestTierLimits:
    def test_all_tiers_present(self):
        from mindyarn.config import TIER_LIMITS, ResourceTier

        for tier in ResourceTier:
            assert tier in TIER_LIMITS, f"Missing tier: {tier}"

    def test_tier_limits_are_dicts(self):
        from mindyarn.config import TIER_LIMITS

        for tier, limits in TIER_LIMITS.items():
            assert isinstance(limits, dict), f"Expected dict for {tier}"
            assert len(limits) > 0


# ---------------------------------------------------------------------------
# CustomerSettings
# ---------------------------------------------------------------------------


class TestCustomerSettings:
    def test_basic_construction(self):
        from mindyarn.config import CustomerSettings, ResourceTier

        cs = CustomerSettings(
            customer_id="cust-001",
            resource_tier=ResourceTier.STANDARD,
            timezone="America/New_York",
        )
        assert cs.customer_id == "cust-001"
        assert cs.resource_tier == ResourceTier.STANDARD
        assert cs.timezone == "America/New_York"

    def test_get_limits(self):
        from mindyarn.config import CustomerSettings, ResourceTier

        cs = CustomerSettings(
            customer_id="cust-002",
            resource_tier=ResourceTier.PREMIUM,
        )
        limits = cs.get_limits()
        assert isinstance(limits, dict)
        assert len(limits) > 0

    def test_repr(self):
        from mindyarn.config import CustomerSettings, ResourceTier

        cs = CustomerSettings(customer_id="cust-xyz", resource_tier=ResourceTier.BASIC)
        r = repr(cs)
        assert "cust-xyz" in r


# ---------------------------------------------------------------------------
# get_settings singleton (lru_cache)
# ---------------------------------------------------------------------------


class TestGetSettingsSingleton:
    def test_same_instance_returned(self):
        from mindyarn.config import get_settings

        get_settings.cache_clear()
        os.environ.setdefault("MINDYARN_SECRET_KEY", "test-secret-key-that-is-32chars!!")
        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2

    def test_cache_clear_creates_new_instance(self):
        from mindyarn.config import get_settings

        get_settings.cache_clear()
        os.environ.setdefault("MINDYARN_SECRET_KEY", "test-secret-key-that-is-32chars!!")
        s1 = get_settings()
        get_settings.cache_clear()
        s2 = get_settings()
        # Different objects (cache was cleared)
        assert s1 is not s2
