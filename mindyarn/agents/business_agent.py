"""
Business Partner Agent
======================
Specialist agent for managing business domains: financial tracking, project
management, and strategic business insights.

Spec Reference: Section 4, F-005 — Business Partner Agent
Implementation: Phase 1.2 — Agent Runtime
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

UTC = timezone.utc

from agents.base.agent import AgentMessage, AgentType, BaseAgent
from mindyarn.agents.llm_client import LLMClient, LLMError, create_llm_client
from mindyarn.agents.prompts.business_prompts import BusinessPrompts
from mindyarn.agents.tools.financial_tracker import FinancialTracker, ReportFormat
from config.logging import get_logger
from mindyarn.memory.context_manager import ContextManager

logger = get_logger(__name__)

# Memory namespace for business domain (isolated from personal data)
BUSINESS_NAMESPACE = "business"


class BusinessAgent(BaseAgent):
    """
    Business Partner Agent — manages the user's business domain.

    Responsibilities:
        - Financial tracking (income/expense recording, cash flow, reports)
        - Project management (status tracking, milestone management, health)
        - Business insights (trend analysis, revenue forecasting, anomalies)
        - Report generation (Markdown, JSON, CSV)

    Memory:
        Uses the ``"business"`` namespace in the shared vector store and a
        dedicated :class:`ContextManager` for session working memory.

    Tools:
        - :class:`~mindyarn.agents.tools.financial_tracker.FinancialTracker` — full financial management

    Example::

        agent = BusinessAgent(customer_id="cust-abc123")
        await agent.initialize()
        response = await agent.process("Show me last month's financial report")
    """

    agent_type = AgentType.BUSINESS

    def __init__(
        self,
        agent_id: str | None = None,
        customer_id: str | None = None,
        config: dict[str, Any] | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        super().__init__(agent_id=agent_id, customer_id=customer_id, config=config)

        # Domain tool — initialised lazily in initialize()
        self._financial_tracker: FinancialTracker | None = None

        # Prompts library
        self._prompts = BusinessPrompts()

        # Session working memory
        self._context_manager: ContextManager | None = None

        # LLM client — injected or created lazily
        self._llm: LLMClient | None = llm_client

        # Autonomy level from config
        self._autonomy_level: float = float(
            (config or {}).get("autonomy_level", 0.5)
        )

        # Cumulative LLM usage tracking
        self._total_llm_tokens: int = 0
        self._total_llm_cost: float = 0.0

        self._logger = get_logger(
            f"agent.business.{self.agent_id}"
        )

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """
        Initialize the Business Partner Agent.

        Sets up:
        - Financial tracker tool
        - Session context manager with business namespace
        - Loads system prompt into context

        Raises:
            RuntimeError: If tool initialization fails.
        """
        await super().initialize()

        # Instantiate tool
        self._financial_tracker = FinancialTracker(
            namespace=BUSINESS_NAMESPACE
        )

        # Create context manager with business namespace
        session_id = f"{self.agent_id}-session"
        self._context_manager = ContextManager(
            session_id=session_id,
            default_namespace=BUSINESS_NAMESPACE,
            max_tokens_per_session=int(
                self.config.get("max_context_tokens", 4096)
            ),
        )

        # Seed context with system prompt
        self._context_manager.add_turn(
            role="system",
            content=self._prompts.system_prompt(),
            importance=1.0,
        )

        self._logger.info(
            "business_agent.initialized",
            agent_id=self.agent_id,
            customer_id=self.customer_id,
            autonomy_level=self._autonomy_level,
        )

    async def hibernate(self) -> None:
        """Persist session context and release active resources."""
        if self._context_manager is not None:
            session_data = self._context_manager.serialize_session()
            self._logger.debug(
                "business_agent.hibernating",
                agent_id=self.agent_id,
                context_bytes=len(session_data.encode()),
            )
        await super().hibernate()

    async def terminate(self) -> None:
        """Clean shutdown: flush context, close tool connections."""
        self._financial_tracker = None
        if self._context_manager is not None:
            for sid in list(self._context_manager._sessions.keys()):
                self._context_manager.close_session(sid)
        await super().terminate()

    # ── Core process ──────────────────────────────────────────────────────────

    async def process(self, message: str, **kwargs: Any) -> str:
        """
        Process an incoming user message or agent request.

        Routes to one of:
        - :meth:`handle_financial_request` — financial operations
        - :meth:`handle_project_request` — project management
        - :meth:`handle_insights_request` — business insights and trends
        - :meth:`handle_report_request` — report generation and export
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
            "business_agent.process",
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

        # Route by intent
        resolved_intent = intent or self._classify_intent(message)

        try:
            if resolved_intent == "financial":
                response = await self.handle_financial_request(message, **kwargs)
            elif resolved_intent == "project":
                response = await self.handle_project_request(message, **kwargs)
            elif resolved_intent == "insights":
                response = await self.handle_insights_request(message, **kwargs)
            elif resolved_intent == "report":
                response = await self.handle_report_request(message, **kwargs)
            elif resolved_intent == "consultation":
                response = await self.handle_consultation(message, **kwargs)
            else:
                response = await self._fallback_response(message)

        except Exception as exc:
            self._logger.error(
                "business_agent.process_error",
                agent_id=self.agent_id,
                intent=resolved_intent,
                error=str(exc),
            )
            response = (
                "I encountered an error processing your business request. "
                f"Please try again or rephrase your message. (Error: {exc})"
            )

        # Record assistant turn
        if self._context_manager is not None:
            self._context_manager.add_turn(
                role="assistant",
                content=response,
                session_id=session_id,
                importance=0.6,
            )

        return response

    # ── Domain handlers ───────────────────────────────────────────────────────

    async def handle_financial_request(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Handle financial data requests.

        Supports income/expense recording, cash flow queries, and category
        breakdowns.

        Args:
            message: The user's financial request.
            **kwargs: Additional context (e.g. ``months`` for period).

        Returns:
            Financial operation result as a human-readable string.
        """
        self._ensure_initialized()
        assert self._financial_tracker is not None

        months: int = int(kwargs.get("months", 1))
        msg_lower = message.lower()

        self._logger.debug(
            "business_agent.financial_request",
            message_preview=message[:80],
        )

        # Cash flow query
        if any(kw in msg_lower for kw in ("cash flow", "cashflow", "net", "balance")):
            since = datetime.now(UTC) - timedelta(days=months * 30)
            revenue = self._financial_tracker.calculate_revenue(since=since)
            expenses = self._financial_tracker.calculate_expenses(since=since)
            cash_flow = self._financial_tracker.calculate_cash_flow(since=since)
            period = f"last {months} month(s)"
            lines = [
                f"**Cash Flow Summary — {period}**",
                f"- Revenue: ${revenue:,.2f}",
                f"- Expenses: ${expenses:,.2f}",
                f"- Net Cash Flow: ${cash_flow:,.2f}",
            ]
            if cash_flow < 0:
                lines.append("\n**Alert**: Negative cash flow detected.")
                alert_prompt = self._prompts.cash_flow_alert(
                    period=period,
                    cash_flow=f"${cash_flow:,.2f}",
                    trend="negative",
                    comparison="N/A (Phase 1 stub)",
                )
                lines.append(f"[Alert prompt prepared ({len(alert_prompt)} chars)]")
            return "\n".join(lines)

        # Record income
        if any(kw in msg_lower for kw in ("income", "earned", "received", "revenue")):
            prompt = self._prompts.financial_analysis(
                context={"operation": "RECORD_INCOME", "message": message}
            )
            llm_response = await self._call_llm_with_prompt(prompt, task="record_income")
            if llm_response is not None:
                return llm_response
            return (
                f"[Record income — LLM unavailable]\n"
                f"To record income use FinancialTracker.record_income() directly.\n"
                f"Prepared prompt ({len(prompt)} chars)."
            )

        # Record expense
        if any(kw in msg_lower for kw in ("expense", "spent", "paid", "cost", "bill")):
            prompt = self._prompts.financial_analysis(
                context={"operation": "RECORD_EXPENSE", "message": message}
            )
            llm_response = await self._call_llm_with_prompt(prompt, task="record_expense")
            if llm_response is not None:
                return llm_response
            return (
                f"[Record expense — LLM unavailable]\n"
                f"To record an expense use FinancialTracker.record_expense() directly.\n"
                f"Prepared prompt ({len(prompt)} chars)."
            )

        # Default: show financial summary
        report = self._financial_tracker.generate_financial_report(months=months)
        return report.to_markdown()

    async def handle_project_request(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Handle project management requests.

        Supports project status checks, milestone updates, and health reports.

        Args:
            message: The user's project request.
            **kwargs: Additional context (e.g. ``project_id``).

        Returns:
            Project management result as a human-readable string.
        """
        self._ensure_initialized()
        assert self._financial_tracker is not None

        project_id: str | None = kwargs.get("project_id")
        msg_lower = message.lower()

        self._logger.debug(
            "business_agent.project_request",
            message_preview=message[:80],
            project_id=project_id,
        )

        # Status report
        if any(kw in msg_lower for kw in ("status", "overview", "all projects", "health")):
            status_report = self._financial_tracker.generate_project_status_report()
            return status_report.to_markdown()

        # Create project
        if any(kw in msg_lower for kw in ("create", "new project", "add project", "start project")):
            prompt = self._prompts.project_management(
                context={"operation": "CREATE", "message": message}
            )
            llm_response = await self._call_llm_with_prompt(prompt, task="create_project")
            if llm_response is not None:
                return llm_response
            return (
                f"[Create project — LLM unavailable]\n"
                f"To create a project use FinancialTracker.create_project() directly.\n"
                f"Prepared prompt ({len(prompt)} chars)."
            )

        # Milestone completion
        if any(kw in msg_lower for kw in ("milestone", "complete milestone", "done")):
            prompt = self._prompts.project_management(
                context={"operation": "MILESTONE", "message": message}
            )
            llm_response = await self._call_llm_with_prompt(prompt, task="milestone_update")
            if llm_response is not None:
                return llm_response
            return (
                f"[Milestone update — LLM unavailable]\n"
                f"To complete a milestone use FinancialTracker.complete_milestone() directly.\n"
                f"Prepared prompt ({len(prompt)} chars)."
            )

        # Default
        status_report = self._financial_tracker.generate_project_status_report()
        return status_report.to_markdown()

    async def handle_insights_request(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Generate business insights and trend analysis.

        Args:
            message: The user's insights request.
            **kwargs: Additional context (e.g. ``months``).

        Returns:
            Business insights as a human-readable string.
        """
        self._ensure_initialized()
        assert self._financial_tracker is not None

        months: int = int(kwargs.get("months", 3))

        self._logger.debug(
            "business_agent.insights_request",
            months=months,
        )

        trends = self._financial_tracker.analyze_trends(months=months)

        lines = [f"**Business Trends — last {months} months**\n"]

        monthly_income: list[float] = trends.get("monthly_income", [])
        monthly_expenses_list: list[float] = trends.get("monthly_expenses", [])

        if monthly_income:
            lines.append("**Monthly Income:**")
            for i, amount in enumerate(monthly_income, 1):
                lines.append(f"  Month {i}: ${amount:,.2f}")

        if monthly_expenses_list:
            lines.append("\n**Monthly Expenses:**")
            for i, amount in enumerate(monthly_expenses_list, 1):
                lines.append(f"  Month {i}: ${amount:,.2f}")

        income_trend = trends.get("income_trend_pct")
        if income_trend is not None:
            direction = "▲" if income_trend >= 0 else "▼"
            lines.append(f"\n**Income Growth Rate**: {direction} {abs(income_trend):.1f}%")

        if trends.get("insights"):
            lines.append("\n**Insights:**")
            for insight in trends["insights"]:
                lines.append(f"- {insight}")

        if len(lines) == 1:
            lines.append("Insufficient data for trend analysis. Record more transactions to unlock insights.")

        # Prepare LLM prompt for deeper analysis
        prompt = self._prompts.trend_analysis(
            months=months,
            trend_data="\n".join(lines),
        )
        llm_response = await self._call_llm_with_prompt(prompt, task="trend_analysis")
        if llm_response is not None:
            lines.append(f"\n**LLM Analysis:**\n{llm_response}")
        else:
            lines.append(f"\n[LLM trend analysis — LLM unavailable. Prompt ({len(prompt)} chars)]")

        return "\n".join(lines)

    async def handle_report_request(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Generate and optionally export a financial or project report.

        Args:
            message: The user's report request.
            **kwargs: Additional context:
                - ``months`` (int): Period covered.
                - ``format`` (str): "markdown", "json", or "csv".

        Returns:
            Report content string.
        """
        self._ensure_initialized()
        assert self._financial_tracker is not None

        months: int = int(kwargs.get("months", 1))
        fmt_str: str = kwargs.get("format", "markdown").lower()
        msg_lower = message.lower()

        self._logger.debug(
            "business_agent.report_request",
            months=months,
            format=fmt_str,
        )

        # Map format string to enum
        format_map = {
            "markdown": ReportFormat.MARKDOWN,
            "json": ReportFormat.JSON,
            "csv": ReportFormat.CSV,
        }
        report_format = format_map.get(fmt_str, ReportFormat.MARKDOWN)

        if any(kw in msg_lower for kw in ("project", "projects")):
            status_report = self._financial_tracker.generate_project_status_report()
            return status_report.to_markdown()

        # Financial report
        report = self._financial_tracker.generate_financial_report(months=months)
        exported = self._financial_tracker.export_report(report, report_format)

        prompt = self._prompts.financial_report(
            report_type="monthly",
            period=f"last {months} month(s)",
            report_data=exported[:1000],
        )

        if report_format == ReportFormat.MARKDOWN:
            return exported
        return f"Report generated in {fmt_str.upper()} format ({len(exported)} chars).\n\n{exported[:500]}..."

    async def handle_consultation(
        self, message: str, **kwargs: Any
    ) -> str:
        """
        Respond to a consultation request from the Master Agent.

        Args:
            message: The consultation query.
            **kwargs: Additional context (e.g. ``context_level``).

        Returns:
            Structured business context summary.
        """
        self._ensure_initialized()
        assert self._financial_tracker is not None

        context_level: str = kwargs.get("context_level", "standard")
        months: int = int(kwargs.get("months", 1))

        self._logger.info(
            "business_agent.consultation",
            agent_id=self.agent_id,
            context_level=context_level,
            query_preview=message[:80],
        )

        revenue = self._financial_tracker.calculate_revenue(since=datetime.now(UTC) - timedelta(days=months * 30))
        expenses = self._financial_tracker.calculate_expenses(since=datetime.now(UTC) - timedelta(days=months * 30))
        cash_flow = self._financial_tracker.calculate_cash_flow(since=datetime.now(UTC) - timedelta(days=months * 30))
        status_report = self._financial_tracker.generate_project_status_report()

        prompt = self._prompts.consultation_response(
            query=message, context_level=context_level
        )
        llm_response = await self._call_llm_with_prompt(prompt, task="consultation")
        if llm_response is not None:
            return f"**Business Agent Context**\n{llm_response}"

        return (
            f"**Business Agent Context**\n"
            f"Revenue (last {months}mo): ${revenue:,.2f}\n"
            f"Expenses (last {months}mo): ${expenses:,.2f}\n"
            f"Cash Flow: ${cash_flow:,.2f}\n"
            f"Total Projects: {status_report.summary.get('total', 0)}\n"
            f"At-Risk Projects: {status_report.summary.get('yellow', 0) + status_report.summary.get('red', 0)}\n"
            f"[Full context — LLM unavailable. Prompt ({len(prompt)} chars)]"
        )

    # ── Tool accessors ─────────────────────────────────────────────────────────

    @property
    def financial_tracker(self) -> FinancialTracker:
        """Return the FinancialTracker instance.

        Raises:
            RuntimeError: If the agent has not been initialized.
        """
        self._ensure_initialized()
        assert self._financial_tracker is not None
        return self._financial_tracker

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
            "business_agent.delegation_received",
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
            event_type: Event type string (e.g. "cash_flow_alert", "project_at_risk").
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
            Intent string: "financial" | "project" | "insights" | "report" | "consultation" | "unknown"
        """
        msg_lower = message.lower()

        financial_keywords = {
            "income", "expense", "revenue", "cash flow", "cashflow",
            "transaction", "invoice", "payment", "earn", "spend",
            "profit", "loss", "budget",
        }
        project_keywords = {
            "project", "milestone", "deadline", "deliverable",
            "sprint", "task", "scope", "timeline", "status",
        }
        insights_keywords = {
            "trend", "insight", "analysis", "forecast", "predict",
            "grow", "decline", "pattern", "seasonal", "anomaly",
        }
        report_keywords = {
            "report", "export", "summary", "csv", "json",
            "download", "generate report", "financial report",
        }
        consultation_keywords = {
            "consult", "context", "business data", "report back",
        }

        if any(kw in msg_lower for kw in financial_keywords):
            return "financial"
        if any(kw in msg_lower for kw in project_keywords):
            return "project"
        if any(kw in msg_lower for kw in insights_keywords):
            return "insights"
        if any(kw in msg_lower for kw in report_keywords):
            return "report"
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
            "I'm your Business Partner Agent. I can help you with:\n"
            "- **Finances**: income/expense tracking, cash flow, reports\n"
            "- **Projects**: status, milestones, health assessments\n"
            "- **Insights**: trends, forecasts, business analysis\n"
            "- **Reports**: Markdown, JSON, CSV exports\n\n"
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
            task: Short label for logging (e.g. ``"record_income"``).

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
                "business_agent.llm_call task=%s tokens=%s cost=%.6f",
                task,
                response.tokens_used,
                response.cost,
            )
            return response.content
        except LLMError as exc:
            self._logger.warning(
                "business_agent.llm_error task=%s error=%s",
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
        if self._financial_tracker is None:
            raise RuntimeError(
                f"BusinessAgent {self.agent_id} has not been initialized. "
                "Call await agent.initialize() first."
            )
