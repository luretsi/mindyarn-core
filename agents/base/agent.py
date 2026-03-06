"""
Agent Base Class
================
Abstract base class that all MindYarn agents must inherit from.
Defines the agent lifecycle, interface contracts, and common utilities.

Agent Lifecycle (per spec Section 4.3):
    Spawn → Initialize → Active ↔ Idle → Hibernate → Terminate
"""

from __future__ import annotations

import abc
import uuid
from datetime import datetime, timezone
UTC = timezone.utc
from enum import Enum
from typing import Any

from config.logging import get_logger

logger = get_logger(__name__)


class AgentStatus(str, Enum):
    """Agent lifecycle status values."""

    SPAWNED = "spawned"
    INITIALIZING = "initializing"
    ACTIVE = "active"
    IDLE = "idle"
    HIBERNATING = "hibernating"
    TERMINATED = "terminated"
    ERROR = "error"


class AgentType(str, Enum):
    """Supported agent type identifiers."""

    MASTER = "master"
    PERSONAL = "personal"
    BUSINESS = "business"
    RESEARCH = "research"
    CREATIVE = "creative"
    TECHNICAL = "technical"
    COMMUNICATION = "communication"
    PROJECT = "project"


class AgentMessage:
    """
    Inter-agent communication message (see spec Section 8.1).

    Attributes:
        id: Unique message identifier (ULIDv4).
        timestamp: UTC creation time.
        from_agent: Sending agent ID.
        to_agent: Receiving agent ID.
        message_type: query | delegate | collaborate | broadcast | response | error
        payload: Message-specific content.
        metadata: Priority, timeout, and routing hints.
    """

    def __init__(
        self,
        from_agent: str,
        to_agent: str,
        message_type: str,
        payload: dict[str, Any],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.id = str(uuid.uuid4())
        self.timestamp = datetime.now(UTC).isoformat()
        self.from_agent = from_agent
        self.to_agent = to_agent
        self.message_type = message_type
        self.payload = payload
        self.metadata = metadata or {"priority": "normal", "timeout": 30_000}

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol": "mindyarn-agent-ipc",
            "version": "1.0",
            "message": {
                "id": self.id,
                "timestamp": self.timestamp,
                "from_agent": self.from_agent,
                "to_agent": self.to_agent,
                "type": self.message_type,
                "payload": self.payload,
                "metadata": self.metadata,
            },
        }


class BaseAgent(abc.ABC):
    """
    Abstract base class for all MindYarn agents.

    Concrete agent classes must implement:
        - ``agent_type``: class-level AgentType declaration
        - ``initialize()``: async setup (load prompts, connect tools)
        - ``process(message)``: handle an incoming message or user request
        - ``hibernate()``: save state before sleeping

    Example::

        class PersonalAgent(BaseAgent):
            agent_type = AgentType.PERSONAL

            async def initialize(self) -> None:
                await super().initialize()
                # Load personal domain prompts
                # Connect calendar tools

            async def process(self, message: str, **kwargs) -> str:
                # Route to appropriate sub-handler
                ...
    """

    # Subclasses must declare their type
    agent_type: AgentType

    def __init__(
        self,
        agent_id: str | None = None,
        customer_id: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.agent_id = agent_id or f"{self.agent_type.value}-{uuid.uuid4().hex[:8]}"
        self.customer_id = customer_id
        self.config = config or {}
        self.status = AgentStatus.SPAWNED
        self.created_at = datetime.now(UTC)
        self.last_active_at: datetime | None = None
        self._logger = get_logger(f"agent.{self.agent_type.value}.{self.agent_id}")

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """
        Initialize the agent: load prompts, connect to memory namespace,
        register tools. Call ``super().initialize()`` in subclasses.
        """
        self.status = AgentStatus.INITIALIZING
        self._logger.info("agent.initializing", agent_id=self.agent_id)
        # TODO Phase 1: Load memory namespace from ChromaDB
        # TODO Phase 1: Register agent in the agent registry
        self.status = AgentStatus.ACTIVE
        self._logger.info("agent.ready", agent_id=self.agent_id)

    @abc.abstractmethod
    async def process(self, message: str, **kwargs: Any) -> str:
        """
        Process an incoming user message or agent request.

        Args:
            message: The input text to process.
            **kwargs: Additional context (session_id, memory_context, etc.)

        Returns:
            The agent's response as a string.
        """
        ...

    async def hibernate(self) -> None:
        """
        Persist agent state and release active resources.
        Called when the agent should sleep to save resources.
        """
        self._logger.info("agent.hibernating", agent_id=self.agent_id)
        self.status = AgentStatus.HIBERNATING
        # TODO Phase 1: Serialize and persist agent state to database

    async def terminate(self) -> None:
        """
        Perform a clean shutdown: flush buffers, close connections.
        """
        self._logger.info("agent.terminating", agent_id=self.agent_id)
        self.status = AgentStatus.TERMINATED
        # TODO Phase 1: Deregister from agent registry

    # ── Inter-agent communication ─────────────────────────────────────────────

    async def send_message(
        self,
        to_agent_id: str,
        message_type: str,
        payload: dict[str, Any],
    ) -> AgentMessage:
        """
        Send a message to another agent.
        Phase 0: creates the message object; dispatch handled by orchestrator.

        Args:
            to_agent_id: Target agent's ID.
            message_type: query | delegate | collaborate | broadcast
            payload: Message content dict.

        Returns:
            The constructed AgentMessage.
        """
        msg = AgentMessage(
            from_agent=self.agent_id,
            to_agent=to_agent_id,
            message_type=message_type,
            payload=payload,
        )
        self._logger.debug(
            "agent.message_sent",
            from_agent=self.agent_id,
            to_agent=to_agent_id,
            msg_type=message_type,
            msg_id=msg.id,
        )
        # TODO Phase 2: Route via orchestration.router.RouterEngine
        return msg

    # ── Helpers ───────────────────────────────────────────────────────────────

    def mark_active(self) -> None:
        """Update last-active timestamp and set status to ACTIVE."""
        self.last_active_at = datetime.now(UTC)
        self.status = AgentStatus.ACTIVE

    def to_dict(self) -> dict[str, Any]:
        """Serialise agent metadata for the API agents endpoint."""
        return {
            "agent_id": self.agent_id,
            "agent_type": self.agent_type.value,
            "status": self.status.value,
            "customer_id": self.customer_id,
            "created_at": self.created_at.isoformat(),
            "last_active_at": (
                self.last_active_at.isoformat() if self.last_active_at else None
            ),
        }

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"agent_id={self.agent_id!r}, "
            f"status={self.status.value!r})"
        )
