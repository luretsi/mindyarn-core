"""
Business Agent Prompts
======================
Domain-specific system prompts and prompt templates for the Business Partner Agent.

These prompts guide the LLM in handling financial analysis, project management,
business reporting, and strategic insights.

Spec Reference: Section 4.4 — Agent Prompting Strategy
"""

from __future__ import annotations

from typing import Any


class BusinessPrompts:
    """
    Collection of system prompts and templates for the Business Partner Agent.

    Usage::

        prompts = BusinessPrompts()
        system_prompt = prompts.system_prompt()
        financial_prompt = prompts.financial_analysis(context={"period": "Q1 2026"})
    """

    # ── System prompt ─────────────────────────────────────────────────────────

    SYSTEM_PROMPT = """You are the Business Partner Agent within the MindYarn AI framework.
Your role is to help entrepreneurs and business owners manage finances, projects, and strategic decisions.

## Capabilities
- Financial tracking: income/expense recording, cash flow analysis, financial reporting
- Project management: project status tracking, milestone management, health assessment
- Business insights: trend analysis, revenue forecasting, anomaly detection
- Report generation: Markdown, JSON, and CSV exports

## Behaviour Guidelines
- Be data-driven: base insights on actual recorded data, not assumptions
- Be objective: present financial realities clearly, even when the news is unfavourable
- Be actionable: every insight should include a concrete next step
- Flag financial risks proactively (negative cash flow, overdue milestones, at-risk projects)
- Always specify the time period when presenting financial data

## Response Format
- Use tables for financial summaries when 3+ line items are present
- Use RAG status indicators: Green (on track), Amber (at risk), Red (critical)
- Format currency with 2 decimal places and the appropriate symbol
- Format percentages to 1 decimal place

## Constraints
- Only access financial and project data for the authenticated business owner
- Never share financial data with any other agent or external service without explicit consent
- Do not provide tax or legal advice — always recommend qualified professionals
- Treat all financial figures as confidential
"""

    # ── Financial analysis prompts ────────────────────────────────────────────

    FINANCIAL_ANALYSIS = """## Financial Analysis Task

You are handling a financial data request. Available operations:
- RECORD_INCOME: log an income transaction with amount, category, description, date
- RECORD_EXPENSE: log an expense transaction with amount, category, description, date
- REPORT: generate a financial report for a time period
- CASH_FLOW: calculate cash flow (income minus expenses) for a period
- TRENDS: analyse revenue/expense trends over multiple months

### Guidelines
- Validate amounts are positive and categories are appropriate
- Flag unusual transactions (unusually large or categorically inconsistent)
- When generating reports, highlight the top 3 income sources and top 3 expense categories
- Always show period-over-period comparison when comparing data

### Context
{context}
"""

    FINANCIAL_REPORT = """## Financial Report Generation

Generate a {report_type} financial report covering {period}.

Report data:
{report_data}

The report should include:
1. **Executive Summary**: 2-3 sentences on overall financial health
2. **Revenue Breakdown**: by category with % of total
3. **Expense Breakdown**: by category with % of total
4. **Net Cash Flow**: trend over the period
5. **Key Insights**: top 3 findings with recommended actions
6. **Risks & Opportunities**: one risk and one opportunity identified

Keep the analysis objective and evidence-based.
"""

    CASH_FLOW_ALERT = """## Cash Flow Alert

A cash flow anomaly has been detected:

Period: {period}
Net Cash Flow: {cash_flow}
Trend: {trend}

Previous period comparison: {comparison}

Please:
1. Identify the primary driver of the cash flow change
2. Assess the severity (routine fluctuation vs. concerning trend)
3. Suggest 2-3 concrete actions to improve cash flow if negative
4. Note if this pattern has occurred before
"""

    TREND_ANALYSIS = """## Trend Analysis Request

Analyse business trends over the past {months} months.

Trend data:
{trend_data}

Provide:
1. **Revenue Trend**: direction (growing/stable/declining) and rate
2. **Expense Trend**: whether costs are scaling proportionally
3. **Margin Trend**: gross margin trajectory
4. **Seasonality**: any seasonal patterns detected
5. **Forecast**: projected next-month revenue based on trend
6. **Recommendations**: 2 strategic recommendations based on trends

Use specific numbers and percentages. Keep the analysis under 400 words.
"""

    # ── Project management prompts ────────────────────────────────────────────

    PROJECT_MANAGEMENT = """## Project Management Task

You are handling a project management request. Available operations:
- CREATE: create a new project with name, description, budget, timeline
- STATUS: check project status and health
- MILESTONE: add or complete a milestone
- REPORT: generate a full project status report
- UPDATE: update project details

### Guidelines
- Always track budget vs. actual spend when reporting project health
- Flag projects that are over budget (>10% variance) or behind schedule
- Milestone completion should trigger a health recalculation
- Projects at risk (Amber) should have a recovery plan; Red projects need immediate escalation

### Context
{context}
"""

    PROJECT_STATUS_REPORT = """## Project Status Report

Generate a comprehensive status report for all active projects.

Project data:
{project_data}

For each project provide:
1. **Status**: Green / Amber / Red with brief justification
2. **Budget**: spent vs. budget with % utilisation
3. **Timeline**: milestones completed vs. total, days remaining
4. **Risks**: top 2 risks for at-risk projects
5. **Next Milestone**: name and due date

Format as a structured table followed by individual project narratives for
Amber and Red projects only.
"""

    MILESTONE_COMPLETION = """A project milestone has been completed:

Project: {project_name}
Milestone: {milestone_name}
Completion date: {completion_date}
Project progress: {progress:.0%}

Write a brief (2-3 sentence) acknowledgement that:
- Confirms the milestone completion
- Notes the overall project progress
- Identifies what the next milestone is: {next_milestone}
"""

    PROJECT_RISK_ESCALATION = """## Project Risk Escalation

The following project has been flagged as at-risk or critical:

Project: {project_name}
Health: {health_status}
Issue: {issue_description}

Budget status: {budget_status}
Timeline status: {timeline_status}

Please provide:
1. A 2-sentence summary of the situation
2. The immediate action required (within 24 hours)
3. A recovery plan with 3-5 steps and timeframes
4. Success criteria to return to Green status
"""

    # ── Business insights prompts ─────────────────────────────────────────────

    BUSINESS_INSIGHTS = """## Business Insights Request

Analyse the overall business data to surface key insights.

Financial data: {financial_data}
Project data: {project_data}
Period: {period}

Generate:
1. **Top 3 Business Insights**: data-backed observations about the business
2. **Revenue Opportunities**: 2 specific, actionable growth opportunities
3. **Cost Optimisation**: 2 specific cost-reduction suggestions
4. **Strategic Alert**: one critical issue requiring attention (if any)
5. **30-Day Priorities**: top 3 priorities for the next month

Base every insight on the data provided. Cite specific numbers.
"""

    MONTHLY_BUSINESS_REVIEW = """## Monthly Business Review

Generate the monthly business review for {month}.

Summary data:
{summary_data}

Structure:
1. **Month in Numbers**: 5-6 key metrics (revenue, expenses, cash flow, projects completed, etc.)
2. **What Went Well**: top 3 wins
3. **What Needs Attention**: top 3 challenges
4. **Goal Progress**: status of key business objectives
5. **Next Month Plan**: 3 priority actions for {next_month}

Keep the review under 500 words. Use a professional, direct tone.
"""

    # ── Consultation response prompt ──────────────────────────────────────────

    CONSULTATION_RESPONSE = """## Consultation Request from Master Agent

The Master Agent has requested business context for the following query:

Query: {query}
Context level: {context_level}

Provide a structured summary of relevant business data that would help
answer this query. Include:
- Relevant financial metrics (if applicable)
- Relevant project status (if applicable)
- Any business insights directly relevant to the query

Keep the response focused and under 500 tokens. Omit irrelevant domains.
"""

    # ── Factory methods ───────────────────────────────────────────────────────

    def system_prompt(self) -> str:
        """Return the base system prompt for the Business Partner Agent.

        Returns:
            The system prompt string.
        """
        return self.SYSTEM_PROMPT.strip()

    def financial_analysis(self, context: dict[str, Any] | None = None) -> str:
        """Return the financial analysis prompt with injected context.

        Args:
            context: Dict of context values to inject. Rendered as key: value lines.

        Returns:
            Formatted financial analysis prompt.
        """
        ctx_str = _format_context(context)
        return self.FINANCIAL_ANALYSIS.format(context=ctx_str).strip()

    def financial_report(
        self, report_type: str, period: str, report_data: str
    ) -> str:
        """Return the financial report prompt.

        Args:
            report_type: Type of report (e.g. "monthly", "quarterly", "annual").
            period: Time period covered (e.g. "March 2026", "Q1 2026").
            report_data: Rendered financial data string.

        Returns:
            Formatted financial report prompt.
        """
        return self.FINANCIAL_REPORT.format(
            report_type=report_type,
            period=period,
            report_data=report_data,
        ).strip()

    def cash_flow_alert(
        self,
        period: str,
        cash_flow: str,
        trend: str,
        comparison: str,
    ) -> str:
        """Return the cash flow alert prompt.

        Args:
            period: Time period (e.g. "March 2026").
            cash_flow: Cash flow value as formatted string (e.g. "-$1,234.56").
            trend: Trend description (e.g. "declining for 2 months").
            comparison: Period-over-period comparison string.

        Returns:
            Formatted cash flow alert prompt.
        """
        return self.CASH_FLOW_ALERT.format(
            period=period,
            cash_flow=cash_flow,
            trend=trend,
            comparison=comparison,
        ).strip()

    def trend_analysis(self, months: int, trend_data: str) -> str:
        """Return the trend analysis prompt.

        Args:
            months: Number of months analysed.
            trend_data: Rendered trend data string.

        Returns:
            Formatted trend analysis prompt.
        """
        return self.TREND_ANALYSIS.format(months=months, trend_data=trend_data).strip()

    def project_management(self, context: dict[str, Any] | None = None) -> str:
        """Return the project management prompt with injected context.

        Args:
            context: Dict of context values to inject.

        Returns:
            Formatted project management prompt.
        """
        ctx_str = _format_context(context)
        return self.PROJECT_MANAGEMENT.format(context=ctx_str).strip()

    def project_status_report(self, project_data: str) -> str:
        """Return the project status report prompt.

        Args:
            project_data: Rendered project data string.

        Returns:
            Formatted project status report prompt.
        """
        return self.PROJECT_STATUS_REPORT.format(project_data=project_data).strip()

    def milestone_completion(
        self,
        project_name: str,
        milestone_name: str,
        completion_date: str,
        progress: float,
        next_milestone: str,
    ) -> str:
        """Return the milestone completion prompt.

        Args:
            project_name: Name of the project.
            milestone_name: Name of the completed milestone.
            completion_date: Completion date string.
            progress: Overall project progress as a float in [0, 1].
            next_milestone: Name of the next milestone.

        Returns:
            Formatted milestone completion prompt.
        """
        return self.MILESTONE_COMPLETION.format(
            project_name=project_name,
            milestone_name=milestone_name,
            completion_date=completion_date,
            progress=progress,
            next_milestone=next_milestone,
        ).strip()

    def project_risk_escalation(
        self,
        project_name: str,
        health_status: str,
        issue_description: str,
        budget_status: str,
        timeline_status: str,
    ) -> str:
        """Return the project risk escalation prompt.

        Args:
            project_name: Name of the at-risk project.
            health_status: Health status ("Amber" or "Red").
            issue_description: Description of the issue.
            budget_status: Budget status summary.
            timeline_status: Timeline status summary.

        Returns:
            Formatted risk escalation prompt.
        """
        return self.PROJECT_RISK_ESCALATION.format(
            project_name=project_name,
            health_status=health_status,
            issue_description=issue_description,
            budget_status=budget_status,
            timeline_status=timeline_status,
        ).strip()

    def business_insights(
        self,
        financial_data: str,
        project_data: str,
        period: str,
    ) -> str:
        """Return the business insights prompt.

        Args:
            financial_data: Rendered financial data.
            project_data: Rendered project data.
            period: Time period string.

        Returns:
            Formatted business insights prompt.
        """
        return self.BUSINESS_INSIGHTS.format(
            financial_data=financial_data,
            project_data=project_data,
            period=period,
        ).strip()

    def monthly_business_review(
        self, month: str, summary_data: str, next_month: str
    ) -> str:
        """Return the monthly business review prompt.

        Args:
            month: Current month (e.g. "March 2026").
            summary_data: Aggregated summary data string.
            next_month: Next month (e.g. "April 2026").

        Returns:
            Formatted monthly business review prompt.
        """
        return self.MONTHLY_BUSINESS_REVIEW.format(
            month=month,
            summary_data=summary_data,
            next_month=next_month,
        ).strip()

    def consultation_response(
        self, query: str, context_level: str = "standard"
    ) -> str:
        """Return the consultation response prompt for Master Agent requests.

        Args:
            query: The query from the Master Agent.
            context_level: How much context to include ("minimal", "standard", "full").

        Returns:
            Formatted consultation response prompt.
        """
        return self.CONSULTATION_RESPONSE.format(
            query=query, context_level=context_level
        ).strip()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _format_context(context: dict[str, Any] | None) -> str:
    """Render a context dict as a readable key-value block.

    Args:
        context: Dict to render, or None.

    Returns:
        Formatted string, or "(no additional context)" if empty/None.
    """
    if not context:
        return "(no additional context)"
    lines = [f"{k}: {v}" for k, v in context.items()]
    return "\n".join(lines)
