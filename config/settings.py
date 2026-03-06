"""
MindYarn Configuration — top-level shim
========================================
This module re-exports everything from ``mindyarn.config``, which is the
canonical settings implementation.  All application code should import from
here (``from config.settings import get_settings``), while the richer
``mindyarn.config`` module remains the single source of truth.

Why a shim?
    The project root packages (``api/``, ``agents/``, ``config/``, …) live
    directly under ``/app`` inside the container.  The legacy ``mindyarn/``
    sub-package contains the most complete implementation, so we delegate to
    it rather than duplicating logic.

Usage::

    from config.settings import get_settings, Settings, CustomerSettings
    from config.settings import Environment, LogLevel, ResourceTier, LLMProvider

    settings = get_settings()
    customer_cfg = get_customer_settings("cust-42")
"""

from __future__ import annotations

# Re-export the entire public API from the canonical implementation.
from mindyarn.config import (
    TIER_LIMITS,
    CustomerSettings,
    DatabaseSettings,
    Environment,
    LLMProvider,
    LLMSettings,
    LogLevel,
    ObservabilitySettings,
    RedisSettings,
    ResourceTier,
    Settings,
    VectorStoreSettings,
    get_customer_settings,
    get_settings,
)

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
