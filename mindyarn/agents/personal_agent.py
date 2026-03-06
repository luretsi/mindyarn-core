"""
Personal Life Agent
===================
Specialist agent for managing personal life domains: calendar, health tracking,
habit management, and daily life summaries.

Spec Reference: Section 4, F-005 — Personal Life Agent
Implementation: Phase 1.2 — Agent Runtime
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

UTC = timezone.utc

from agents.base.agent import AgentMessage, AgentType, BaseAgent
from mindyarn.agents.llm_client import LLMClient, LLMError
from mindyarn.agents.prompts.personal_prompts import PersonalPrompts
from mindyarn.agents.tools.calendar import CalendarEvent, CalendarTool
from mindyarn.agents.tools.health_tracker import HealthTracker
from config.logging import get_logger
from mindyarn.memory.context_manager import ContextManager

logger = get_logger(__name__)

# Memory namespace for personal domain (isolated from business data)
PERSONAL_NAMESPACE = "personal"


class PersonalAgent(BaseAgent):
    """
    Personal Life Agent — manages the user's personal domain.

    Responsibilities:
        - Calendar management (events, scheduling, conflict detection)
        - Health metric tracking (weight, heart rate, sleep, steps, etc.)
        - Habit definition and completion tracking with streak analysis
        - Daily summaries, morning briefings, and evening reviews

    Memory:
        Uses the ``"personal"`` namespace in the shared vector store and a
        dedicated :class:`ContextManager` for session working memory.

    Tools:
        - :class:`~mindyarn.agents.tools.calendar.CalendarTool` — calendar CRUD & free/busy
        - :class:`~mindyarn.agents.tools.health_tracker.HealthTracker` — metric logging & summaries

    Example::

        agent = PersonalAgent(customer_id="cust-abc123")
        await agent.initialize()
        response = await agent.process("What's on my calendar tomorrow?")
    """

    agent_type = AgentType.PERSONAL

    def __init__(
        self,
        agent_id: str | None = None,
        customer_id: str | None = None,
        config: dict[str, Any] | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        super().__init__(agent_id=agent_id, customer_id=customer_id, config=config)

        # Domain tools — initialised lazily in initialize()
        self._calendar: CalendarTool | None = None
        self._health_tracker: HealthTracker | None = None

        # Prompts library
        self._prompts = PersonalPrompts()

        # Session working memory
        self._context_manager: ContextManager | None = None

        # LLM client — injected or created lazily
        self._llm: LLMClient | None = llm_client

        # Autonomy level from config (0.0 = fully manual, 1.0 = fully autonomous)
        self._autonomy_level: float = float(
            (config or {}).get("autonomy_level", 0.5)
        )

        # Cumulative LLM usage tracking
        self._total_llm_tokens: int = 0
        self._total_llm_cost: float = 0.0

        self._logger = get_logger(
            f"agent.personal.{self.agent_id}"
        )

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """
        Initialize the Personal Life Agent.

        Sets up:
        - Calendar tool
        - Health tracker
        - Session context manager with personal namespace
        - Loads system prompt into context

        Raises:
            RuntimeError: If tool initialization fails.
        """
        await super().initialize()

        # Instantiate tools
        self._calendar = CalendarTool()
        self._health_tracker = HealthTracker(namespace=PERSONAL_NAMESPACE)

        # Create context manager with personal namespace
        session_id = f"{self.agent_id}-session"
        self._context_manager = ContextManager(
            session_id=session_id,
            default_namespace=PERSONAL_NAMESPACE,
            max_tokens_per_session=int(
                self.config.get("max_context_tokens", 4096)
            ),
        )

        # Seed the context with the system prompt as a high-importance system turn
        self._context_manager.add_turn(
            role="system",
            content=self._prompts.system_prompt(),
            importance=1.0,
        )

        self._logger.info(
            "personal_agent.initialized",
            agent_id=self.agent_id,
            customer_id=self.customer_id,
            autonomy_level=self._autonomy_level,
        )

    async def hibernate(self) -> None:
        """Persist session context and release active resources."""
        if self._context_manager is not None:
            session_data = self._context_manager.serialize_session()
            self._logger.debug(
                "personal_agent.hibernating",
                agent_id=self.agent_id,
                context_bytes=len(session_data.encode()),
            )
        await super().hibernate()

    async def terminate(self) -> None:
        """Clean shutdown: flush context, close tool connections."""
        self._calendar = None
        self._health_tracker = None
        if self._context_manager is not None:
            # Close all active sessions
            for sid in list(self._context_manager._sessions.keys()):
                self._context_manager.close_session(sid)
        await super().terminate()

    # ── Core process ──────────────────────────────────────────────────────────

    async def process(self, message: str, **kwargs: Any) -> str:
        """
        Process an incoming user message or agent request.

        Routes to one of:
        - :meth:`handle_calendar_request` — calendar operations
        - :meth:`handle_health_request` — health tracking
        - :meth:`handle_habit_request` — habit management
        - :meth:`handle_summary_request` — daily summaries
        - :meth:`handle_consultation` — Master Agent consultation

        Args:
            message: The user's message or query.
            **kwargs: Additional context:
                - ``session_id`` (str): Override the default session ID.
                - ``intent`` (str): Pre-classified intent to skip classification.
                - ``from_agent`` (str): Sender agent ID for inter-agent messages.

        Returns:
            The agent's response string.
        """
        self.mark_active()
        session_id: str | None = kwargs.get("session_id")
        intent: str | None = kwargs.get("intent")
        from_agent: str | None = kwargs.get("from_agent")

        self._logger.info(
            "personal_agent.process",
            agent_id=self.agent_id,
            message_preview=message[:80],
            intent=intent,
            from_agent=from_agent,
        )

        # Record user turn in context
        if self._context_manager is not None:
            self._context_manager.add_turn(
                role="user" if not from_agent else "system",
                content=message,
                session_id=session_id,
                importance=0.7,
            )

        # Route by intent (pre-classified or keyword-based)
        resolved_intent = intent or self._classify_intent(message)

        try:
            if resolved_intent == "calendar":
                response = await self.handle_calendar_request(message, **kwargs)
            elif resolved_intent == "health":
                response = await self.handle_health_request(message, **kwargs)
            elif resolved_intent == "habit":
                response = await self.handle_habit_request(message, **kwargs)
            elif resolved_intent == "summary":
                response = await self.handle_summary_request(message, **kwargs)
            elif resolved_intent == "consultation":
                response = await self.handle_consultation(message, **kwargs)
            else:
                response = await self._fallback_response(message)

        except Exception as exc:
            self._logger.error(
                "personal_agent.process_error",
                agent_id=self.agent_id,
                intent=resolved_intent,
                error=str(exc),
            )
            response = (
                "I encountered an error processing your request. "
                f"Please try again or rephrase your message. (Error: {exc})"
            )

        # Record assistant turn in context
        if self._context_manager is not None:
            self._context_manager.add_turn(
                role="assistant",
                content=response,
                session_id=session_id,
                importance=0.6,
            )

        return response

    # ── Domain handlers ───────────────────────────────────────────────────────

    async def handle_calendar_request(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Handle calendar-related requests.

        Supports listing events, creating events, checking free/busy status,
        and detecting scheduling conflicts.

        Args:
            message: The user's calendar request.
            **kwargs: Additional context (e.g. ``start``, ``end`` for filtering).

        Returns:
            Calendar operation result as a human-readable string.
        """
        self._ensure_initialized()
        assert self._calendar is not None

        # Extract optional time window from kwargs
        now = datetime.now(UTC)
        start: datetime = kwargs.get("start", now)
        end: datetime | None = kwargs.get("end")

        self._logger.debug(
            "personal_agent.calendar_request",
            message_preview=message[:80],
        )

        # Resolve the sub-operation from the message text
        msg_lower = message.lower()
        if any(kw in msg_lower for kw in ("add", "create", "schedule", "book")):
            operation = "create"
        elif any(kw in msg_lower for kw in ("delete", "remove", "cancel")):
            operation = "delete"
        elif any(kw in msg_lower for kw in ("update", "change", "edit", "move", "reschedule")):
            operation = "update"
        elif any(kw in msg_lower for kw in ("free", "busy", "available", "availability")):
            operation = "free_busy"
        else:
            operation = "list"

        # Default a 30-day look-ahead window when no end is provided
        effective_end: datetime = end if end is not None else (start + timedelta(days=30))

        if operation == "list":
            events = await self._calendar.list_events(start=start, end=effective_end)
            if not events:
                return "No events found in the requested time window."
            lines = [f"Found {len(events)} event(s):"]
            for event in events:
                lines.append(
                    f"- **{event.title}**: "
                    f"{event.start.strftime('%a %b %d %H:%M')} – "
                    f"{event.end.strftime('%H:%M %Z')}"
                    + (f" @ {event.location}" if event.location else "")
                )
            return "\n".join(lines)

        if operation == "free_busy":
            intervals = await self._calendar.free_busy(start=start, end=effective_end)
            if not intervals:
                return "You are free during the requested period."
            lines = ["Busy intervals:"]
            for iv in intervals:
                lines.append(
                    f"- {iv.start.strftime('%a %b %d %H:%M')} – "
                    f"{iv.end.strftime('%H:%M %Z')}"
                )
            return "\n".join(lines)

        # For create/update/delete: call LLM with prepared prompt
        prompt = self._prompts.calendar_management(
            context={"message": message, "operation": operation}
        )
        llm_response = await self._call_llm_with_prompt(prompt, task="calendar_management")
        if llm_response is not None:
            return llm_response
        return (
            f"[Calendar {operation.upper()} — LLM unavailable]\n"
            f"Prompt prepared for LLM:\n{prompt[:200]}..."
        )

    async def handle_health_request(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Handle health tracking requests.

        Supports logging metrics, generating summaries, and querying history.

        Args:
            message: The user's health request.
            **kwargs: Additional context (e.g. ``days`` for summary period).

        Returns:
            Health operation result as a human-readable string.
        """
        self._ensure_initialized()
        assert self._health_tracker is not None

        days: int = int(kwargs.get("days", 7))
        msg_lower = message.lower()

        self._logger.debug(
            "personal_agent.health_request",
            message_preview=message[:80],
        )

        if any(kw in msg_lower for kw in ("summary", "report", "overview", "how am i")):
            summary = self._health_tracker.generate_summary(days=days)
            return summary.to_markdown()

        # Log operation — call LLM to parse metric name/value from message
        prompt = self._prompts.health_tracking(
            context={"message": message, "days_context": days}
        )
        llm_response = await self._call_llm_with_prompt(prompt, task="health_tracking")
        if llm_response is not None:
            return llm_response
        return (
            f"[Health tracking — LLM unavailable]\n"
            f"To log a metric, use the HealthTracker tool directly.\n"
            f"Prepared prompt:\n{prompt[:200]}..."
        )

    async def handle_habit_request(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Handle habit management requests.

        Supports checking habit status and completing habits.

        Args:
            message: The user's habit request.
            **kwargs: Additional context.

        Returns:
            Habit operation result as a human-readable string.
        """
        self._ensure_initialized()
        assert self._health_tracker is not None

        msg_lower = message.lower()

        self._logger.debug(
            "personal_agent.habit_request",
            message_preview=message[:80],
        )

        if any(kw in msg_lower for kw in ("status", "progress", "how")):
            summary = self._health_tracker.generate_summary(days=30)
            lines = ["**Habit Status (last 30 days)**\n"]
            for habit_stat in summary.habit_stats:
                # habit_stats is a list[dict[str, Any]] (serialised HabitStats)
                streak = habit_stat.get("current_streak", 0)
                rate = habit_stat.get("completion_rate_pct", 0)
                streak_info = f"{streak}d streak" if streak > 0 else "No active streak"
                lines.append(
                    f"- **{habit_stat.get('name', '?')}**: "
                    f"{rate:.0f}% completion, "
                    f"{streak_info}"
                )
            if not summary.habit_stats:
                lines.append("No habits tracked yet. Define a habit to get started!")
            return "\n".join(lines)

        # Define / complete — call LLM
        prompt = self._prompts.habit_coaching(context={"message": message})
        llm_response = await self._call_llm_with_prompt(prompt, task="habit_coaching")
        if llm_response is not None:
            return llm_response
        return (
            f"[Habit management — LLM unavailable]\n"
            f"Prepared prompt:\n{prompt[:200]}..."
        )

    async def handle_summary_request(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Generate a daily summary aggregating calendar, health, and habit data.

        Args:
            message: The user's summary request.
            **kwargs: Additional context (e.g. ``date`` string, ``summary_type``).

        Returns:
            Aggregated daily summary string.
        """
        self._ensure_initialized()
        assert self._calendar is not None
        assert self._health_tracker is not None

        date_str: str = kwargs.get(
            "date", datetime.now(UTC).strftime("%A, %B %d %Y")
        )
        summary_type: str = kwargs.get("summary_type", "daily")

        self._logger.debug(
            "personal_agent.summary_request",
            date=date_str,
            summary_type=summary_type,
        )

        # Gather data from tools
        now = datetime.now(UTC)
        events = await self._calendar.list_events(start=now, end=now + timedelta(days=1))
        health_summary = self._health_tracker.generate_summary(days=1)

        calendar_section = f"Upcoming events: {len(events)}"
        if events:
            next_event = events[0]
            calendar_section += f"\nNext: {next_event.title} at {next_event.start.strftime('%H:%M')}"

        health_section = health_summary.to_markdown()

        # Build prompt for LLM
        if summary_type == "morning":
            prompt = self._prompts.morning_briefing(
                date=date_str,
                calendar_data=calendar_section,
                health_data=health_section[:500],
                habit_data="(habits loaded)",
            )
        elif summary_type == "evening":
            prompt = self._prompts.evening_review(
                date=date_str,
                calendar_data=calendar_section,
                health_data=health_section[:500],
                habit_data="(habits loaded)",
            )
        else:
            prompt = self._prompts.daily_summary(
                date=date_str,
                summary_data=f"{calendar_section}\n\n{health_section[:500]}",
            )

        llm_response = await self._call_llm_with_prompt(prompt, task="daily_summary")
        if llm_response is not None:
            return f"**Daily Summary — {date_str}**\n\n{llm_response}"

        return (
            f"**Daily Summary — {date_str}**\n\n"
            f"{calendar_section}\n\n"
            f"[Full LLM summary — LLM unavailable. Prompt prepared ({len(prompt)} chars)]"
        )

    async def handle_consultation(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Respond to a consultation request from the Master Agent.

        The Master Agent calls this when it needs personal life context
        to answer a cross-domain query.

        Args:
            message: The consultation query.
            **kwargs: Additional context (e.g. ``context_level``).

        Returns:
            Structured personal life context summary.
        """
        self._ensure_initialized()
        assert self._calendar is not None
        assert self._health_tracker is not None

        context_level: str = kwargs.get("context_level", "standard")

        self._logger.info(
            "personal_agent.consultation",
            agent_id=self.agent_id,
            context_level=context_level,
            query_preview=message[:80],
        )

        # Gather relevant context
        now = datetime.now(UTC)
        events = await self._calendar.list_events(start=now, end=now + timedelta(days=7))
        health_summary = self._health_tracker.generate_summary(days=7)

        calendar_info = (
            f"{len(events)} upcoming events"
            if events
            else "No upcoming events"
        )
        health_info = f"Health data available for last 7 days"

        prompt = self._prompts.consultation_response(
            query=message, context_level=context_level
        )
        llm_response = await self._call_llm_with_prompt(prompt, task="consultation")
        if llm_response is not None:
            return f"**Personal Agent Context**\n{llm_response}"

        return (
            f"**Personal Agent Context**\n"
            f"Calendar: {calendar_info}\n"
            f"Health: {health_info}\n"
            f"[Full context — LLM unavailable. Prompt ({len(prompt)} chars)]"
        )

    # ── Tool accessors ─────────────────────────────────────────────────────────

    @property
    def calendar(self) -> CalendarTool:
        """Return the CalendarTool instance.

        Raises:
            RuntimeError: If the agent has not been initialized.
        """
        self._ensure_initialized()
        assert self._calendar is not None
        return self._calendar

    @property
    def health_tracker(self) -> HealthTracker:
        """Return the HealthTracker instance.

        Raises:
            RuntimeError: If the agent has not been initialized.
        """
        self._ensure_initialized()
        assert self._health_tracker is not None
        return self._health_tracker

    @property
    def context_manager(self) -> ContextManager:
        """Return the ContextManager instance.

        Raises:
            RuntimeError: If the agent has not been initialized.
        """
        self._ensure_initialized()
        assert self._context_manager is not None
        return self._context_manager

    # ── Inter-agent interface ─────────────────────────────────────────────────

    async def receive_delegation(
        self, task: str, context: dict[str, Any], from_agent_id: str
    ) -> str:
        """
        Accept a delegated task from another agent (typically the Master Agent).

        Args:
            task: Task description string.
            context: Context dict with any relevant data.
            from_agent_id: ID of the delegating agent.

        Returns:
            Task result string.
        """
        self._logger.info(
            "personal_agent.delegation_received",
            from_agent=from_agent_id,
            task_preview=task[:80],
        )
        return await self.process(
            task,
            intent="consultation",
            from_agent=from_agent_id,
            **context,
        )

    async def notify_master(
        self,
        master_agent_id: str,
        event_type: str,
        data: dict[str, Any],
    ) -> AgentMessage:
        """
        Send a proactive notification to the Master Agent.

        Args:
            master_agent_id: The Master Agent's ID.
            event_type: Event type string (e.g. "calendar_conflict", "health_alert").
            data: Event payload.

        Returns:
            The sent AgentMessage.
        """
        return await self.send_message(
            to_agent_id=master_agent_id,
            message_type="broadcast",
            payload={"event_type": event_type, "data": data},
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    def _classify_intent(self, message: str) -> str:
        """
        Keyword-based intent classification.

        Phase 2 will replace this with a LiteLLM classifier.

        Args:
            message: Input message.

        Returns:
            Intent string: "calendar" | "health" | "habit" | "summary" | "consultation" | "unknown"
        """
        msg_lower = message.lower()

        calendar_keywords = {
            "calendar", "event", "meeting", "appointment", "schedule",
            "reschedule", "free", "busy", "available", "book", "remind",
        }
        health_keywords = {
            "health", "weight", "heart rate", "sleep", "steps", "calories",
            "blood pressure", "metric", "log", "track", "wellness", "fitness",
        }
        habit_keywords = {
            "habit", "streak", "routine", "practice", "daily", "weekly",
            "complete", "done", "check off",
        }
        summary_keywords = {
            "summary", "briefing", "review", "overview", "today", "morning",
            "evening", "digest", "how was", "what's next",
        }
        consultation_keywords = {
            "consult", "context", "report back", "personal data", "life data",
        }

        words = set(msg_lower.split())
        # Multi-word phrases
        if any(kw in msg_lower for kw in calendar_keywords):
            return "calendar"
        if any(kw in msg_lower for kw in health_keywords):
            return "health"
        if any(kw in msg_lower for kw in habit_keywords):
            return "habit"
        if any(kw in msg_lower for kw in summary_keywords):
            return "summary"
        if any(kw in msg_lower for kw in consultation_keywords):
            return "consultation"
        return "unknown"

    async def _fallback_response(self, message: str) -> str:
        """
        Return a helpful fallback response when intent is unknown.

        Args:
            message: The unrecognised message.

        Returns:
            Fallback response string.
        """
        return (
            "I'm your Personal Life Agent. I can help you with:\n"
            "- **Calendar**: scheduling, events, free/busy\n"
            "- **Health**: logging metrics, generating summaries\n"
            "- **Habits**: tracking routines and streaks\n"
            "- **Summaries**: daily briefings and reviews\n\n"
            f"I wasn't sure how to handle: \"{message[:100]}\"\n"
            "Could you rephrase or be more specific?"
        )

    async def _call_llm_with_prompt(
        self, prompt: str, *, task: str = "general"
    ) -> str | None:
        """Call the LLM with a prepared prompt string.

        Wraps the prompt as a user message under the agent's system prompt.
        Returns ``None`` when no LLM client is available so callers can fall
        back to stub responses.

        Args:
            prompt: The rendered prompt text (user message).
            task: Short label for logging (e.g. ``"calendar_management"``).

        Returns:
            The LLM response text, or ``None`` if LLM is unavailable.
        """
        llm = self._get_or_create_llm()
        if llm is None:
            return None

        messages: list[dict[str, str]] = [
            {"role": "system", "content": self._prompts.system_prompt()},
            {"role": "user", "content": prompt},
        ]

        try:
            response = await llm.generate(messages)
            self._total_llm_tokens += response.tokens_used
            self._total_llm_cost += response.cost
            self._logger.debug(
                "personal_agent.llm_call task=%s tokens=%s cost=%.6f",
                task,
                response.tokens_used,
                response.cost,
            )
            return response.content
        except LLMError as exc:
            self._logger.warning(
                "personal_agent.llm_error task=%s error=%s",
                task,
                exc,
            )
            return None

    def _get_or_create_llm(self) -> LLMClient | None:
        """Return the LLM client, lazily creating one from settings if needed.

        Returns ``None`` when no API key is configured so tests do not make
        real network calls.

        Returns:
            An :class:`~mindyarn.agents.llm_client.LLMClient` or ``None``.
        """
        if self._llm is not None:
            return self._llm

        try:
            from mindyarn.config import get_settings
            from mindyarn.agents.llm_client import create_llm_client

            settings = get_settings()
            if not settings.llm.api_key:
                return None
            self._llm = create_llm_client()
            return self._llm
        except Exception:  # noqa: BLE001
            return None

    def _ensure_initialized(self) -> None:
        """
        Assert that the agent has been initialized.

        Raises:
            RuntimeError: If :meth:`initialize` has not been called.
        """
        if self._calendar is None or self._health_tracker is None:
            raise RuntimeError(
                f"PersonalAgent {self.agent_id} has not been initialized. "
                "Call await agent.initialize() first."
            )
