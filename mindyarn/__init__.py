"""MindYarn AI Agent Framework.

MindYarn is an AI-powered "second brain" system for capturing, organising,
retrieving, and acting on personal and professional knowledge.  This package
contains the core runtime that powers the intelligent agent ecosystem.

Package layout::

    mindyarn/
    ├── base/       – Abstract base classes and protocols for every subsystem
    ├── config/     – Pydantic-based configuration management
    ├── logging/    – Structured JSON logging and OpenTelemetry tracing
    └── db/         – SQLAlchemy models, connection management, Alembic setup

Example usage::

    from mindyarn.config import get_settings
    from mindyarn.logging import get_logger

    logger = get_logger(__name__)
    settings = get_settings()
    logger.info("MindYarn framework initialised", version=settings.version)
"""

__version__ = "0.1.0"
__author__ = "MindYarn Team"
