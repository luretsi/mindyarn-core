"""
Workflows endpoint — create and manage multi-step workflows.
Phase 0 stub.  Full implementation: Phase 2 (Workflow Engine).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

router = APIRouter()


@router.get("", summary="List workflows")
async def list_workflows() -> list[dict[str, str]]:
    """List all workflow definitions and running instances."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Workflows not yet implemented — Phase 2",
    )


@router.post("/{workflow_id}/start", summary="Start a workflow")
async def start_workflow(workflow_id: str) -> dict[str, str]:
    """Start a new workflow instance."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Workflows not yet implemented — Phase 2",
    )


@router.post("/{instance_id}/resume", summary="Resume a paused workflow")
async def resume_workflow(instance_id: str) -> dict[str, str]:
    """Resume a paused workflow instance."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Workflows not yet implemented — Phase 2",
    )
