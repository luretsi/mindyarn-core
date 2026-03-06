"""mindyarn.config – Centralised configuration management.

All runtime settings are defined here as a single Pydantic ``Settings`` class
that reads values from environment variables (with a ``MINDYARN_`` prefix) and
from an optional ``.env`` file.  This guarantees:

* **Single source of truth** – every subsystem imports from here.
* **Type safety** – Pydantic validators reject bad values at startup.
* **12-factor compliance** – configuration lives in the environment, not code.
* **Testability** – ``get_settings()`` returns a singleton but ``Settings()``
  can be constructed directly in tests with custom values.

Environment variables
---------------------
All variables are prefixed with ``MINDYARN_``.  Examples::

    MINDYARN_ENV=production
    MINDYARN_SECRET_KEY=change-me-in-production
    MINDYARN_DATABASE_URL=postgresql+asyncpg://user:pass@localhost/mindyarn
    MINDYARN_REDIS_URL=redis://localhost:6379/0
    MINDYARN_LOG_LEVEL=INFO
    MINDYARN_LLM_PROVIDER=openai
    MINDYARN_LLM_API_KEY=sk-...

Per-customer configuration
--------------------------
A customer-scoped settings overlay can be loaded via
:func:`get_customer_settings`.  Customer-level values shadow global defaults
without modifying the singleton.

Example::

    from mindyarn.config import get_settings, get_customer_settings

    # Global singleton (startup configuration)
    settings = get_settings()

    # Customer-specific overlay
    customer_cfg = get_customer_settings(customer_id="cust-42")
    effective_tier = customer_cfg.resource_tier  # e.g. "premium"
"""

from __future__ import annotations

import functools
import os
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from pydantic import AnyUrl, Field, field_validator, model_validator
    from pydantic_settings import BaseSettings, SettingsConfigDict

    _PYDANTIC_V2 = True
except ImportError:  # pragma: no cover
    # Graceful degradation: if pydantic is not installed yet (e.g. during
    # project bootstrapping) we expose a minimal stub so that import-only
    # consumers can still load the module.
    BaseSettings = object  # type: ignore[misc,assignment]
    Field = lambda *a, **kw: None  # type: ignore[assignment]

    def field_validator(*a, **kw):  # type: ignore[misc]
        return lambda f: f

    def model_validator(**kw):  # type: ignore[misc]
        return lambda f: f

    _PYDANTIC_V2 = False


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class Environment(str, Enum):
    """Deployment environment identifier."""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"
    TESTING = "testing"


class LogLevel(str, Enum):
    """Logging verbosity levels (mirrors Python's ``logging`` module)."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class ResourceTier(str, Enum):
    """Customer resource allocation tier (see spec Section 12.1)."""

    BASIC = "basic"
    STANDARD = "standard"
    PREMIUM = "premium"
    ENTERPRISE = "enterprise"


class LLMProvider(str, Enum):
    """Supported LLM provider identifiers (routed via LiteLLM)."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    OPENROUTER = "openrouter"
    OLLAMA = "ollama"
    CUSTOM = "custom"


# ---------------------------------------------------------------------------
# Resource limits by tier
# ---------------------------------------------------------------------------

TIER_LIMITS: Dict[ResourceTier, Dict[str, Any]] = {
    ResourceTier.BASIC: {
        "max_agents": 3,
        "max_memory_entries": 10_000,
        "max_workflow_steps": 10,
        "max_scheduled_jobs": 5,
        "storage_gb": 10,
        "ram_gb": 2,
        "cpu_cores": 1,
    },
    ResourceTier.STANDARD: {
        "max_agents": 5,
        "max_memory_entries": 50_000,
        "max_workflow_steps": 25,
        "max_scheduled_jobs": 20,
        "storage_gb": 25,
        "ram_gb": 4,
        "cpu_cores": 2,
    },
    ResourceTier.PREMIUM: {
        "max_agents": 10,
        "max_memory_entries": 200_000,
        "max_workflow_steps": 50,
        "max_scheduled_jobs": 100,
        "storage_gb": 50,
        "ram_gb": 8,
        "cpu_cores": 4,
    },
    ResourceTier.ENTERPRISE: {
        "max_agents": -1,  # unlimited
        "max_memory_entries": -1,
        "max_workflow_steps": -1,
        "max_scheduled_jobs": -1,
        "storage_gb": 100,
        "ram_gb": 16,
        "cpu_cores": 8,
    },
}


# ---------------------------------------------------------------------------
# Settings classes
# ---------------------------------------------------------------------------


if _PYDANTIC_V2:

    class DatabaseSettings(BaseSettings):
        """Database connection settings.

        Attributes:
            url: SQLAlchemy async database URL.
            pool_size: Number of persistent connections in the pool.
            max_overflow: Allowed overflow connections beyond ``pool_size``.
            pool_timeout: Seconds to wait before giving up acquiring a
                connection.
            echo: If ``True``, log all SQL statements (use only in
                ``development``).
            alembic_ini_path: Path to the Alembic configuration file.
        """

        model_config = SettingsConfigDict(env_prefix="MINDYARN_DB_", extra="ignore")

        url: str = Field(
            default="sqlite+aiosqlite:///mindyarn.db",
            description="SQLAlchemy async database URL.",
        )
        pool_size: int = Field(default=5, ge=1, le=100)
        max_overflow: int = Field(default=10, ge=0, le=50)
        pool_timeout: int = Field(default=30, ge=1, le=300)
        echo: bool = Field(default=False)
        alembic_ini_path: str = Field(default="alembic.ini")

    class RedisSettings(BaseSettings):
        """Redis connection settings.

        Redis is used as the Celery message broker and as the caching layer.

        Attributes:
            url: Full Redis URL (``redis[s]://[[user]:[pass]@]host[:port]/db``).
            max_connections: Connection pool maximum.
            socket_timeout: Per-operation timeout in seconds.
            key_prefix: Prefix applied to all keys set by MindYarn.
        """

        model_config = SettingsConfigDict(env_prefix="MINDYARN_REDIS_", extra="ignore")

        url: str = Field(default="redis://localhost:6379/0")
        max_connections: int = Field(default=20, ge=1)
        socket_timeout: int = Field(default=5, ge=1)
        key_prefix: str = Field(default="mindyarn:")

    class LLMSettings(BaseSettings):
        """LLM provider configuration.

        MindYarn routes all LLM calls through LiteLLM so most providers can be
        swapped without changing agent code.

        Attributes:
            provider: Which LLM provider to use.
            api_key: API key for the selected provider.
            model: Model identifier in LiteLLM format (e.g. ``"gpt-4o"``).
            base_url: Custom endpoint for self-hosted or OpenRouter-routed
                models.
            max_tokens: Hard cap on tokens generated per LLM call.
            temperature: Sampling temperature.
            request_timeout: HTTP timeout in seconds for LLM calls.
        """

        model_config = SettingsConfigDict(env_prefix="MINDYARN_LLM_", extra="ignore")

        provider: LLMProvider = Field(default=LLMProvider.OPENAI)
        api_key: Optional[str] = Field(default=None)
        model: str = Field(default="gpt-4o")
        base_url: Optional[str] = Field(default=None)
        max_tokens: int = Field(default=4096, ge=1, le=128_000)
        temperature: float = Field(default=0.7, ge=0.0, le=2.0)
        request_timeout: int = Field(default=60, ge=1, le=600)

    class VectorStoreSettings(BaseSettings):
        """Vector database settings.

        Attributes:
            backend: ``"chromadb"`` or ``"faiss"`` (FAISS used as fallback).
            persist_directory: Local path for ChromaDB persistent storage.
            collection_prefix: Prefix applied to all ChromaDB collection names.
            embedding_model: Sentence-transformer model name used to generate
                embeddings.
            embedding_dimensions: Dimensionality of the embedding vectors.
        """

        model_config = SettingsConfigDict(env_prefix="MINDYARN_VECTOR_", extra="ignore")

        backend: str = Field(default="chromadb")
        persist_directory: str = Field(default="./data/chromadb")
        collection_prefix: str = Field(default="mindyarn_")
        embedding_model: str = Field(default="all-MiniLM-L6-v2")
        embedding_dimensions: int = Field(default=384, ge=64, le=4096)

    class ObservabilitySettings(BaseSettings):
        """Observability and telemetry settings.

        Attributes:
            otlp_endpoint: OpenTelemetry collector gRPC endpoint.
            service_name: Service name reported to the observability backend.
            sentry_dsn: Sentry DSN for error tracking.  ``None`` disables
                Sentry.
            prometheus_port: Port on which the Prometheus metrics endpoint is
                exposed.  ``0`` disables the endpoint.
        """

        model_config = SettingsConfigDict(env_prefix="MINDYARN_OTEL_", extra="ignore")

        otlp_endpoint: Optional[str] = Field(default=None)
        service_name: str = Field(default="mindyarn")
        sentry_dsn: Optional[str] = Field(default=None)
        prometheus_port: int = Field(default=0, ge=0, le=65535)

    class Settings(BaseSettings):
        """Top-level application settings.

        This is the primary settings object.  Obtain an instance via
        :func:`get_settings` rather than constructing it directly in
        application code.

        Attributes:
            env: Deployment environment.
            version: Framework version (read from package metadata).
            debug: Enable debug-mode features (never enable in production).
            secret_key: HMAC secret for signing tokens and webhooks.
            log_level: Minimum log level emitted.
            log_json: Emit logs as JSON when ``True`` (default in non-dev).
            customer_id: Identifier of the customer whose container is
                running this process.  Injected by the container orchestrator.
            default_timezone: IANA timezone string used when user TZ is unknown.
            allowed_hosts: List of host names accepted by the HTTP server.
            cors_origins: Allowed CORS origins.
            database: Nested database settings.
            redis: Nested Redis settings.
            llm: Nested LLM settings.
            vector_store: Nested vector store settings.
            observability: Nested observability settings.
        """

        model_config = SettingsConfigDict(
            env_prefix="MINDYARN_",
            env_file=".env",
            env_file_encoding="utf-8",
            env_nested_delimiter="__",
            extra="ignore",
            case_sensitive=False,
        )

        # Core
        env: Environment = Field(default=Environment.DEVELOPMENT)
        version: str = Field(default="0.1.0")
        debug: bool = Field(default=False)
        secret_key: str = Field(
            default="CHANGE-ME-THIS-IS-NOT-SAFE-FOR-PRODUCTION",
            min_length=32,
        )

        # Logging
        log_level: LogLevel = Field(default=LogLevel.INFO)
        log_json: bool = Field(default=True)

        # Container / multi-tenant
        customer_id: Optional[str] = Field(
            default=None,
            description="Set by the container orchestrator per customer.",
        )
        default_timezone: str = Field(default="UTC")
        resource_tier: ResourceTier = Field(default=ResourceTier.STANDARD)

        # HTTP server
        host: str = Field(default="0.0.0.0")
        port: int = Field(default=8000, ge=1, le=65535)
        allowed_hosts: List[str] = Field(default_factory=lambda: ["*"])
        cors_origins: List[str] = Field(default_factory=list)

        # Worker
        celery_broker_url: Optional[str] = Field(default=None)
        celery_result_backend: Optional[str] = Field(default=None)

        # jCodeMunch
        jcodemunch_endpoint: str = Field(
            default="https://j.gravelle.us/jCodeMunch/"
        )
        jcodemunch_api_key: Optional[str] = Field(default=None)
        jcodemunch_cache_ttl: int = Field(default=3600, ge=0)

        # Nested settings groups
        database: DatabaseSettings = Field(default_factory=DatabaseSettings)
        redis: RedisSettings = Field(default_factory=RedisSettings)
        llm: LLMSettings = Field(default_factory=LLMSettings)
        vector_store: VectorStoreSettings = Field(
            default_factory=VectorStoreSettings
        )
        observability: ObservabilitySettings = Field(
            default_factory=ObservabilitySettings
        )

        # ------------------------------------------------------------------
        # Validators
        # ------------------------------------------------------------------

        @field_validator("secret_key")
        @classmethod
        def _validate_secret_key(cls, v: str, info: Any) -> str:
            # Warn (but allow) the default key in non-production environments.
            unsafe = "CHANGE-ME"
            data = getattr(info, "data", {})
            env = data.get("env", Environment.DEVELOPMENT)
            if env == Environment.PRODUCTION and unsafe in v:
                raise ValueError(
                    "secret_key must be changed from the default value in "
                    "production.  Set MINDYARN_SECRET_KEY in your environment."
                )
            return v

        @model_validator(mode="after")
        def _sync_celery_urls(self) -> "Settings":
            """Default Celery URLs to the Redis URL when not explicitly set."""
            if self.celery_broker_url is None:
                self.celery_broker_url = self.redis.url
            if self.celery_result_backend is None:
                self.celery_result_backend = self.redis.url
            return self

        # ------------------------------------------------------------------
        # Helpers
        # ------------------------------------------------------------------

        def get_tier_limits(self) -> Dict[str, Any]:
            """Return resource limits for the configured :attr:`resource_tier`."""
            return TIER_LIMITS[self.resource_tier]

        def is_production(self) -> bool:
            """Return ``True`` when running in the production environment."""
            return self.env == Environment.PRODUCTION

        def is_development(self) -> bool:
            """Return ``True`` when running in the development environment."""
            return self.env == Environment.DEVELOPMENT

        def is_testing(self) -> bool:
            """Return ``True`` when running under the test suite."""
            return self.env == Environment.TESTING

else:  # pragma: no cover
    # Minimal stub for import-time compatibility when pydantic is absent.
    class Settings:  # type: ignore[no-redef]
        """Stub Settings class – install pydantic and pydantic-settings."""

        def __init__(self, **kwargs: Any) -> None:
            self.__dict__.update(kwargs)


# ---------------------------------------------------------------------------
# Customer settings overlay
# ---------------------------------------------------------------------------


class CustomerSettings:
    """Runtime configuration overlay for a specific customer.

    Customer settings extend the global :class:`Settings` with per-customer
    overrides stored in the database or injected by the container orchestrator.
    They are *not* Pydantic models because they are loaded at runtime, not at
    startup.

    Args:
        customer_id: Unique customer identifier.
        resource_tier: Customer's subscription tier.
        timezone: IANA timezone string for the customer.
        llm_provider: Override the global LLM provider for this customer.
        llm_model: Override the global LLM model for this customer.
        feature_flags: Dictionary of feature-flag overrides.
        metadata: Arbitrary key-value pairs for downstream use.
    """

    def __init__(
        self,
        *,
        customer_id: str,
        resource_tier: ResourceTier = ResourceTier.STANDARD,
        timezone: str = "UTC",
        llm_provider: Optional[LLMProvider] = None,
        llm_model: Optional[str] = None,
        feature_flags: Optional[Dict[str, bool]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.customer_id: str = customer_id
        self.resource_tier: ResourceTier = resource_tier
        self.timezone: str = timezone
        self.llm_provider: Optional[LLMProvider] = llm_provider
        self.llm_model: Optional[str] = llm_model
        self.feature_flags: Dict[str, bool] = feature_flags or {}
        self.metadata: Dict[str, Any] = metadata or {}

    def get_limits(self) -> Dict[str, Any]:
        """Return resource limits for this customer's tier.

        Returns:
            Dictionary of resource limit keys and their values for this
            customer's :attr:`resource_tier`.
        """
        return TIER_LIMITS[self.resource_tier]

    def get_tier_limits(self) -> Dict[str, Any]:
        """Return resource limits for this customer's tier.

        Alias for :meth:`get_limits` kept for backwards compatibility.
        """
        return self.get_limits()

    def feature_enabled(self, flag: str) -> bool:
        """Check whether a feature flag is enabled for this customer.

        Args:
            flag: Feature flag name.

        Returns:
            ``True`` if the flag is explicitly set to ``True``.
        """
        return self.feature_flags.get(flag, False)

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"CustomerSettings(customer_id={self.customer_id!r}, "
            f"tier={self.resource_tier.value!r})"
        )


# ---------------------------------------------------------------------------
# Singleton accessor
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide :class:`Settings` singleton.

    The instance is created on the first call and cached for all subsequent
    calls.  In tests, call ``get_settings.cache_clear()`` before constructing
    a fresh instance with different environment variables.

    Returns:
        The global :class:`Settings` instance.

    Example::

        from mindyarn.config import get_settings

        settings = get_settings()
        print(settings.env)  # Environment.DEVELOPMENT
    """
    return Settings()


def get_customer_settings(
    customer_id: str,
    *,
    resource_tier: ResourceTier = ResourceTier.STANDARD,
    timezone: str = "UTC",
    feature_flags: Optional[Dict[str, bool]] = None,
) -> CustomerSettings:
    """Construct a :class:`CustomerSettings` overlay for *customer_id*.

    In a full implementation this would fetch overrides from the database.
    For Phase 0 it returns a settings object built from the provided arguments.

    Args:
        customer_id: Unique customer identifier.
        resource_tier: Customer's subscription tier.
        timezone: IANA timezone string.
        feature_flags: Optional feature flag overrides.

    Returns:
        A :class:`CustomerSettings` instance for the given customer.
    """
    return CustomerSettings(
        customer_id=customer_id,
        resource_tier=resource_tier,
        timezone=timezone,
        feature_flags=feature_flags,
    )


# ---------------------------------------------------------------------------
# Public re-exports
# ---------------------------------------------------------------------------

__all__ = [
    # Enumerations
    "Environment",
    "LogLevel",
    "ResourceTier",
    "LLMProvider",
    # Settings classes
    "DatabaseSettings",
    "RedisSettings",
    "LLMSettings",
    "VectorStoreSettings",
    "ObservabilitySettings",
    "Settings",
    "CustomerSettings",
    # Constants
    "TIER_LIMITS",
    # Accessors
    "get_settings",
    "get_customer_settings",
]
