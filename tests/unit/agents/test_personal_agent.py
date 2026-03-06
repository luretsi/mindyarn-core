"""
Unit tests for agents.personal.personal_agent
==============================================

Tests cover:
    - PersonalAgent construction and default attributes
    - Lifecycle: initialize, hibernate, terminate
    - Intent classification (_classify_intent)
    - Calendar request handler (list, free_busy, create/update/delete stubs)
    - Health request handler (summary, log stub)
    - Habit request handler (status, management stub)
    - Summary request handler (daily, morning, evening)
    - Consultation handler
    - receive_delegation and notify_master inter-agent interface
    - Property accessors (calendar, health_tracker, context_manager)
    - _ensure_initialized RuntimeError before initialize()
    - Error handling in process() wraps exceptions gracefully
    - Tool tests: CalendarTool, HealthTracker
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from agents.base.agent import AgentMessage, AgentStatus, AgentType
from mindyarn.agents.personal_agent import PERSONAL_NAMESPACE, PersonalAgent
from mindyarn.agents.tools.calendar import CalendarEvent, CalendarTool
from mindyarn.agents.tools.health_tracker import (
    HabitFrequency,
    HealthSummary,
    HealthTracker,
    MetricUnit,
)

UTC = timezone.utc


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def agent(sample_customer_id: str) -> PersonalAgent:
    return PersonalAgent(customer_id=sample_customer_id)


@pytest.fixture()
async def initialized_agent(sample_customer_id: str) -> PersonalAgent:
    agent = PersonalAgent(customer_id=sample_customer_id)
    await agent.initialize()
    return agent


@pytest.fixture()
def calendar_tool() -> CalendarTool:
    return CalendarTool()


@pytest.fixture()
def health_tracker() -> HealthTracker:
    return HealthTracker(namespace=PERSONAL_NAMESPACE)


# ---------------------------------------------------------------------------
# PersonalAgent construction
# ---------------------------------------------------------------------------


class TestPersonalAgentConstruction:
    def test_agent_type_is_personal(self, agent: PersonalAgent) -> None:
        assert agent.agent_type == AgentType.PERSONAL

    def test_agent_id_contains_type(self, agent: PersonalAgent) -> None:
        assert "personal" in agent.agent_id

    def test_customer_id_stored(self, agent: PersonalAgent, sample_customer_id: str) -> None:
        assert agent.customer_id == sample_customer_id

    def test_initial_status_is_spawned(self, agent: PersonalAgent) -> None:
        assert agent.status == AgentStatus.SPAWNED

    def test_tools_not_yet_initialized(self, agent: PersonalAgent) -> None:
        assert agent._calendar is None
        assert agent._health_tracker is None

    def test_context_manager_not_yet_initialized(self, agent: PersonalAgent) -> None:
        assert agent._context_manager is None

    def test_explicit_agent_id(self, sample_customer_id: str) -> None:
        a = PersonalAgent(agent_id="pa-001", customer_id=sample_customer_id)
        assert a.agent_id == "pa-001"

    def test_autonomy_level_default(self, agent: PersonalAgent) -> None:
        assert agent._autonomy_level == 0.5

    def test_autonomy_level_from_config(self, sample_customer_id: str) -> None:
        a = PersonalAgent(customer_id=sample_customer_id, config={"autonomy_level": 0.8})
        assert a._autonomy_level == pytest.approx(0.8)

    def test_prompts_initialized(self, agent: PersonalAgent) -> None:
        from mindyarn.agents.prompts.personal_prompts import PersonalPrompts
        assert isinstance(agent._prompts, PersonalPrompts)


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


class TestPersonalAgentLifecycle:
    async def test_initialize_sets_active_status(self, agent: PersonalAgent) -> None:
        await agent.initialize()
        assert agent.status == AgentStatus.ACTIVE

    async def test_initialize_creates_calendar_tool(self, agent: PersonalAgent) -> None:
        await agent.initialize()
        assert isinstance(agent._calendar, CalendarTool)

    async def test_initialize_creates_health_tracker(self, agent: PersonalAgent) -> None:
        await agent.initialize()
        assert isinstance(agent._health_tracker, HealthTracker)

    async def test_initialize_creates_context_manager(self, agent: PersonalAgent) -> None:
        from mindyarn.memory.context_manager import ContextManager
        await agent.initialize()
        assert isinstance(agent._context_manager, ContextManager)

    async def test_hibernate_sets_hibernating_status(
        self, initialized_agent: PersonalAgent
    ) -> None:
        await initialized_agent.hibernate()
        assert initialized_agent.status == AgentStatus.HIBERNATING

    async def test_terminate_sets_terminated_status(
        self, initialized_agent: PersonalAgent
    ) -> None:
        await initialized_agent.terminate()
        assert initialized_agent.status == AgentStatus.TERMINATED

    async def test_terminate_clears_tools(self, initialized_agent: PersonalAgent) -> None:
        await initialized_agent.terminate()
        assert initialized_agent._calendar is None
        assert initialized_agent._health_tracker is None

    async def test_double_initialize_does_not_raise(self, agent: PersonalAgent) -> None:
        await agent.initialize()
        await agent.initialize()
        assert agent.status == AgentStatus.ACTIVE


# ---------------------------------------------------------------------------
# Property accessors
# ---------------------------------------------------------------------------


class TestPersonalAgentProperties:
    async def test_calendar_property_returns_tool(
        self, initialized_agent: PersonalAgent
    ) -> None:
        assert isinstance(initialized_agent.calendar, CalendarTool)

    async def test_health_tracker_property_returns_tool(
        self, initialized_agent: PersonalAgent
    ) -> None:
        assert isinstance(initialized_agent.health_tracker, HealthTracker)

    async def test_context_manager_property_returns_cm(
        self, initialized_agent: PersonalAgent
    ) -> None:
        from mindyarn.memory.context_manager import ContextManager
        assert isinstance(initialized_agent.context_manager, ContextManager)

    def test_calendar_raises_if_not_initialized(self, agent: PersonalAgent) -> None:
        with pytest.raises(RuntimeError, match="not been initialized"):
            _ = agent.calendar

    def test_health_tracker_raises_if_not_initialized(self, agent: PersonalAgent) -> None:
        with pytest.raises(RuntimeError, match="not been initialized"):
            _ = agent.health_tracker


# ---------------------------------------------------------------------------
# _ensure_initialized
# ---------------------------------------------------------------------------


class TestEnsureInitialized:
    def test_raises_before_initialize(self, agent: PersonalAgent) -> None:
        with pytest.raises(RuntimeError, match="not been initialized"):
            agent._ensure_initialized()

    async def test_does_not_raise_after_initialize(
        self, initialized_agent: PersonalAgent
    ) -> None:
        initialized_agent._ensure_initialized()  # should not raise


# ---------------------------------------------------------------------------
# Intent classification
# ---------------------------------------------------------------------------


class TestClassifyIntent:
    def setup_method(self) -> None:
        self.agent = PersonalAgent()

    def test_calendar_keywords(self) -> None:
        for msg in ["check my calendar", "schedule a meeting", "what events do I have?"]:
            assert self.agent._classify_intent(msg) == "calendar", msg

    def test_health_keywords(self) -> None:
        for msg in ["log my weight", "show health summary", "track steps"]:
            assert self.agent._classify_intent(msg) == "health", msg

    def test_habit_keywords(self) -> None:
        for msg in ["check my habit streak", "complete daily routine", "habit status"]:
            assert self.agent._classify_intent(msg) == "habit", msg

    def test_summary_keywords(self) -> None:
        for msg in ["morning briefing", "evening review", "give me a digest"]:
            assert self.agent._classify_intent(msg) == "summary", msg

    def test_consultation_keywords(self) -> None:
        for msg in ["consult my personal data", "report back context"]:
            assert self.agent._classify_intent(msg) == "consultation", msg

    def test_unknown_returns_unknown(self) -> None:
        assert self.agent._classify_intent("hello there just chatting") == "unknown"


# ---------------------------------------------------------------------------
# process() routing
# ---------------------------------------------------------------------------


class TestPersonalAgentProcess:
    async def test_process_routes_calendar_intent(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.process("What events are on my calendar?")
        assert isinstance(result, str)
        assert len(result) > 0

    async def test_process_routes_health_intent(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.process("Show me my health summary")
        assert isinstance(result, str)

    async def test_process_routes_habit_intent(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.process("Show habit status")
        assert isinstance(result, str)

    async def test_process_routes_summary_intent(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.process("Give me my daily summary")
        assert isinstance(result, str)

    async def test_process_routes_unknown_to_fallback(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.process("xyzzy not a real command")
        assert "Personal Life Agent" in result

    async def test_process_with_explicit_intent(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.process("any text", intent="summary")
        assert isinstance(result, str)

    async def test_process_wraps_exceptions(
        self, initialized_agent: PersonalAgent
    ) -> None:
        """If a handler raises, process() should return an error string rather than re-raise."""
        initialized_agent._calendar = MagicMock()
        initialized_agent._calendar.list_events = AsyncMock(side_effect=RuntimeError("boom"))
        result = await initialized_agent.process("check my calendar")
        assert "error" in result.lower() or "Error" in result

    async def test_process_records_context_turns(
        self, initialized_agent: PersonalAgent
    ) -> None:
        """process() should add user and assistant turns to the context manager."""
        await initialized_agent.process("daily summary")
        cm = initialized_agent._context_manager
        assert cm is not None
        # At minimum: system turn (from initialize) + user + assistant
        session = cm.get_session(f"{initialized_agent.agent_id}-session")
        assert session is not None
        assert len(session.entries) >= 3

    async def test_process_marks_agent_active(
        self, initialized_agent: PersonalAgent
    ) -> None:
        await initialized_agent.process("check my calendar")
        assert initialized_agent.status == AgentStatus.ACTIVE
        assert initialized_agent.last_active_at is not None


# ---------------------------------------------------------------------------
# handle_calendar_request
# ---------------------------------------------------------------------------


class TestHandleCalendarRequest:
    async def test_list_events_empty_calendar(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_calendar_request("list my events")
        assert "No events" in result or "Found" in result

    async def test_list_events_with_events(
        self, initialized_agent: PersonalAgent
    ) -> None:
        now = datetime.now(UTC)
        event = CalendarEvent(
            title="Stand-up",
            start=now + timedelta(hours=1),
            end=now + timedelta(hours=1, minutes=30),
        )
        await initialized_agent._calendar.create_event(event)  # type: ignore[union-attr]
        result = await initialized_agent.handle_calendar_request("list my events")
        assert "Stand-up" in result

    async def test_free_busy_no_events(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_calendar_request(
            "am I available tomorrow?",
            start=datetime.now(UTC),
            end=datetime.now(UTC) + timedelta(days=1),
        )
        assert "free" in result.lower() or "Busy" in result

    async def test_create_returns_stub(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_calendar_request(
            "add a meeting tomorrow"
        )
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()

    async def test_delete_returns_stub(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_calendar_request(
            "remove the stand-up meeting"
        )
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()

    async def test_update_returns_stub(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_calendar_request(
            "reschedule my dentist appointment"
        )
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()


# ---------------------------------------------------------------------------
# handle_health_request
# ---------------------------------------------------------------------------


class TestHandleHealthRequest:
    async def test_summary_returns_markdown(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_health_request("give me a health summary")
        assert isinstance(result, str)
        assert len(result) > 0

    async def test_log_returns_stub(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_health_request("log my weight as 75 kg")
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()

    async def test_with_days_kwarg(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_health_request(
            "health overview", days=14
        )
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# handle_habit_request
# ---------------------------------------------------------------------------


class TestHandleHabitRequest:
    async def test_status_with_no_habits(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_habit_request(
            "what is my habit status?"
        )
        assert "Habit Status" in result or "No habits" in result

    async def test_status_with_habits(self, initialized_agent: PersonalAgent) -> None:
        ht = initialized_agent._health_tracker
        assert ht is not None
        ht.define_habit("Morning Run")
        ht.complete_habit("Morning Run")
        result = await initialized_agent.handle_habit_request("show habit progress")
        assert isinstance(result, str)
        assert "Morning Run" in result

    async def test_management_returns_stub(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_habit_request("add a new daily habit")
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()


# ---------------------------------------------------------------------------
# handle_summary_request
# ---------------------------------------------------------------------------


class TestHandleSummaryRequest:
    async def test_daily_summary(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_summary_request("daily summary")
        assert "Daily Summary" in result

    async def test_morning_briefing(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_summary_request(
            "morning briefing", summary_type="morning"
        )
        assert "Daily Summary" in result

    async def test_evening_review(self, initialized_agent: PersonalAgent) -> None:
        result = await initialized_agent.handle_summary_request(
            "evening review", summary_type="evening"
        )
        assert "Daily Summary" in result

    async def test_summary_includes_event_count(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_summary_request("summary for today")
        assert "Upcoming events" in result


# ---------------------------------------------------------------------------
# handle_consultation
# ---------------------------------------------------------------------------


class TestHandleConsultation:
    async def test_returns_context_string(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_consultation(
            "Give me personal context for scheduling"
        )
        assert "Personal Agent Context" in result

    async def test_includes_calendar_info(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_consultation("context please")
        assert "Calendar" in result

    async def test_includes_health_info(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_consultation("context please")
        assert "Health" in result

    async def test_standard_context_level(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.handle_consultation(
            "context", context_level="standard"
        )
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# Inter-agent interface
# ---------------------------------------------------------------------------


class TestInterAgentInterface:
    async def test_receive_delegation_calls_process(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.receive_delegation(
            task="What events do I have today?",
            context={},
            from_agent_id="master-001",
        )
        assert isinstance(result, str)

    async def test_receive_delegation_passes_context(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent.receive_delegation(
            task="Give me a health summary",
            context={"days": 7},
            from_agent_id="master-001",
        )
        assert isinstance(result, str)

    async def test_notify_master_returns_agent_message(
        self, initialized_agent: PersonalAgent
    ) -> None:
        msg = await initialized_agent.notify_master(
            master_agent_id="master-001",
            event_type="calendar_conflict",
            data={"event_id": "ev-123"},
        )
        assert isinstance(msg, AgentMessage)
        assert msg.to_agent == "master-001"
        assert msg.message_type == "broadcast"

    async def test_notify_master_payload_structure(
        self, initialized_agent: PersonalAgent
    ) -> None:
        msg = await initialized_agent.notify_master(
            master_agent_id="master-001",
            event_type="health_alert",
            data={"metric": "heart_rate", "value": 120},
        )
        assert msg.payload["event_type"] == "health_alert"
        assert msg.payload["data"]["metric"] == "heart_rate"


# ---------------------------------------------------------------------------
# Fallback response
# ---------------------------------------------------------------------------


class TestFallbackResponse:
    async def test_fallback_mentions_capabilities(
        self, initialized_agent: PersonalAgent
    ) -> None:
        result = await initialized_agent._fallback_response("tell me a joke")
        assert "Personal Life Agent" in result
        assert "Calendar" in result
        assert "Health" in result

    async def test_fallback_includes_original_message(
        self, initialized_agent: PersonalAgent
    ) -> None:
        msg = "some_unrecognised_keyword_xyz"
        result = await initialized_agent._fallback_response(msg)
        assert msg[:100] in result


# ---------------------------------------------------------------------------
# CalendarTool unit tests
# ---------------------------------------------------------------------------


class TestCalendarTool:
    def test_default_construction(self) -> None:
        ct = CalendarTool()
        assert ct is not None

    async def test_list_events_empty(self, calendar_tool: CalendarTool) -> None:
        now = datetime.now(UTC)
        events = await calendar_tool.list_events(start=now, end=now + timedelta(days=7))
        assert isinstance(events, list)

    async def test_create_event(self, calendar_tool: CalendarTool) -> None:
        now = datetime.now(UTC)
        event = CalendarEvent(
            title="Test Event",
            start=now + timedelta(hours=2),
            end=now + timedelta(hours=3),
        )
        event_id = await calendar_tool.create_event(event)
        assert isinstance(event_id, str)
        assert len(event_id) > 0

    async def test_created_event_appears_in_list(
        self, calendar_tool: CalendarTool
    ) -> None:
        now = datetime.now(UTC)
        event = CalendarEvent(
            title="Dentist",
            start=now + timedelta(hours=1),
            end=now + timedelta(hours=2),
        )
        await calendar_tool.create_event(event)
        events = await calendar_tool.list_events(start=now, end=now + timedelta(days=1))
        titles = [e.title for e in events]
        assert "Dentist" in titles

    async def test_free_busy_returns_list(self, calendar_tool: CalendarTool) -> None:
        now = datetime.now(UTC)
        result = await calendar_tool.free_busy(start=now, end=now + timedelta(days=1))
        assert isinstance(result, list)

    async def test_delete_event(self, calendar_tool: CalendarTool) -> None:
        now = datetime.now(UTC)
        event = CalendarEvent(
            title="To Delete",
            start=now + timedelta(hours=5),
            end=now + timedelta(hours=6),
        )
        event_id = await calendar_tool.create_event(event)
        deleted = await calendar_tool.delete_event(event_id)
        assert deleted is True
        events = await calendar_tool.list_events(start=now, end=now + timedelta(days=1))
        assert not any(e.title == "To Delete" for e in events)

    async def test_delete_nonexistent_event(
        self, calendar_tool: CalendarTool
    ) -> None:
        result = await calendar_tool.delete_event("nonexistent-id")
        assert result is False


# ---------------------------------------------------------------------------
# HealthTracker unit tests
# ---------------------------------------------------------------------------


class TestHealthTracker:
    def test_default_construction(self, health_tracker: HealthTracker) -> None:
        assert health_tracker.namespace == PERSONAL_NAMESPACE

    def test_log_metric(self, health_tracker: HealthTracker) -> None:
        metric = health_tracker.log_metric("weight", 72.5, unit=MetricUnit.KG)
        assert metric is not None
        assert metric.value == 72.5

    def test_get_metrics_returns_logged_data(
        self, health_tracker: HealthTracker
    ) -> None:
        health_tracker.log_metric("steps", 8000, unit=MetricUnit.STEPS)
        metrics = health_tracker.get_metrics("steps")
        assert len(metrics) >= 1
        assert metrics[-1].value == 8000

    def test_generate_summary_empty(self, health_tracker: HealthTracker) -> None:
        summary = health_tracker.generate_summary(days=7)
        assert isinstance(summary, HealthSummary)

    def test_generate_summary_with_data(self, health_tracker: HealthTracker) -> None:
        for value in [70.0, 71.0, 72.0]:
            health_tracker.log_metric("weight", value, unit=MetricUnit.KG)
        summary = health_tracker.generate_summary(days=7)
        assert "weight" in summary.metric_stats

    def test_summary_to_markdown(self, health_tracker: HealthTracker) -> None:
        summary = health_tracker.generate_summary(days=7)
        md = summary.to_markdown()
        assert isinstance(md, str)
        assert len(md) > 0

    def test_define_and_complete_habit(self, health_tracker: HealthTracker) -> None:
        health_tracker.define_habit("Evening Walk")
        entry = health_tracker.complete_habit("Evening Walk")
        assert entry is not None

    def test_complete_unknown_habit_raises(
        self, health_tracker: HealthTracker
    ) -> None:
        """Completing an undefined habit should raise an error."""
        with pytest.raises((KeyError, ValueError)):
            health_tracker.complete_habit("NonExistentHabit")

    def test_habit_stats_in_summary(self, health_tracker: HealthTracker) -> None:
        health_tracker.define_habit("Meditation")
        health_tracker.complete_habit("Meditation")
        summary = health_tracker.generate_summary(days=7)
        assert isinstance(summary.habit_stats, list)
        names = [h.get("name") for h in summary.habit_stats]
        assert "Meditation" in names

    def test_habit_stats_streak_is_int(self, health_tracker: HealthTracker) -> None:
        health_tracker.define_habit("Reading")
        health_tracker.complete_habit("Reading")
        summary = health_tracker.generate_summary(days=7)
        for h in summary.habit_stats:
            assert isinstance(h.get("current_streak"), int)
