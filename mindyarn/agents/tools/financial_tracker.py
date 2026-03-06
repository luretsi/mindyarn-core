"""agents.tools.financial_tracker – Financial tracking stub for the Business Partner Agent.

Tracks income, expenses, and projects; computes financial metrics; and
generates reports.  All data lives in-memory (Phase 1.2 stub).  The interface
mirrors a typical bookkeeping system and is designed to be backed by a
persistent store (e.g. SQLAlchemy + PostgreSQL) in later phases.

Data model
----------
``Transaction``
    A single income or expense record.

``ProjectRecord``
    A tracked business project with status, milestones, and deadlines.

``FinancialReport``
    A generated financial summary (revenue, expenses, profit, cash flow).

``ProjectStatusReport``
    A generated project health report.

Example usage::

    from agents.tools.financial_tracker import FinancialTracker, Transaction, TransactionType

    tracker = FinancialTracker()
    tracker.record_transaction(Transaction(
        type=TransactionType.INCOME,
        amount=5000.00,
        category="consulting",
        description="Client A — March invoice",
    ))
    report = tracker.generate_financial_report(months=1)
    print(report.to_markdown())
"""

from __future__ import annotations

import csv
import io
import json
import logging
import statistics
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class TransactionType(str, Enum):
    """Direction of a financial transaction.

    Attributes:
        INCOME: Money received (revenue, investments, grants).
        EXPENSE: Money paid out (costs, salaries, subscriptions).
    """

    INCOME = "income"
    EXPENSE = "expense"


class ProjectStatus(str, Enum):
    """Current state of a business project.

    Attributes:
        PLANNING: Project scoped but not yet started.
        ACTIVE: Currently in progress.
        ON_HOLD: Temporarily paused.
        COMPLETED: Successfully delivered.
        CANCELLED: Abandoned before completion.
    """

    PLANNING = "planning"
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ProjectHealth(str, Enum):
    """Computed health indicator for a project.

    Attributes:
        GREEN: On track; no blockers.
        YELLOW: Minor risks; attention needed.
        RED: At risk; immediate action required.
    """

    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


class ReportFormat(str, Enum):
    """Output format for generated reports.

    Attributes:
        MARKDOWN: Human-readable Markdown.
        JSON: Machine-readable JSON.
        CSV: Comma-separated values (tabular data only).
    """

    MARKDOWN = "markdown"
    JSON = "json"
    CSV = "csv"


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class Transaction:
    """A single financial transaction.

    Args:
        type: Income or expense.
        amount: Monetary value (always positive; direction given by ``type``).
        category: Grouping label (e.g. ``"consulting"``, ``"saas"``,
            ``"payroll"``, ``"marketing"``).
        description: Human-readable description.
        transaction_id: Unique identifier; auto-generated.
        date: UTC-aware timestamp; defaults to now.
        tags: Optional list of free-text tags.
        metadata: Arbitrary extra fields.
    """

    type: TransactionType
    amount: float
    category: str = "uncategorised"
    description: str = ""
    transaction_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    date: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.amount < 0:
            raise ValueError(
                "Transaction.amount must be non-negative. "
                "Use TransactionType to indicate direction."
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "transaction_id": self.transaction_id,
            "type": self.type.value,
            "amount": self.amount,
            "category": self.category,
            "description": self.description,
            "date": self.date.isoformat(),
            "tags": self.tags,
            "metadata": self.metadata,
        }


@dataclass
class Milestone:
    """A single project milestone.

    Args:
        title: Milestone name.
        due_date: UTC-aware due datetime.
        completed: Whether the milestone has been achieved.
        completed_at: When it was completed, if at all.
        description: Optional description.
    """

    title: str
    due_date: datetime
    completed: bool = False
    completed_at: datetime | None = None
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "title": self.title,
            "due_date": self.due_date.isoformat(),
            "completed": self.completed,
            "completed_at": (
                self.completed_at.isoformat() if self.completed_at else None
            ),
            "description": self.description,
        }


@dataclass
class ProjectRecord:
    """A tracked business project.

    Args:
        name: Project display name.
        status: Current :class:`ProjectStatus`.
        project_id: Unique identifier; auto-generated.
        description: Optional longer description.
        client: Client or stakeholder name.
        budget: Total project budget (0 = no budget set).
        actual_cost: Accumulated actual spend.
        deadline: Hard deadline (UTC-aware).
        milestones: Ordered list of project milestones.
        tags: Free-text tags.
        created_at: When the project was first recorded.
        metadata: Arbitrary extra fields.
    """

    name: str
    status: ProjectStatus = ProjectStatus.PLANNING
    project_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    description: str = ""
    client: str = ""
    budget: float = 0.0
    actual_cost: float = 0.0
    deadline: datetime | None = None
    milestones: list[Milestone] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def budget_utilisation(self) -> float:
        """Actual cost as a fraction of budget (0.0–1.0+).

        Returns:
            Utilisation ratio; ``0.0`` if budget is not set.
        """
        return self.actual_cost / self.budget if self.budget > 0 else 0.0

    @property
    def milestone_completion_rate(self) -> float:
        """Fraction of milestones completed (0.0–1.0).

        Returns:
            Completion ratio; ``0.0`` if no milestones exist.
        """
        if not self.milestones:
            return 0.0
        completed = sum(1 for m in self.milestones if m.completed)
        return completed / len(self.milestones)

    @property
    def days_until_deadline(self) -> int | None:
        """Days remaining until the deadline, or ``None`` if not set.

        Negative values indicate the deadline has passed.
        """
        if self.deadline is None:
            return None
        delta = self.deadline - datetime.now(timezone.utc)
        return int(delta.total_seconds() / 86400)

    def compute_health(self) -> ProjectHealth:
        """Compute a RAG health indicator for the project.

        Rules:
        * ``RED`` if deadline is overdue or budget is > 110 % utilised.
        * ``YELLOW`` if deadline is within 7 days or budget is 90–110 %.
        * ``GREEN`` otherwise.

        Returns:
            :class:`ProjectHealth` indicator.
        """
        days = self.days_until_deadline
        util = self.budget_utilisation

        if (days is not None and days < 0) or util > 1.10:
            return ProjectHealth.RED
        if (days is not None and days <= 7) or util > 0.90:
            return ProjectHealth.YELLOW
        return ProjectHealth.GREEN

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "project_id": self.project_id,
            "name": self.name,
            "status": self.status.value,
            "description": self.description,
            "client": self.client,
            "budget": self.budget,
            "actual_cost": self.actual_cost,
            "budget_utilisation": round(self.budget_utilisation, 4),
            "deadline": self.deadline.isoformat() if self.deadline else None,
            "days_until_deadline": self.days_until_deadline,
            "milestones": [m.to_dict() for m in self.milestones],
            "milestone_completion_rate": round(self.milestone_completion_rate, 4),
            "health": self.compute_health().value,
            "tags": self.tags,
            "created_at": self.created_at.isoformat(),
            "metadata": self.metadata,
        }


@dataclass
class FinancialReport:
    """Aggregated financial report over a time window.

    Args:
        period_label: Human-readable period label (e.g. ``"March 2026"``).
        period_months: Number of months covered.
        total_income: Sum of all income transactions.
        total_expenses: Sum of all expense transactions.
        income_by_category: Income broken down by category.
        expense_by_category: Expenses broken down by category.
        transactions: All transactions in the period.
        generated_at: Report generation timestamp.
    """

    period_label: str
    period_months: int
    total_income: float
    total_expenses: float
    income_by_category: dict[str, float]
    expense_by_category: dict[str, float]
    transactions: list[dict[str, Any]]
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def net_profit(self) -> float:
        """Net profit = total income − total expenses."""
        return self.total_income - self.total_expenses

    @property
    def profit_margin(self) -> float:
        """Net profit margin (0.0–1.0); 0.0 if income is zero."""
        return self.net_profit / self.total_income if self.total_income else 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "period_label": self.period_label,
            "period_months": self.period_months,
            "total_income": round(self.total_income, 2),
            "total_expenses": round(self.total_expenses, 2),
            "net_profit": round(self.net_profit, 2),
            "profit_margin_pct": round(self.profit_margin * 100, 1),
            "income_by_category": {
                k: round(v, 2) for k, v in self.income_by_category.items()
            },
            "expense_by_category": {
                k: round(v, 2) for k, v in self.expense_by_category.items()
            },
            "transactions": self.transactions,
            "generated_at": self.generated_at.isoformat(),
        }

    def to_markdown(self) -> str:
        """Render the report as a human-readable Markdown string.

        Returns:
            Formatted Markdown report.
        """
        lines: list[str] = [
            f"## Financial Report — {self.period_label}",
            f"*Generated: {self.generated_at.strftime('%Y-%m-%d %H:%M UTC')}*",
            "",
            "### Summary",
            f"| Metric | Amount |",
            f"|--------|--------|",
            f"| Total Income | ${self.total_income:,.2f} |",
            f"| Total Expenses | ${self.total_expenses:,.2f} |",
            f"| Net Profit | ${self.net_profit:,.2f} |",
            f"| Profit Margin | {self.profit_margin * 100:.1f}% |",
            "",
        ]

        if self.income_by_category:
            lines.append("### Income by Category")
            for cat, amount in sorted(
                self.income_by_category.items(), key=lambda x: x[1], reverse=True
            ):
                lines.append(f"- **{cat}**: ${amount:,.2f}")
            lines.append("")

        if self.expense_by_category:
            lines.append("### Expenses by Category")
            for cat, amount in sorted(
                self.expense_by_category.items(), key=lambda x: x[1], reverse=True
            ):
                lines.append(f"- **{cat}**: ${amount:,.2f}")

        return "\n".join(lines)

    def to_csv(self) -> str:
        """Render the transaction list as a CSV string.

        Returns:
            CSV-formatted string with a header row.
        """
        output = io.StringIO()
        if not self.transactions:
            return ""
        fieldnames = list(self.transactions[0].keys())
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(self.transactions)
        return output.getvalue()


@dataclass
class ProjectStatusReport:
    """Aggregated project status report.

    Args:
        projects: List of project dictionaries (from :meth:`ProjectRecord.to_dict`).
        summary: High-level health counts.
        recommendations: Actionable recommendation strings.
        generated_at: Report generation timestamp.
    """

    projects: list[dict[str, Any]]
    summary: dict[str, Any]
    recommendations: list[str]
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "projects": self.projects,
            "summary": self.summary,
            "recommendations": self.recommendations,
            "generated_at": self.generated_at.isoformat(),
        }

    def to_markdown(self) -> str:
        """Render the report as a human-readable Markdown string.

        Returns:
            Formatted Markdown report.
        """
        lines: list[str] = [
            "## Project Status Report",
            f"*Generated: {self.generated_at.strftime('%Y-%m-%d %H:%M UTC')}*",
            "",
            "### Portfolio Summary",
        ]

        s = self.summary
        lines += [
            f"- Total projects: {s.get('total', 0)}",
            f"- Active: {s.get('active', 0)}",
            f"- Green: {s.get('green', 0)} | Yellow: {s.get('yellow', 0)} | Red: {s.get('red', 0)}",
            "",
            "### Projects",
        ]

        for p in self.projects:
            health_icon = {"green": "✅", "yellow": "⚠️", "red": "🔴"}.get(
                p.get("health", "green"), "○"
            )
            deadline_str = ""
            if p.get("days_until_deadline") is not None:
                days = p["days_until_deadline"]
                deadline_str = (
                    f" | {abs(days)}d {'overdue' if days < 0 else 'remaining'}"
                )
            lines.append(
                f"- {health_icon} **{p['name']}** ({p['status']})"
                f"{deadline_str}"
            )

        if self.recommendations:
            lines += ["", "### Recommendations"]
            for rec in self.recommendations:
                lines.append(f"- {rec}")

        return "\n".join(lines)


# ---------------------------------------------------------------------------
# FinancialTracker
# ---------------------------------------------------------------------------


class FinancialTracker:
    """In-memory financial and project tracking tool for the Business Agent.

    Tracks income/expense transactions and business projects, computes
    financial metrics, identifies trends, and generates multi-format reports.

    Args:
        namespace: Memory namespace (for future persistence integration).
        currency_symbol: Symbol prepended to monetary values in reports.
    """

    def __init__(
        self,
        namespace: str = "business",
        currency_symbol: str = "$",
    ) -> None:
        self.namespace = namespace
        self.currency_symbol = currency_symbol
        self._transactions: list[Transaction] = []
        self._projects: dict[str, ProjectRecord] = {}

    # ------------------------------------------------------------------
    # Transaction operations
    # ------------------------------------------------------------------

    def record_transaction(self, transaction: Transaction) -> str:
        """Persist a financial transaction.

        Args:
            transaction: The transaction to record.

        Returns:
            The ``transaction_id`` of the stored record.
        """
        self._transactions.append(transaction)
        logger.debug(
            "finance.transaction_recorded",
            extra={
                "type": transaction.type.value,
                "amount": transaction.amount,
                "category": transaction.category,
            },
        )
        return transaction.transaction_id

    def get_transactions(
        self,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        transaction_type: TransactionType | None = None,
        category: str | None = None,
    ) -> list[Transaction]:
        """Return transactions matching the given filters.

        Args:
            since: Include only transactions on or after this UTC datetime.
            until: Include only transactions before or on this UTC datetime.
            transaction_type: Filter by :class:`TransactionType`.
            category: Case-insensitive category substring match.

        Returns:
            Sorted list of :class:`Transaction` objects (ascending by date).
        """
        results = list(self._transactions)
        if since:
            results = [t for t in results if t.date >= since]
        if until:
            results = [t for t in results if t.date <= until]
        if transaction_type:
            results = [t for t in results if t.type == transaction_type]
        if category:
            cat_lower = category.lower()
            results = [t for t in results if cat_lower in t.category.lower()]
        return sorted(results, key=lambda t: t.date)

    def calculate_revenue(
        self,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> float:
        """Sum all income transactions in the given window.

        Args:
            since: Start of the window (UTC-aware).
            until: End of the window (UTC-aware).

        Returns:
            Total revenue as a float.
        """
        txns = self.get_transactions(
            since=since, until=until, transaction_type=TransactionType.INCOME
        )
        return sum(t.amount for t in txns)

    def calculate_expenses(
        self,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> float:
        """Sum all expense transactions in the given window.

        Args:
            since: Start of the window (UTC-aware).
            until: End of the window (UTC-aware).

        Returns:
            Total expenses as a float.
        """
        txns = self.get_transactions(
            since=since, until=until, transaction_type=TransactionType.EXPENSE
        )
        return sum(t.amount for t in txns)

    def calculate_cash_flow(
        self,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> float:
        """Compute net cash flow (revenue − expenses) for the window.

        Args:
            since: Start of the window.
            until: End of the window.

        Returns:
            Net cash flow (positive = profitable).
        """
        return self.calculate_revenue(since, until) - self.calculate_expenses(
            since, until
        )

    # ------------------------------------------------------------------
    # Project operations
    # ------------------------------------------------------------------

    def add_project(self, project: ProjectRecord) -> str:
        """Register a new project for tracking.

        Args:
            project: The project to add.

        Returns:
            The ``project_id`` of the stored project.

        Raises:
            ValueError: If a project with the same ID already exists.
        """
        if project.project_id in self._projects:
            raise ValueError(
                f"Project {project.project_id!r} already exists."
            )
        self._projects[project.project_id] = project
        logger.debug(
            "finance.project_added",
            extra={"project_id": project.project_id, "name": project.name},
        )
        return project.project_id

    def get_project(self, project_id: str) -> ProjectRecord | None:
        """Retrieve a project by its ID.

        Args:
            project_id: Identifier to look up.

        Returns:
            The :class:`ProjectRecord`, or ``None`` if not found.
        """
        return self._projects.get(project_id)

    def update_project(self, project: ProjectRecord) -> bool:
        """Replace an existing project record.

        Args:
            project: Updated project.  Must carry the original ``project_id``.

        Returns:
            ``True`` if found and updated.

        Raises:
            KeyError: If ``project.project_id`` is not found.
        """
        if project.project_id not in self._projects:
            raise KeyError(f"Project {project.project_id!r} not found.")
        self._projects[project.project_id] = project
        return True

    def list_projects(
        self,
        status: ProjectStatus | None = None,
    ) -> list[ProjectRecord]:
        """Return all projects, optionally filtered by status.

        Args:
            status: Restrict to projects with this status.

        Returns:
            List of :class:`ProjectRecord` sorted by creation date (ascending).
        """
        projects = list(self._projects.values())
        if status:
            projects = [p for p in projects if p.status == status]
        return sorted(projects, key=lambda p: p.created_at)

    def complete_milestone(
        self,
        project_id: str,
        milestone_title: str,
    ) -> bool:
        """Mark a project milestone as completed.

        Args:
            project_id: Parent project identifier.
            milestone_title: Title of the milestone to complete.

        Returns:
            ``True`` if found and marked complete.

        Raises:
            KeyError: If the project is not found.
        """
        project = self._projects.get(project_id)
        if project is None:
            raise KeyError(f"Project {project_id!r} not found.")

        for milestone in project.milestones:
            if milestone.title == milestone_title:
                milestone.completed = True
                milestone.completed_at = datetime.now(timezone.utc)
                logger.debug(
                    "finance.milestone_completed",
                    extra={
                        "project_id": project_id,
                        "milestone": milestone_title,
                    },
                )
                return True
        return False

    # ------------------------------------------------------------------
    # Report generation
    # ------------------------------------------------------------------

    def generate_financial_report(
        self,
        months: int = 1,
        *,
        fmt: ReportFormat = ReportFormat.MARKDOWN,
    ) -> FinancialReport:
        """Generate a financial report for the past *months* months.

        Args:
            months: Number of months to include in the report.
            fmt: Output format (stored as metadata; rendering is done by
                calling ``to_markdown()`` / ``to_csv()`` / ``to_dict()``).

        Returns:
            :class:`FinancialReport` populated with aggregated metrics.
        """
        now = datetime.now(timezone.utc)
        since = now - timedelta(days=months * 30)
        period_label = self._period_label(since, now, months)

        income_txns = self.get_transactions(
            since=since, transaction_type=TransactionType.INCOME
        )
        expense_txns = self.get_transactions(
            since=since, transaction_type=TransactionType.EXPENSE
        )

        total_income = sum(t.amount for t in income_txns)
        total_expenses = sum(t.amount for t in expense_txns)

        income_by_cat: dict[str, float] = {}
        for t in income_txns:
            income_by_cat[t.category] = income_by_cat.get(t.category, 0.0) + t.amount

        expense_by_cat: dict[str, float] = {}
        for t in expense_txns:
            expense_by_cat[t.category] = expense_by_cat.get(t.category, 0.0) + t.amount

        all_txns = sorted(income_txns + expense_txns, key=lambda t: t.date)

        report = FinancialReport(
            period_label=period_label,
            period_months=months,
            total_income=total_income,
            total_expenses=total_expenses,
            income_by_category=income_by_cat,
            expense_by_category=expense_by_cat,
            transactions=[t.to_dict() for t in all_txns],
        )
        logger.debug(
            "finance.report_generated",
            extra={
                "months": months,
                "income": total_income,
                "expenses": total_expenses,
                "format": fmt.value,
            },
        )
        return report

    def generate_project_status_report(self) -> ProjectStatusReport:
        """Generate a project health and status report for all active projects.

        Returns:
            :class:`ProjectStatusReport` with per-project health and
            actionable recommendations.
        """
        projects = self.list_projects()
        project_dicts = [p.to_dict() for p in projects]

        # Build summary counts
        health_counts = {h.value: 0 for h in ProjectHealth}
        status_counts = {s.value: 0 for s in ProjectStatus}
        for project in projects:
            health_counts[project.compute_health().value] += 1
            status_counts[project.status.value] += 1

        summary = {
            "total": len(projects),
            "active": status_counts.get(ProjectStatus.ACTIVE.value, 0),
            "green": health_counts.get(ProjectHealth.GREEN.value, 0),
            "yellow": health_counts.get(ProjectHealth.YELLOW.value, 0),
            "red": health_counts.get(ProjectHealth.RED.value, 0),
        }

        recommendations = self._generate_recommendations(projects)

        report = ProjectStatusReport(
            projects=project_dicts,
            summary=summary,
            recommendations=recommendations,
        )
        logger.debug(
            "finance.project_report_generated",
            extra={"total_projects": len(projects), **summary},
        )
        return report

    def analyze_trends(
        self,
        months: int = 3,
    ) -> dict[str, Any]:
        """Analyse income and expense trends over the past *months* months.

        Computes month-over-month growth rates and identifies the fastest
        growing / shrinking categories.

        Args:
            months: Number of months to analyse.

        Returns:
            Dictionary with keys ``"monthly_income"``, ``"monthly_expenses"``,
            ``"income_trend"``, ``"expense_trend"``, and ``"top_categories"``.
        """
        now = datetime.now(timezone.utc)
        monthly_income: list[float] = []
        monthly_expenses: list[float] = []

        for i in range(months, 0, -1):
            m_start = now - timedelta(days=i * 30)
            m_end = now - timedelta(days=(i - 1) * 30)
            monthly_income.append(self.calculate_revenue(m_start, m_end))
            monthly_expenses.append(self.calculate_expenses(m_start, m_end))

        def growth_rate(values: list[float]) -> float:
            if len(values) < 2 or values[0] == 0:
                return 0.0
            return (values[-1] - values[0]) / values[0] * 100

        all_income_txns = self.get_transactions(
            since=now - timedelta(days=months * 30),
            transaction_type=TransactionType.INCOME,
        )
        top_income_cats = self._top_categories(all_income_txns, n=3)

        return {
            "monthly_income": [round(v, 2) for v in monthly_income],
            "monthly_expenses": [round(v, 2) for v in monthly_expenses],
            "income_trend_pct": round(growth_rate(monthly_income), 1),
            "expense_trend_pct": round(growth_rate(monthly_expenses), 1),
            "top_income_categories": top_income_cats,
            "insights": self._generate_insights(monthly_income, monthly_expenses),
        }

    def export_report(
        self,
        report: FinancialReport,
        fmt: ReportFormat,
    ) -> str:
        """Render a financial report in the requested format.

        Args:
            report: The :class:`FinancialReport` to render.
            fmt: Desired output format.

        Returns:
            String representation of the report in the requested format.

        Raises:
            ValueError: If *fmt* is not supported.
        """
        if fmt == ReportFormat.MARKDOWN:
            return report.to_markdown()
        if fmt == ReportFormat.JSON:
            return json.dumps(report.to_dict(), indent=2)
        if fmt == ReportFormat.CSV:
            return report.to_csv()
        raise ValueError(f"Unsupported report format: {fmt!r}")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _period_label(since: datetime, until: datetime, months: int) -> str:
        """Build a human-readable period label."""
        if months == 1:
            return since.strftime("%B %Y")
        return f"{since.strftime('%b %Y')} – {until.strftime('%b %Y')}"

    @staticmethod
    def _top_categories(transactions: list[Transaction], n: int = 3) -> list[dict[str, Any]]:
        """Return the top *n* categories by total amount, descending."""
        category_totals: dict[str, float] = {}
        for t in transactions:
            category_totals[t.category] = category_totals.get(t.category, 0.0) + t.amount
        sorted_cats = sorted(category_totals.items(), key=lambda x: x[1], reverse=True)
        return [
            {"category": cat, "total": round(amount, 2)}
            for cat, amount in sorted_cats[:n]
        ]

    @staticmethod
    def _generate_recommendations(projects: list[ProjectRecord]) -> list[str]:
        """Build actionable recommendation strings based on project health.

        Args:
            projects: All tracked projects.

        Returns:
            List of human-readable recommendation strings.
        """
        recs: list[str] = []
        for project in projects:
            health = project.compute_health()
            days = project.days_until_deadline

            if health == ProjectHealth.RED:
                if days is not None and days < 0:
                    recs.append(
                        f"URGENT: '{project.name}' is {abs(days)} day(s) overdue."
                    )
                elif project.budget_utilisation > 1.10:
                    recs.append(
                        f"URGENT: '{project.name}' has exceeded budget by "
                        f"{(project.budget_utilisation - 1) * 100:.0f}%."
                    )
            elif health == ProjectHealth.YELLOW:
                if days is not None and days <= 7:
                    recs.append(
                        f"ATTENTION: '{project.name}' deadline in {days} day(s)."
                    )
                elif project.budget_utilisation > 0.90:
                    recs.append(
                        f"ATTENTION: '{project.name}' at "
                        f"{project.budget_utilisation * 100:.0f}% of budget."
                    )
        return recs

    @staticmethod
    def _generate_insights(
        monthly_income: list[float],
        monthly_expenses: list[float],
    ) -> list[str]:
        """Generate natural-language insights from trend data.

        Args:
            monthly_income: Monthly income values (oldest to newest).
            monthly_expenses: Monthly expense values (oldest to newest).

        Returns:
            List of insight strings.
        """
        insights: list[str] = []
        if len(monthly_income) < 2:
            return insights

        if monthly_income[-1] > monthly_income[-2]:
            insights.append("Revenue increased compared to the previous month.")
        elif monthly_income[-1] < monthly_income[-2]:
            insights.append("Revenue declined compared to the previous month.")

        if monthly_expenses[-1] > monthly_expenses[-2] * 1.10:
            insights.append(
                "Expenses grew more than 10% month-over-month — review cost categories."
            )

        # Check if any month had negative cash flow
        for i, (inc, exp) in enumerate(zip(monthly_income, monthly_expenses)):
            if exp > inc:
                insights.append(
                    f"Negative cash flow detected in month {i + 1} of the analysis window."
                )
                break

        return insights

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"FinancialTracker("
            f"transactions={len(self._transactions)}, "
            f"projects={len(self._projects)})"
        )
