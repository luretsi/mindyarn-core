"""
Unit tests for agents.business.business_agent
==============================================

Tests cover:
    - BusinessAgent construction and default attributes
    - Lifecycle: initialize, hibernate, terminate
    - Intent classification (_classify_intent)
    - Financial request handler (cash flow, income, expense, default report)
    - Project request handler (status, create stub, milestone stub)
    - Insights request handler (trend analysis)
    - Report request handler (markdown, json, csv formats, project reports)
    - Consultation handler
    - receive_delegation and notify_master inter-agent interface
    - Property accessors (financial_tracker, context_manager)
    - _ensure_initialized RuntimeError before initialize()
    - Error handling in process() wraps exceptions gracefully
    - Tool tests: FinancialTracker (transactions, projects, reports)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from agents.base.agent import AgentMessage, AgentStatus, AgentType
from mindyarn.agents.business_agent import BUSINESS_NAMESPACE, BusinessAgent
from mindyarn.agents.tools.financial_tracker import (
    FinancialReport,
    FinancialTracker,
    Milestone,
    ProjectRecord,
    ProjectStatus,
    ReportFormat,
    Transaction,
    TransactionType,
)

UTC = timezone.utc


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def agent(sample_customer_id: str) -> BusinessAgent:
    return BusinessAgent(customer_id=sample_customer_id)


@pytest.fixture()
async def initialized_agent(sample_customer_id: str) -> BusinessAgent:
    agent = BusinessAgent(customer_id=sample_customer_id)
    await agent.initialize()
    return agent


@pytest.fixture()
def tracker() -> FinancialTracker:
    return FinancialTracker(namespace=BUSINESS_NAMESPACE)


@pytest.fixture()
def tracker_with_data() -> FinancialTracker:
    ft = FinancialTracker(namespace=BUSINESS_NAMESPACE)
    ft.record_transaction(
        Transaction(type=TransactionType.INCOME, amount=5000.0, category="consulting")
    )
    ft.record_transaction(
        Transaction(type=TransactionType.INCOME, amount=2000.0, category="saas")
    )
    ft.record_transaction(
        Transaction(type=TransactionType.EXPENSE, amount=800.0, category="marketing")
    )
    ft.record_transaction(
        Transaction(type=TransactionType.EXPENSE, amount=300.0, category="subscriptions")
    )
    return ft


# ---------------------------------------------------------------------------
# BusinessAgent construction
# ---------------------------------------------------------------------------


class TestBusinessAgentConstruction:
    def test_agent_type_is_business(self, agent: BusinessAgent) -> None:
        assert agent.agent_type == AgentType.BUSINESS

    def test_agent_id_contains_type(self, agent: BusinessAgent) -> None:
        assert "business" in agent.agent_id

    def test_customer_id_stored(self, agent: BusinessAgent, sample_customer_id: str) -> None:
        assert agent.customer_id == sample_customer_id

    def test_initial_status_is_spawned(self, agent: BusinessAgent) -> None:
        assert agent.status == AgentStatus.SPAWNED

    def test_financial_tracker_not_yet_initialized(self, agent: BusinessAgent) -> None:
        assert agent._financial_tracker is None

    def test_context_manager_not_yet_initialized(self, agent: BusinessAgent) -> None:
        assert agent._context_manager is None

    def test_explicit_agent_id(self, sample_customer_id: str) -> None:
        a = BusinessAgent(agent_id="ba-001", customer_id=sample_customer_id)
        assert a.agent_id == "ba-001"

    def test_autonomy_level_default(self, agent: BusinessAgent) -> None:
        assert agent._autonomy_level == 0.5

    def test_autonomy_level_from_config(self, sample_customer_id: str) -> None:
        a = BusinessAgent(customer_id=sample_customer_id, config={"autonomy_level": 0.9})
        assert a._autonomy_level == pytest.approx(0.9)

    def test_prompts_initialized(self, agent: BusinessAgent) -> None:
        from mindyarn.agents.prompts.business_prompts import BusinessPrompts
        assert isinstance(agent._prompts, BusinessPrompts)


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


class TestBusinessAgentLifecycle:
    async def test_initialize_sets_active_status(self, agent: BusinessAgent) -> None:
        await agent.initialize()
        assert agent.status == AgentStatus.ACTIVE

    async def test_initialize_creates_financial_tracker(self, agent: BusinessAgent) -> None:
        await agent.initialize()
        assert isinstance(agent._financial_tracker, FinancialTracker)

    async def test_initialize_creates_context_manager(self, agent: BusinessAgent) -> None:
        from mindyarn.memory.context_manager import ContextManager
        await agent.initialize()
        assert isinstance(agent._context_manager, ContextManager)

    async def test_financial_tracker_uses_business_namespace(
        self, initialized_agent: BusinessAgent
    ) -> None:
        assert initialized_agent._financial_tracker is not None
        assert initialized_agent._financial_tracker.namespace == BUSINESS_NAMESPACE

    async def test_hibernate_sets_hibernating_status(
        self, initialized_agent: BusinessAgent
    ) -> None:
        await initialized_agent.hibernate()
        assert initialized_agent.status == AgentStatus.HIBERNATING

    async def test_terminate_sets_terminated_status(
        self, initialized_agent: BusinessAgent
    ) -> None:
        await initialized_agent.terminate()
        assert initialized_agent.status == AgentStatus.TERMINATED

    async def test_terminate_clears_financial_tracker(
        self, initialized_agent: BusinessAgent
    ) -> None:
        await initialized_agent.terminate()
        assert initialized_agent._financial_tracker is None

    async def test_double_initialize_does_not_raise(self, agent: BusinessAgent) -> None:
        await agent.initialize()
        await agent.initialize()
        assert agent.status == AgentStatus.ACTIVE


# ---------------------------------------------------------------------------
# Property accessors
# ---------------------------------------------------------------------------


class TestBusinessAgentProperties:
    async def test_financial_tracker_property(
        self, initialized_agent: BusinessAgent
    ) -> None:
        assert isinstance(initialized_agent.financial_tracker, FinancialTracker)

    async def test_context_manager_property(
        self, initialized_agent: BusinessAgent
    ) -> None:
        from mindyarn.memory.context_manager import ContextManager
        assert isinstance(initialized_agent.context_manager, ContextManager)

    def test_financial_tracker_raises_if_not_initialized(
        self, agent: BusinessAgent
    ) -> None:
        with pytest.raises(RuntimeError, match="not been initialized"):
            _ = agent.financial_tracker

    def test_context_manager_raises_if_not_initialized(
        self, agent: BusinessAgent
    ) -> None:
        with pytest.raises(RuntimeError, match="not been initialized"):
            _ = agent.context_manager


# ---------------------------------------------------------------------------
# _ensure_initialized
# ---------------------------------------------------------------------------


class TestEnsureInitialized:
    def test_raises_before_initialize(self, agent: BusinessAgent) -> None:
        with pytest.raises(RuntimeError, match="not been initialized"):
            agent._ensure_initialized()

    async def test_does_not_raise_after_initialize(
        self, initialized_agent: BusinessAgent
    ) -> None:
        initialized_agent._ensure_initialized()  # should not raise


# ---------------------------------------------------------------------------
# Intent classification
# ---------------------------------------------------------------------------


class TestClassifyIntent:
    def setup_method(self) -> None:
        self.agent = BusinessAgent()

    def test_financial_keywords(self) -> None:
        for msg in ["show my revenue", "record an expense", "what's the cash flow"]:
            assert self.agent._classify_intent(msg) == "financial", msg

    def test_project_keywords(self) -> None:
        for msg in ["check project status", "update milestone", "timeline for the sprint"]:
            assert self.agent._classify_intent(msg) == "project", msg

    def test_insights_keywords(self) -> None:
        for msg in ["show business trends", "growth analysis", "show business growth forecast"]:
            assert self.agent._classify_intent(msg) == "insights", msg

    def test_report_keywords(self) -> None:
        for msg in ["generate a report", "export to csv", "financial report"]:
            assert self.agent._classify_intent(msg) == "report", msg

    def test_consultation_keywords(self) -> None:
        for msg in ["consult my business data", "give me business context"]:
            assert self.agent._classify_intent(msg) == "consultation", msg

    def test_unknown_returns_unknown(self) -> None:
        assert self.agent._classify_intent("hello there just chatting") == "unknown"


# ---------------------------------------------------------------------------
# process() routing
# ---------------------------------------------------------------------------


class TestBusinessAgentProcess:
    async def test_process_routes_financial_intent(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.process("show my revenue")
        assert isinstance(result, str)
        assert len(result) > 0

    async def test_process_routes_project_intent(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.process("show all project status")
        assert isinstance(result, str)

    async def test_process_routes_insights_intent(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.process("show business trends")
        assert isinstance(result, str)

    async def test_process_routes_report_intent(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.process("generate a financial report")
        assert isinstance(result, str)

    async def test_process_routes_unknown_to_fallback(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.process("xyzzy not a real command")
        assert "Business Partner Agent" in result

    async def test_process_with_explicit_intent(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.process("any text", intent="financial")
        assert isinstance(result, str)

    async def test_process_wraps_exceptions(
        self, initialized_agent: BusinessAgent
    ) -> None:
        """If a handler raises, process() should return an error string."""
        initialized_agent._financial_tracker = MagicMock()
        initialized_agent._financial_tracker.generate_financial_report = MagicMock(
            side_effect=RuntimeError("boom")
        )
        result = await initialized_agent.process("show my budget")
        assert "error" in result.lower() or "Error" in result

    async def test_process_records_context_turns(
        self, initialized_agent: BusinessAgent
    ) -> None:
        await initialized_agent.process("generate a report")
        cm = initialized_agent._context_manager
        assert cm is not None
        session = cm.get_session(f"{initialized_agent.agent_id}-session")
        assert session is not None
        assert len(session.entries) >= 3  # system + user + assistant

    async def test_process_marks_agent_active(
        self, initialized_agent: BusinessAgent
    ) -> None:
        await initialized_agent.process("show revenue")
        assert initialized_agent.status == AgentStatus.ACTIVE
        assert initialized_agent.last_active_at is not None


# ---------------------------------------------------------------------------
# handle_financial_request
# ---------------------------------------------------------------------------


class TestHandleFinancialRequest:
    async def test_cash_flow_query_empty_data(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.handle_financial_request("show cash flow")
        assert "Cash Flow" in result
        assert "Revenue" in result
        assert "Expenses" in result

    async def test_cash_flow_negative_alert(
        self, initialized_agent: BusinessAgent
    ) -> None:
        ft = initialized_agent._financial_tracker
        assert ft is not None
        # More expenses than income
        ft.record_transaction(Transaction(TransactionType.EXPENSE, 2000.0, "payroll"))
        ft.record_transaction(Transaction(TransactionType.INCOME, 500.0, "consulting"))
        result = await initialized_agent.handle_financial_request("show net balance")
        assert "Alert" in result or "negative" in result.lower()

    async def test_income_recording_stub(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.handle_financial_request(
            "I earned $5000 from consulting"
        )
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()

    async def test_expense_recording_stub(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.handle_financial_request(
            "I spent $300 on marketing"
        )
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()

    async def test_default_shows_financial_report(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.handle_financial_request("show finances")
        assert isinstance(result, str)
        assert len(result) > 0

    async def test_with_months_kwarg(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_financial_request(
            "show cash flow", months=3
        )
        assert "Cash Flow" in result


# ---------------------------------------------------------------------------
# handle_project_request
# ---------------------------------------------------------------------------


class TestHandleProjectRequest:
    async def test_status_no_projects(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_project_request("show project status")
        assert isinstance(result, str)
        assert len(result) > 0

    async def test_status_with_projects(self, initialized_agent: BusinessAgent) -> None:
        ft = initialized_agent._financial_tracker
        assert ft is not None
        project = ProjectRecord(name="Alpha Project", status=ProjectStatus.ACTIVE)
        ft.add_project(project)
        result = await initialized_agent.handle_project_request("overview of all projects")
        assert "Alpha Project" in result

    async def test_create_project_stub(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_project_request(
            "create a new project for client X"
        )
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()

    async def test_milestone_stub(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_project_request(
            "complete the milestone for Beta"
        )
        assert "stub" in result.lower() or "Phase 1" in result or "llm unavailable" in result.lower()

    async def test_default_returns_project_status(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.handle_project_request("where are we with things?")
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# handle_insights_request
# ---------------------------------------------------------------------------


class TestHandleInsightsRequest:
    async def test_returns_string(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_insights_request("show trends")
        assert isinstance(result, str)

    async def test_contains_trends_header(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_insights_request("analyze my business")
        assert "Business Trends" in result

    async def test_with_months_kwarg(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_insights_request("trends", months=6)
        assert "6 months" in result

    async def test_with_transaction_data(self, initialized_agent: BusinessAgent) -> None:
        ft = initialized_agent._financial_tracker
        assert ft is not None
        for i in range(3):
            ft.record_transaction(
                Transaction(TransactionType.INCOME, 1000.0 * (i + 1), "consulting")
            )
        result = await initialized_agent.handle_insights_request("show trends", months=3)
        assert isinstance(result, str)
        assert len(result) > 0

    async def test_insufficient_data_message(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.handle_insights_request("show growth trends")
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# handle_report_request
# ---------------------------------------------------------------------------


class TestHandleReportRequest:
    async def test_markdown_report_default(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_report_request("generate a report")
        assert isinstance(result, str)
        assert len(result) > 0

    async def test_json_format(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_report_request(
            "export report", format="json"
        )
        assert "JSON" in result or "{" in result

    async def test_csv_format(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_report_request(
            "export report", format="csv"
        )
        assert isinstance(result, str)

    async def test_project_report(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_report_request("project status report")
        assert "Project" in result

    async def test_with_months_kwarg(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_report_request(
            "generate financial report", months=3
        )
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# handle_consultation
# ---------------------------------------------------------------------------


class TestHandleConsultation:
    async def test_returns_context_string(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_consultation(
            "Give me business context for planning"
        )
        assert "Business Agent Context" in result

    async def test_includes_revenue(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_consultation("context please")
        assert "Revenue" in result

    async def test_includes_expenses(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_consultation("context please")
        assert "Expenses" in result

    async def test_includes_project_counts(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.handle_consultation("context please")
        assert "Projects" in result

    async def test_with_months_kwarg(self, initialized_agent: BusinessAgent) -> None:
        result = await initialized_agent.handle_consultation("context", months=3)
        assert "3mo" in result

    async def test_with_real_data(self, initialized_agent: BusinessAgent) -> None:
        ft = initialized_agent._financial_tracker
        assert ft is not None
        ft.record_transaction(Transaction(TransactionType.INCOME, 10000.0, "consulting"))
        result = await initialized_agent.handle_consultation("context")
        assert "$10,000.00" in result


# ---------------------------------------------------------------------------
# Inter-agent interface
# ---------------------------------------------------------------------------


class TestInterAgentInterface:
    async def test_receive_delegation_calls_process(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.receive_delegation(
            task="Show last month's revenue",
            context={},
            from_agent_id="master-001",
        )
        assert isinstance(result, str)

    async def test_receive_delegation_passes_context(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent.receive_delegation(
            task="Show cash flow",
            context={"months": 2},
            from_agent_id="master-001",
        )
        assert isinstance(result, str)

    async def test_notify_master_returns_agent_message(
        self, initialized_agent: BusinessAgent
    ) -> None:
        msg = await initialized_agent.notify_master(
            master_agent_id="master-001",
            event_type="cash_flow_alert",
            data={"cash_flow": -5000},
        )
        assert isinstance(msg, AgentMessage)
        assert msg.to_agent == "master-001"
        assert msg.message_type == "broadcast"

    async def test_notify_master_payload_structure(
        self, initialized_agent: BusinessAgent
    ) -> None:
        msg = await initialized_agent.notify_master(
            master_agent_id="master-001",
            event_type="project_at_risk",
            data={"project_id": "proj-abc"},
        )
        assert msg.payload["event_type"] == "project_at_risk"
        assert msg.payload["data"]["project_id"] == "proj-abc"


# ---------------------------------------------------------------------------
# Fallback response
# ---------------------------------------------------------------------------


class TestFallbackResponse:
    async def test_fallback_mentions_capabilities(
        self, initialized_agent: BusinessAgent
    ) -> None:
        result = await initialized_agent._fallback_response("tell me a joke")
        assert "Business Partner Agent" in result
        assert "Finances" in result
        assert "Projects" in result

    async def test_fallback_includes_original_message(
        self, initialized_agent: BusinessAgent
    ) -> None:
        msg = "some_unrecognised_keyword_xyz"
        result = await initialized_agent._fallback_response(msg)
        assert msg[:100] in result


# ---------------------------------------------------------------------------
# FinancialTracker unit tests
# ---------------------------------------------------------------------------


class TestFinancialTracker:
    def test_default_construction(self) -> None:
        ft = FinancialTracker()
        assert ft.namespace == "business"
        assert ft.currency_symbol == "$"

    def test_custom_namespace(self) -> None:
        ft = FinancialTracker(namespace="test-ns")
        assert ft.namespace == "test-ns"

    def test_record_income(self, tracker: FinancialTracker) -> None:
        t = Transaction(TransactionType.INCOME, 1000.0, "consulting")
        txn_id = tracker.record_transaction(t)
        assert isinstance(txn_id, str)

    def test_record_expense(self, tracker: FinancialTracker) -> None:
        t = Transaction(TransactionType.EXPENSE, 500.0, "marketing")
        txn_id = tracker.record_transaction(t)
        assert isinstance(txn_id, str)

    def test_negative_amount_raises(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            Transaction(TransactionType.INCOME, -100.0)

    def test_calculate_revenue(self, tracker_with_data: FinancialTracker) -> None:
        revenue = tracker_with_data.calculate_revenue()
        assert revenue == pytest.approx(7000.0)

    def test_calculate_expenses(self, tracker_with_data: FinancialTracker) -> None:
        expenses = tracker_with_data.calculate_expenses()
        assert expenses == pytest.approx(1100.0)

    def test_calculate_cash_flow(self, tracker_with_data: FinancialTracker) -> None:
        cf = tracker_with_data.calculate_cash_flow()
        assert cf == pytest.approx(5900.0)

    def test_calculate_revenue_with_since(self, tracker: FinancialTracker) -> None:
        """Revenue from the past day should only include recent transactions."""
        old = datetime.now(UTC) - timedelta(days=60)
        tracker.record_transaction(
            Transaction(TransactionType.INCOME, 9999.0, "old", date=old)
        )
        recent = Transaction(TransactionType.INCOME, 100.0, "recent")
        tracker.record_transaction(recent)
        since = datetime.now(UTC) - timedelta(days=1)
        revenue = tracker.calculate_revenue(since=since)
        assert revenue == pytest.approx(100.0)

    def test_get_transactions_filter_by_type(
        self, tracker_with_data: FinancialTracker
    ) -> None:
        income_txns = tracker_with_data.get_transactions(
            transaction_type=TransactionType.INCOME
        )
        assert all(t.type == TransactionType.INCOME for t in income_txns)
        assert len(income_txns) == 2

    def test_get_transactions_filter_by_category(
        self, tracker_with_data: FinancialTracker
    ) -> None:
        txns = tracker_with_data.get_transactions(category="consulting")
        assert all("consulting" in t.category for t in txns)

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------

    def test_add_project(self, tracker: FinancialTracker) -> None:
        project = ProjectRecord(name="Alpha", status=ProjectStatus.ACTIVE)
        pid = tracker.add_project(project)
        assert isinstance(pid, str)

    def test_get_project(self, tracker: FinancialTracker) -> None:
        project = ProjectRecord(name="Beta")
        pid = tracker.add_project(project)
        fetched = tracker.get_project(pid)
        assert fetched is not None
        assert fetched.name == "Beta"

    def test_get_nonexistent_project(self, tracker: FinancialTracker) -> None:
        assert tracker.get_project("no-such-id") is None

    def test_add_duplicate_project_raises(self, tracker: FinancialTracker) -> None:
        project = ProjectRecord(name="Gamma")
        tracker.add_project(project)
        with pytest.raises(ValueError, match="already exists"):
            tracker.add_project(project)

    def test_list_projects(self, tracker: FinancialTracker) -> None:
        tracker.add_project(ProjectRecord(name="P1", status=ProjectStatus.ACTIVE))
        tracker.add_project(ProjectRecord(name="P2", status=ProjectStatus.PLANNING))
        projects = tracker.list_projects()
        assert len(projects) == 2

    def test_list_projects_filter_by_status(self, tracker: FinancialTracker) -> None:
        tracker.add_project(ProjectRecord(name="Active1", status=ProjectStatus.ACTIVE))
        tracker.add_project(ProjectRecord(name="Planning1", status=ProjectStatus.PLANNING))
        active = tracker.list_projects(status=ProjectStatus.ACTIVE)
        assert all(p.status == ProjectStatus.ACTIVE for p in active)

    def test_complete_milestone(self, tracker: FinancialTracker) -> None:
        deadline = datetime.now(UTC) + timedelta(days=30)
        ms = Milestone(title="Launch", due_date=deadline)
        project = ProjectRecord(name="Delta", milestones=[ms])
        pid = tracker.add_project(project)
        result = tracker.complete_milestone(pid, "Launch")
        assert result is True
        proj = tracker.get_project(pid)
        assert proj is not None
        assert proj.milestones[0].completed is True

    def test_complete_milestone_nonexistent_project(self, tracker: FinancialTracker) -> None:
        with pytest.raises(KeyError):
            tracker.complete_milestone("no-such-id", "Launch")

    # ------------------------------------------------------------------
    # Reports
    # ------------------------------------------------------------------

    def test_generate_financial_report(
        self, tracker_with_data: FinancialTracker
    ) -> None:
        report = tracker_with_data.generate_financial_report(months=1)
        assert isinstance(report, FinancialReport)
        assert report.total_income == pytest.approx(7000.0)
        assert report.total_expenses == pytest.approx(1100.0)
        assert report.net_profit == pytest.approx(5900.0)

    def test_financial_report_to_markdown(
        self, tracker_with_data: FinancialTracker
    ) -> None:
        report = tracker_with_data.generate_financial_report()
        md = report.to_markdown()
        assert "Financial Report" in md
        assert "Income" in md

    def test_financial_report_to_dict(
        self, tracker_with_data: FinancialTracker
    ) -> None:
        report = tracker_with_data.generate_financial_report()
        d = report.to_dict()
        assert "total_income" in d
        assert "total_expenses" in d
        assert "net_profit" in d
        assert "profit_margin_pct" in d

    def test_export_report_markdown(
        self, tracker_with_data: FinancialTracker
    ) -> None:
        report = tracker_with_data.generate_financial_report()
        result = tracker_with_data.export_report(report, ReportFormat.MARKDOWN)
        assert "Financial Report" in result

    def test_export_report_json(self, tracker_with_data: FinancialTracker) -> None:
        import json
        report = tracker_with_data.generate_financial_report()
        result = tracker_with_data.export_report(report, ReportFormat.JSON)
        parsed = json.loads(result)
        assert "total_income" in parsed

    def test_export_report_csv_empty(self, tracker: FinancialTracker) -> None:
        report = tracker.generate_financial_report()
        result = tracker.export_report(report, ReportFormat.CSV)
        # Empty tracker has no transactions — result should be empty or header only
        assert isinstance(result, str)

    def test_generate_project_status_report(self, tracker: FinancialTracker) -> None:
        tracker.add_project(
            ProjectRecord(name="Alpha", status=ProjectStatus.ACTIVE)
        )
        report = tracker.generate_project_status_report()
        assert report.summary["total"] == 1
        assert isinstance(report.summary["active"], int)

    def test_project_status_report_to_markdown(self, tracker: FinancialTracker) -> None:
        tracker.add_project(ProjectRecord(name="MyProject", status=ProjectStatus.ACTIVE))
        report = tracker.generate_project_status_report()
        md = report.to_markdown()
        assert "Project Status Report" in md
        assert "MyProject" in md

    def test_analyze_trends_returns_dict(
        self, tracker_with_data: FinancialTracker
    ) -> None:
        trends = tracker_with_data.analyze_trends(months=3)
        assert "monthly_income" in trends
        assert "monthly_expenses" in trends
        assert "income_trend_pct" in trends

    def test_analyze_trends_monthly_length(
        self, tracker_with_data: FinancialTracker
    ) -> None:
        trends = tracker_with_data.analyze_trends(months=3)
        assert len(trends["monthly_income"]) == 3
        assert len(trends["monthly_expenses"]) == 3

    # ------------------------------------------------------------------
    # ProjectRecord properties
    # ------------------------------------------------------------------

    def test_project_compute_health_green(self) -> None:
        project = ProjectRecord(
            name="Healthy",
            status=ProjectStatus.ACTIVE,
            budget=1000.0,
            actual_cost=500.0,
            deadline=datetime.now(UTC) + timedelta(days=30),
        )
        from mindyarn.agents.tools.financial_tracker import ProjectHealth
        assert project.compute_health() == ProjectHealth.GREEN

    def test_project_compute_health_yellow_near_deadline(self) -> None:
        project = ProjectRecord(
            name="Urgent",
            status=ProjectStatus.ACTIVE,
            deadline=datetime.now(UTC) + timedelta(days=3),
        )
        from mindyarn.agents.tools.financial_tracker import ProjectHealth
        assert project.compute_health() == ProjectHealth.YELLOW

    def test_project_compute_health_red_overdue(self) -> None:
        project = ProjectRecord(
            name="Overdue",
            status=ProjectStatus.ACTIVE,
            deadline=datetime.now(UTC) - timedelta(days=1),
        )
        from mindyarn.agents.tools.financial_tracker import ProjectHealth
        assert project.compute_health() == ProjectHealth.RED

    def test_project_budget_utilisation(self) -> None:
        project = ProjectRecord(name="Test", budget=1000.0, actual_cost=750.0)
        assert project.budget_utilisation == pytest.approx(0.75)

    def test_project_milestone_completion_rate(self) -> None:
        deadline = datetime.now(UTC) + timedelta(days=30)
        m1 = Milestone(title="M1", due_date=deadline, completed=True)
        m2 = Milestone(title="M2", due_date=deadline, completed=False)
        project = ProjectRecord(name="Test", milestones=[m1, m2])
        assert project.milestone_completion_rate == pytest.approx(0.5)
