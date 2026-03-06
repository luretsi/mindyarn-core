"""API v1 router — aggregates all v1 endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from api.v1.endpoints import agents, auth, chat, health, memory, schedules, workflows

api_router = APIRouter()

# Each sub-router has its own prefix and tags for OpenAPI grouping
api_router.include_router(health.router, prefix="/v1", tags=["health"])
api_router.include_router(auth.router, prefix="/v1/auth", tags=["auth"])
api_router.include_router(chat.router, prefix="/v1/chat", tags=["chat"])
api_router.include_router(agents.router, prefix="/v1/agents", tags=["agents"])
api_router.include_router(memory.router, prefix="/v1/memory", tags=["memory"])
api_router.include_router(workflows.router, prefix="/v1/workflows", tags=["workflows"])
api_router.include_router(schedules.router, prefix="/v1/schedules", tags=["schedules"])
