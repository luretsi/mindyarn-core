"""
Chat endpoint — primary user interaction interface.

Routes user messages through the MasterAgent and specialist agents,
returning structured responses with agent attribution and session continuity.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# Module-level agent stack (initialised lazily on first request)
# ---------------------------------------------------------------------------

_master_agent = None
_agent_stack_initialised: bool = False


async def _get_master_agent():
    """Return the module-level MasterAgent, initialising it on first call."""
    global _master_agent, _agent_stack_initialised

    if _agent_stack_initialised:
        return _master_agent

    from mindyarn.agents import MasterAgent
    from mindyarn.agents.agent_registry import AgentRegistry, RegistryEntry
    from mindyarn.agents.router import Router
    from mindyarn.base import AgentConfig
    from mindyarn.memory.context_manager import ContextManager
    from mindyarn.memory.vector_store import EmbeddingProvider, VectorStore, VectorStoreBackend

    # Build the shared registry and register specialist agents
    registry = AgentRegistry()
    registry.register(
        RegistryEntry(
            agent_id="business-agent",
            agent_type="business",
            memory_namespace="business",
            capabilities=[
                "revenue", "sales", "invoice", "customer", "profit",
                "expense", "payment", "contract", "financial", "budget",
                "forecast", "income", "billing",
            ],
        )
    )
    registry.register(
        RegistryEntry(
            agent_id="personal-agent",
            agent_type="personal",
            memory_namespace="personal",
            capabilities=[
                "calendar", "schedule", "reminder", "appointment", "health",
                "fitness", "habit", "goal", "personal", "todo",
            ],
        )
    )

    router_instance = Router(registry)

    vector_store = VectorStore(
        namespace="master",
        backend=VectorStoreBackend.MEMORY,
        embedding_provider=EmbeddingProvider.MOCK,
    )

    context_manager = ContextManager()

    config = AgentConfig(agent_id="master-agent", agent_type="master")
    master = MasterAgent(
        config,
        router=router_instance,
        registry=registry,
        vector_store=vector_store,
        context_manager=context_manager,
    )
    await master.initialize()

    _master_agent = master
    _agent_stack_initialised = True

    logger.info("chat.agent_stack_initialised")
    return _master_agent


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    """Incoming chat message from the user."""

    message: str = Field(..., min_length=1, max_length=32_768, description="User message")
    session_id: str | None = Field(None, description="Session ID for context continuity")
    agent_id: str | None = Field(None, description="Target specific agent (optional)")


class ChatResponse(BaseModel):
    """Agent response to a chat message."""

    response: str
    agent_id: str
    session_id: str
    usage: dict[str, int] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=ChatResponse,
    summary="Send a message to the AI agent",
    status_code=status.HTTP_200_OK,
)
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    """
    Main chat interface.

    Routes the message to the appropriate specialist agent via the Master Agent,
    retrieves session context from memory, and returns a structured response.

    Authentication is enforced by ``AuthMiddleware`` — the decoded JWT payload
    is available at ``request.state.token_payload``.
    """
    # Auth is enforced by middleware; payload is already validated
    token_payload = request.state.token_payload
    user_id: str = token_payload.sub
    customer_id: str = token_payload.cid

    effective_session = body.session_id or str(uuid.uuid4())

    try:
        master = await _get_master_agent()
    except Exception as exc:
        logger.exception("chat.agent_stack_init_failed error=%s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Agent stack is temporarily unavailable. Please retry.",
        ) from exc

    try:
        from mindyarn.agents.router import RoutingError
        from mindyarn.base import AgentError

        agent_response = await master.process(
            body.message,
            session_id=effective_session,
        )
    except RoutingError as exc:
        logger.warning(
            "chat.routing_failed user_id=%s session_id=%s error=%s",
            user_id,
            effective_session,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No agent available to handle this request.",
        ) from exc
    except AgentError as exc:
        logger.error(
            "chat.agent_error user_id=%s session_id=%s error=%s",
            user_id,
            effective_session,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while processing your request.",
        ) from exc

    logger.info(
        "chat.response_sent user_id=%s session_id=%s agent_id=%s",
        user_id,
        effective_session,
        agent_response.agent_id,
    )

    return ChatResponse(
        response=agent_response.content,
        agent_id=agent_response.agent_id,
        session_id=effective_session,
        usage={},
    )
