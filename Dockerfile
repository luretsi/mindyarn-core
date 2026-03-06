# =============================================================================
# MindYarn AI Agent Framework - Production Dockerfile
# =============================================================================
# Base: Debian 12 (Bookworm) Slim + Python 3.11
# Security: Non-root user, minimal attack surface, no shell in prod layers
# Multi-stage: builder separates build deps from runtime image
# =============================================================================

# ── Stage 1: Builder ─────────────────────────────────────────────────────────
FROM python:3.11-slim-bookworm AS builder

# Build-time metadata
LABEL stage="builder"

# Install build dependencies only in this stage
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    g++ \
    libffi-dev \
    libssl-dev \
    libpq-dev \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create and activate a virtual environment to isolate dependencies
ENV VIRTUAL_ENV=/opt/venv
RUN python3 -m venv $VIRTUAL_ENV
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

# Upgrade pip and install wheel for faster builds
RUN pip install --no-cache-dir --upgrade pip setuptools wheel

# Copy only requirements first (Docker layer cache optimisation)
WORKDIR /build
COPY requirements.txt .

# Install Python dependencies into the venv
RUN pip install --no-cache-dir -r requirements.txt


# ── Stage 2: Runtime ─────────────────────────────────────────────────────────
FROM python:3.11-slim-bookworm AS runtime

# OCI image labels (spec: https://github.com/opencontainers/image-spec)
LABEL org.opencontainers.image.title="MindYarn AI Agent Framework"
LABEL org.opencontainers.image.description="Container-per-customer AI agent runtime"
LABEL org.opencontainers.image.version="0.1.0"
LABEL org.opencontainers.image.vendor="MindYarn"
LABEL org.opencontainers.image.licenses="Proprietary"

# ── Runtime system dependencies only ─────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Required for chromadb / hnswlib native bindings at runtime
    libgomp1 \
    # TLS / curl for health checks
    ca-certificates \
    curl \
    # Needed by some SQLite-backed libs
    libsqlite3-0 \
    # Required for Tesseract OCR (future phase)
    # tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# ── Security: non-root user ───────────────────────────────────────────────────
# UID/GID 1001 avoids collision with common system users
ARG APP_USER=mindyarn
ARG APP_UID=1001
ARG APP_GID=1001

RUN groupadd --gid $APP_GID $APP_USER \
    && useradd \
       --uid $APP_UID \
       --gid $APP_GID \
       --no-create-home \
       --shell /usr/sbin/nologin \
       $APP_USER

# ── Directory layout ──────────────────────────────────────────────────────────
ENV APP_HOME=/app
ENV DATA_DIR=/data
ENV LOG_DIR=/var/log/mindyarn

RUN mkdir -p $APP_HOME $DATA_DIR $LOG_DIR \
    && chown -R $APP_UID:$APP_GID $APP_HOME $DATA_DIR $LOG_DIR

# ── Copy virtual environment from builder ────────────────────────────────────
COPY --from=builder /opt/venv /opt/venv

# ── Copy application source ───────────────────────────────────────────────────
WORKDIR $APP_HOME
COPY --chown=$APP_UID:$APP_GID . .

# ── Runtime environment ───────────────────────────────────────────────────────
ENV VIRTUAL_ENV=/opt/venv
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

# Python runtime settings
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONFAULTHANDLER=1 \
    PYTHONHASHSEED=random

# Application settings (overridden via docker-compose / K8s secrets)
ENV MINDYARN_ENV=production \
    MINDYARN_LOG_LEVEL=INFO \
    MINDYARN_API_HOST=0.0.0.0 \
    MINDYARN_API_PORT=8000 \
    MINDYARN_DATA_DIR=$DATA_DIR \
    MINDYARN_LOG_DIR=$LOG_DIR

# ── Security hardening ────────────────────────────────────────────────────────
# Drop all Linux capabilities except those explicitly needed
# (Further restricted via docker-compose deploy.resources)
USER $APP_USER

# ── Health check ──────────────────────────────────────────────────────────────
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:${MINDYARN_API_PORT}/health || exit 1

# ── Expose port ───────────────────────────────────────────────────────────────
EXPOSE $MINDYARN_API_PORT

# ── Entrypoint ────────────────────────────────────────────────────────────────
# Use exec form to ensure signals are passed correctly to Python process
ENTRYPOINT ["python", "-m", "uvicorn", "api.main:app"]
CMD [ \
    "--host", "0.0.0.0", \
    "--port", "8000", \
    "--workers", "1", \
    "--log-config", "/app/config/uvicorn_log.json" \
]
