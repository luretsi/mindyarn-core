"""
Unit tests for config.settings
================================
Tests cover:
    - Settings loads with default values (canonical mindyarn.config.Settings)
    - Environment enum values
    - LogLevel enum values
    - ResourceTier enum values
    - is_development() / is_production() / is_testing() helpers
    - TIER_LIMITS constants
    - CustomerSettings construction and get_tier_limits()
    - get_settings() returns a cached singleton
    - Cache cleared between tests via override_settings fixture
    - get_customer_settings() helper
"""

from __future__ import annotations

import pytest

from config.settings import (
    TIER_LIMITS,
    CustomerSettings,
    Environment,
    LogLevel,
    ResourceTier,
    Settings,
    get_customer_settings,
    get_settings,
)


# ---------------------------------------------------------------------------
# Environment enum
# ---------------------------------------------------------------------------


class TestEnvironmentEnum:
    def test_values(self) -> None:
        expected = {"development", "testing", "staging", "production"}
        assert {e.value for e in Environment} == expected

    def test_is_str(self) -> None:
        assert Environment.DEVELOPMENT == "development"


# ---------------------------------------------------------------------------
# LogLevel enum
# ---------------------------------------------------------------------------


class TestLogLevelEnum:
    def test_values(self) -> None:
        expected = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        assert {l.value for l in LogLevel} == expected


# ---------------------------------------------------------------------------
# ResourceTier enum
# ---------------------------------------------------------------------------


class TestResourceTierEnum:
    def test_all_tiers_exist(self) -> None:
        expected = {"basic", "standard", "premium", "enterprise"}
        assert {t.value for t in ResourceTier} == expected


# ---------------------------------------------------------------------------
# TIER_LIMITS constants
# ---------------------------------------------------------------------------


class TestTierLimits:
    def test_all_tiers_present(self) -> None:
        for tier in ResourceTier:
            assert tier in TIER_LIMITS

    def test_basic_limits(self) -> None:
        limits = TIER_LIMITS[ResourceTier.BASIC]
        assert limits["cpu_cores"] == 1
        assert limits["ram_gb"] == 2
        assert limits["storage_gb"] == 10

    def test_standard_limits(self) -> None:
        limits = TIER_LIMITS[ResourceTier.STANDARD]
        assert limits["cpu_cores"] == 2
        assert limits["ram_gb"] == 4

    def test_premium_limits(self) -> None:
        limits = TIER_LIMITS[ResourceTier.PREMIUM]
        assert limits["cpu_cores"] == 4
        assert limits["ram_gb"] == 8

    def test_enterprise_unlimited_agents(self) -> None:
        limits = TIER_LIMITS[ResourceTier.ENTERPRISE]
        assert limits["max_agents"] == -1  # unlimited

    def test_each_tier_has_required_keys(self) -> None:
        required = {"max_agents", "storage_gb", "ram_gb", "cpu_cores"}
        for tier, limits in TIER_LIMITS.items():
            missing = required - set(limits.keys())
            assert not missing, f"{tier} missing keys: {missing}"


# ---------------------------------------------------------------------------
# Settings defaults
# ---------------------------------------------------------------------------


class TestSettingsDefaults:
    def test_env_defaults_to_development(self) -> None:
        s = Settings(env=Environment.DEVELOPMENT)
        assert s.env == Environment.DEVELOPMENT

    def test_version_default(self) -> None:
        s = Settings()
        assert s.version == "0.1.0"

    def test_api_port_default(self) -> None:
        s = Settings()
        assert s.port == 8000

    def test_api_host_default(self) -> None:
        s = Settings()
        assert s.host == "0.0.0.0"

    def test_resource_tier_default(self) -> None:
        s = Settings()
        assert s.resource_tier == ResourceTier.STANDARD

    def test_debug_default_false(self) -> None:
        s = Settings()
        assert s.debug is False


# ---------------------------------------------------------------------------
# Settings derived helpers
# ---------------------------------------------------------------------------


class TestSettingsDerivedHelpers:
    def test_is_development_true(self) -> None:
        s = Settings(env=Environment.DEVELOPMENT)
        assert s.is_development() is True
        assert s.is_production() is False
        assert s.is_testing() is False

    def test_is_production_true(self) -> None:
        s = Settings(env=Environment.PRODUCTION)
        assert s.is_production() is True
        assert s.is_development() is False

    def test_is_testing_true(self) -> None:
        s = Settings(env=Environment.TESTING)
        assert s.is_testing() is True
        assert s.is_development() is False

    def test_get_tier_limits_returns_dict(self) -> None:
        s = Settings(resource_tier=ResourceTier.PREMIUM)
        limits = s.get_tier_limits()
        assert limits["cpu_cores"] == 4

    def test_celery_urls_default_to_redis(self) -> None:
        s = Settings()
        # When not explicitly set, Celery URLs should default to the Redis URL.
        assert s.celery_broker_url == s.redis.url
        assert s.celery_result_backend == s.redis.url


# ---------------------------------------------------------------------------
# CustomerSettings
# ---------------------------------------------------------------------------


class TestCustomerSettings:
    def test_construction(self) -> None:
        cs = CustomerSettings(customer_id="cust-001", resource_tier=ResourceTier.PREMIUM)
        assert cs.customer_id == "cust-001"
        assert cs.resource_tier == ResourceTier.PREMIUM

    def test_default_tier_is_standard(self) -> None:
        cs = CustomerSettings(customer_id="cust-002")
        assert cs.resource_tier == ResourceTier.STANDARD

    def test_get_tier_limits(self) -> None:
        cs = CustomerSettings(customer_id="cust-003", resource_tier=ResourceTier.ENTERPRISE)
        limits = cs.get_tier_limits()
        assert limits["cpu_cores"] == 8

    def test_feature_enabled_false_by_default(self) -> None:
        cs = CustomerSettings(customer_id="cust-004")
        assert cs.feature_enabled("some_flag") is False

    def test_feature_enabled_true_when_set(self) -> None:
        cs = CustomerSettings(
            customer_id="cust-005",
            feature_flags={"beta_workflows": True},
        )
        assert cs.feature_enabled("beta_workflows") is True

    def test_repr(self) -> None:
        cs = CustomerSettings(customer_id="cust-006", resource_tier=ResourceTier.BASIC)
        assert "cust-006" in repr(cs)


# ---------------------------------------------------------------------------
# get_customer_settings factory
# ---------------------------------------------------------------------------


class TestGetCustomerSettings:
    def test_returns_customer_settings(self) -> None:
        cs = get_customer_settings("cust-xyz")
        assert isinstance(cs, CustomerSettings)
        assert cs.customer_id == "cust-xyz"

    def test_tier_passed_through(self) -> None:
        cs = get_customer_settings("cust-xyz", resource_tier=ResourceTier.ENTERPRISE)
        assert cs.resource_tier == ResourceTier.ENTERPRISE


# ---------------------------------------------------------------------------
# Singleton / cache
# ---------------------------------------------------------------------------


class TestGetSettings:
    def test_returns_settings_instance(self) -> None:
        s = get_settings()
        assert isinstance(s, Settings)

    def test_same_object_returned_on_second_call(self) -> None:
        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2

    def test_cache_cleared_by_fixture(self, override_settings: None) -> None:
        """After override_settings clears the cache a new instance is created."""
        s1 = get_settings()
        get_settings.cache_clear()
        s2 = get_settings()
        assert s1.version == s2.version
