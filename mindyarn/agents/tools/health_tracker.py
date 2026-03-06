"""agents.tools.health_tracker – Health metric tracking stub for the Personal Life Agent.

Tracks health metrics (weight, sleep, exercise, nutrition, and custom metrics)
and generates periodic summaries.  All data lives in-memory (Phase 1.2 stub);
the interface is designed to be backed by a persistent store in later phases.

Data model
----------
``HealthMetric``
    A single timestamped measurement of a named metric.

``HabitEntry``
    A completed-habit record for a given day.

``HabitDefinition``
    The schema for a tracked habit (name, target frequency, streak data).

``HealthSummary``
    A generated aggregated summary over a time window.

Example usage::

    from agents.tools.health_tracker import HealthTracker

    tracker = HealthTracker()
    tracker.log_metric("weight_kg", 75.2)
    tracker.log_metric("sleep_hours", 7.5)
    tracker.log_metric("steps", 8500)

    tracker.define_habit("Morning run", frequency="DAILY", target_streak=30)
    tracker.complete_habit("Morning run")

    summary = tracker.generate_summary(days=7)
    print(summary.to_markdown())
"""

from __future__ import annotations

import logging
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class MetricUnit(str, Enum):
    """SI / common units for health metrics.

    Attributes:
        KG: Kilograms.
        LBS: Pounds.
        HOURS: Hours (sleep, active time).
        MINUTES: Minutes (workout duration).
        STEPS: Step count.
        KCAL: Kilocalories.
        BPM: Beats per minute (heart rate).
        MMHG: Millimetres of mercury (blood pressure).
        PERCENT: Percentage (body fat, oxygen saturation).
        COUNT: Dimensionless count.
        CUSTOM: Caller-defined unit string.
    """

    KG = "kg"
    LBS = "lbs"
    HOURS = "hours"
    MINUTES = "minutes"
    STEPS = "steps"
    KCAL = "kcal"
    BPM = "bpm"
    MMHG = "mmHg"
    PERCENT = "percent"
    COUNT = "count"
    CUSTOM = "custom"


class HabitFrequency(str, Enum):
    """How often a habit is expected to be completed.

    Attributes:
        DAILY: Once per day.
        WEEKDAYS: Monday through Friday.
        WEEKLY: Once per week.
        CUSTOM: User-defined schedule.
    """

    DAILY = "daily"
    WEEKDAYS = "weekdays"
    WEEKLY = "weekly"
    CUSTOM = "custom"


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class HealthMetric:
    """A single health measurement.

    Args:
        name: Metric identifier (e.g. ``"weight_kg"``, ``"sleep_hours"``).
        value: Numeric measurement value.
        unit: Measurement unit.
        timestamp: UTC-aware timestamp; defaults to now.
        notes: Optional free-text notes.
        metadata: Arbitrary extra fields.
    """

    name: str
    value: float
    unit: MetricUnit = MetricUnit.COUNT
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    notes: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "value": self.value,
            "unit": self.unit.value,
            "timestamp": self.timestamp.isoformat(),
            "notes": self.notes,
            "metadata": self.metadata,
        }


@dataclass
class HabitDefinition:
    """Schema for a tracked habit.

    Args:
        name: Habit identifier / display name.
        frequency: How often the habit should be completed.
        target_streak: Target consecutive-completion streak.
        description: Human-readable description.
        reminder_time: Optional daily reminder time (``"HH:MM"`` local time).
        created_at: When this habit was defined.
        metadata: Arbitrary extra fields.
    """

    name: str
    frequency: HabitFrequency = HabitFrequency.DAILY
    target_streak: int = 21
    description: str = ""
    reminder_time: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "frequency": self.frequency.value,
            "target_streak": self.target_streak,
            "description": self.description,
            "reminder_time": self.reminder_time,
            "created_at": self.created_at.isoformat(),
            "metadata": self.metadata,
        }


@dataclass
class HabitEntry:
    """A record of a single habit completion.

    Args:
        habit_name: Name of the completed habit.
        completed_on: Calendar date of completion.
        timestamp: Precise UTC timestamp when it was logged.
        notes: Optional notes about this completion.
    """

    habit_name: str
    completed_on: date = field(default_factory=lambda: datetime.now(timezone.utc).date())
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "habit_name": self.habit_name,
            "completed_on": self.completed_on.isoformat(),
            "timestamp": self.timestamp.isoformat(),
            "notes": self.notes,
        }


@dataclass
class HabitStats:
    """Computed statistics for a single habit.

    Args:
        name: Habit name.
        current_streak: Consecutive completions up to today.
        longest_streak: All-time longest streak.
        total_completions: Total logged completions.
        completion_rate_pct: Completion rate as a percentage (last 30 days).
        last_completed: Date of the most recent completion, or ``None``.
        target_streak: User-defined target streak.
    """

    name: str
    current_streak: int
    longest_streak: int
    total_completions: int
    completion_rate_pct: float
    last_completed: date | None
    target_streak: int

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "current_streak": self.current_streak,
            "longest_streak": self.longest_streak,
            "total_completions": self.total_completions,
            "completion_rate_pct": round(self.completion_rate_pct, 1),
            "last_completed": (
                self.last_completed.isoformat() if self.last_completed else None
            ),
            "target_streak": self.target_streak,
            "target_reached": self.current_streak >= self.target_streak,
        }


@dataclass
class HealthSummary:
    """Aggregated health summary over a time window.

    Args:
        period_days: Length of the summary period.
        generated_at: When the summary was produced.
        metric_stats: Per-metric statistics (mean, min, max, count).
        habit_stats: Per-habit completion statistics.
        reminders: List of upcoming reminder strings.
    """

    period_days: int
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metric_stats: dict[str, dict[str, Any]] = field(default_factory=dict)
    habit_stats: list[dict[str, Any]] = field(default_factory=list)
    reminders: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "period_days": self.period_days,
            "generated_at": self.generated_at.isoformat(),
            "metric_stats": self.metric_stats,
            "habit_stats": self.habit_stats,
            "reminders": self.reminders,
        }

    def to_markdown(self) -> str:
        """Render the summary as a human-readable Markdown string.

        Returns:
            Formatted Markdown report.
        """
        lines: list[str] = [
            f"## Health Summary — Last {self.period_days} Days",
            f"*Generated: {self.generated_at.strftime('%Y-%m-%d %H:%M UTC')}*",
            "",
        ]

        if self.metric_stats:
            lines.append("### Metrics")
            for metric_name, stats in self.metric_stats.items():
                unit = stats.get("unit", "")
                lines.append(
                    f"- **{metric_name}**: "
                    f"avg {stats.get('mean', 0):.1f} {unit} "
                    f"(min {stats.get('min', 0):.1f}, "
                    f"max {stats.get('max', 0):.1f}, "
                    f"n={stats.get('count', 0)})"
                )
            lines.append("")

        if self.habit_stats:
            lines.append("### Habits")
            for h in self.habit_stats:
                streak_indicator = "🔥" if h.get("current_streak", 0) >= 7 else "○"
                lines.append(
                    f"- {streak_indicator} **{h['name']}**: "
                    f"streak {h.get('current_streak', 0)} days, "
                    f"{h.get('completion_rate_pct', 0):.0f}% rate"
                )
            lines.append("")

        if self.reminders:
            lines.append("### Reminders")
            for reminder in self.reminders:
                lines.append(f"- {reminder}")

        return "\n".join(lines)


# ---------------------------------------------------------------------------
# HealthTracker
# ---------------------------------------------------------------------------


class HealthTracker:
    """In-memory health and habit tracking tool.

    Tracks raw metric measurements and habit completions, computes streak
    and consistency statistics, and generates period summaries.

    Args:
        namespace: Memory namespace used when persisting to the Vector Store
            (injected by the agent; not used in the stub).
        reminder_threshold_days: Log a reminder if a metric has not been
            logged for more than this many days.
    """

    def __init__(
        self,
        namespace: str = "personal",
        reminder_threshold_days: int = 3,
    ) -> None:
        self.namespace = namespace
        self.reminder_threshold_days = reminder_threshold_days
        self._metrics: list[HealthMetric] = []
        self._habits: dict[str, HabitDefinition] = {}
        self._habit_entries: list[HabitEntry] = []

    # ------------------------------------------------------------------
    # Metric operations
    # ------------------------------------------------------------------

    def log_metric(
        self,
        name: str,
        value: float,
        *,
        unit: MetricUnit = MetricUnit.COUNT,
        timestamp: datetime | None = None,
        notes: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> HealthMetric:
        """Record a health metric measurement.

        Args:
            name: Metric name (e.g. ``"weight_kg"``, ``"steps"``).
            value: Measurement value.
            unit: Measurement unit.
            timestamp: UTC-aware timestamp; defaults to now.
            notes: Optional free-text annotation.
            metadata: Arbitrary key-value pairs.

        Returns:
            The stored :class:`HealthMetric`.
        """
        metric = HealthMetric(
            name=name,
            value=value,
            unit=unit,
            timestamp=timestamp or datetime.now(timezone.utc),
            notes=notes,
            metadata=metadata or {},
        )
        self._metrics.append(metric)
        logger.debug(
            "health.metric_logged",
            extra={"name": name, "value": value, "unit": unit.value},
        )
        return metric

    def get_metrics(
        self,
        name: str,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[HealthMetric]:
        """Return measurements for a named metric within an optional window.

        Args:
            name: Metric name to filter by.
            since: Include only entries on or after this UTC datetime.
            until: Include only entries before or on this UTC datetime.

        Returns:
            List of :class:`HealthMetric` sorted by timestamp ascending.
        """
        results = [m for m in self._metrics if m.name == name]
        if since:
            results = [m for m in results if m.timestamp >= since]
        if until:
            results = [m for m in results if m.timestamp <= until]
        return sorted(results, key=lambda m: m.timestamp)

    def latest_metric(self, name: str) -> HealthMetric | None:
        """Return the most recently logged measurement for *name*.

        Args:
            name: Metric name.

        Returns:
            The latest :class:`HealthMetric`, or ``None`` if none exist.
        """
        metrics = self.get_metrics(name)
        return metrics[-1] if metrics else None

    def metric_names(self) -> list[str]:
        """Return a sorted list of all tracked metric names.

        Returns:
            Alphabetically sorted list of unique metric names.
        """
        return sorted({m.name for m in self._metrics})

    # ------------------------------------------------------------------
    # Habit operations
    # ------------------------------------------------------------------

    def define_habit(
        self,
        name: str,
        *,
        frequency: HabitFrequency = HabitFrequency.DAILY,
        target_streak: int = 21,
        description: str = "",
        reminder_time: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> HabitDefinition:
        """Register a new habit for tracking.

        Args:
            name: Human-readable habit name.
            frequency: How often the habit should be performed.
            target_streak: Target number of consecutive completions.
            description: Optional longer description.
            reminder_time: Optional ``"HH:MM"`` reminder time.
            metadata: Arbitrary extra fields.

        Returns:
            The created :class:`HabitDefinition`.

        Raises:
            ValueError: If a habit with *name* already exists.
        """
        if name in self._habits:
            raise ValueError(
                f"Habit {name!r} already exists. "
                "Delete it first or use a different name."
            )
        habit = HabitDefinition(
            name=name,
            frequency=frequency,
            target_streak=target_streak,
            description=description,
            reminder_time=reminder_time,
            metadata=metadata or {},
        )
        self._habits[name] = habit
        logger.debug("health.habit_defined", extra={"name": name, "frequency": frequency.value})
        return habit

    def complete_habit(
        self,
        name: str,
        *,
        on_date: date | None = None,
        notes: str = "",
    ) -> HabitEntry:
        """Mark a habit as completed for a given date.

        Args:
            name: Name of the habit to mark complete.
            on_date: Completion date; defaults to today (UTC).
            notes: Optional notes about this completion.

        Returns:
            The created :class:`HabitEntry`.

        Raises:
            KeyError: If *name* has not been defined via :meth:`define_habit`.
        """
        if name not in self._habits:
            raise KeyError(
                f"Habit {name!r} not found. "
                "Call define_habit() before logging completions."
            )
        completion_date = on_date or datetime.now(timezone.utc).date()
        entry = HabitEntry(habit_name=name, completed_on=completion_date, notes=notes)
        self._habit_entries.append(entry)
        logger.debug(
            "health.habit_completed",
            extra={"name": name, "date": completion_date.isoformat()},
        )
        return entry

    def get_habit_stats(self, name: str) -> HabitStats:
        """Compute streak and consistency statistics for a habit.

        Args:
            name: Habit name.

        Returns:
            :class:`HabitStats` with current/longest streak and rate.

        Raises:
            KeyError: If *name* has not been defined.
        """
        if name not in self._habits:
            raise KeyError(f"Habit {name!r} not found.")

        habit = self._habits[name]
        entries = [e for e in self._habit_entries if e.habit_name == name]
        completion_dates = sorted({e.completed_on for e in entries})

        total_completions = len(entries)
        last_completed = completion_dates[-1] if completion_dates else None

        current_streak = self._calculate_current_streak(completion_dates)
        longest_streak = self._calculate_longest_streak(completion_dates)

        # 30-day completion rate
        thirty_days_ago = datetime.now(timezone.utc).date() - timedelta(days=30)
        recent_dates = {d for d in completion_dates if d >= thirty_days_ago}
        # Expected days depends on frequency
        expected_days = self._expected_completions(habit.frequency, 30)
        completion_rate = (len(recent_dates) / expected_days * 100) if expected_days else 0.0

        return HabitStats(
            name=name,
            current_streak=current_streak,
            longest_streak=longest_streak,
            total_completions=total_completions,
            completion_rate_pct=min(completion_rate, 100.0),
            last_completed=last_completed,
            target_streak=habit.target_streak,
        )

    def list_habits(self) -> list[HabitDefinition]:
        """Return all defined habits sorted by name.

        Returns:
            Alphabetically sorted list of :class:`HabitDefinition` objects.
        """
        return sorted(self._habits.values(), key=lambda h: h.name)

    # ------------------------------------------------------------------
    # Summary generation
    # ------------------------------------------------------------------

    def generate_summary(self, days: int = 7) -> HealthSummary:
        """Generate an aggregated health summary for the past *days* days.

        Args:
            days: Number of days to include in the summary window.

        Returns:
            :class:`HealthSummary` populated with per-metric statistics,
            habit stats, and overdue reminders.
        """
        since = datetime.now(timezone.utc) - timedelta(days=days)
        metric_stats: dict[str, dict[str, Any]] = {}

        for name in self.metric_names():
            window_metrics = self.get_metrics(name, since=since)
            if not window_metrics:
                continue
            values = [m.value for m in window_metrics]
            metric_stats[name] = {
                "count": len(values),
                "mean": statistics.mean(values),
                "min": min(values),
                "max": max(values),
                "latest": values[-1],
                "unit": window_metrics[-1].unit.value,
                **(
                    {"stdev": statistics.stdev(values)}
                    if len(values) > 1
                    else {}
                ),
            }

        habit_stats = [
            self.get_habit_stats(h.name).to_dict()
            for h in self.list_habits()
        ]

        reminders = self._generate_reminders()

        summary = HealthSummary(
            period_days=days,
            metric_stats=metric_stats,
            habit_stats=habit_stats,
            reminders=reminders,
        )
        logger.debug(
            "health.summary_generated",
            extra={"days": days, "metrics": len(metric_stats), "habits": len(habit_stats)},
        )
        return summary

    # ------------------------------------------------------------------
    # Reminder generation
    # ------------------------------------------------------------------

    def _generate_reminders(self) -> list[str]:
        """Build a list of actionable reminder strings.

        Returns:
            List of human-readable reminder strings.
        """
        reminders: list[str] = []
        now = datetime.now(timezone.utc)
        threshold = timedelta(days=self.reminder_threshold_days)

        # Metric reminders
        for name in self.metric_names():
            latest = self.latest_metric(name)
            if latest and (now - latest.timestamp) > threshold:
                days_ago = int((now - latest.timestamp).total_seconds() / 86400)
                reminders.append(
                    f"Log your {name}: last recorded {days_ago} day(s) ago."
                )

        # Habit reminders
        today = now.date()
        for habit in self.list_habits():
            entries_today = [
                e
                for e in self._habit_entries
                if e.habit_name == habit.name and e.completed_on == today
            ]
            if not entries_today and habit.reminder_time:
                reminders.append(
                    f"Habit reminder: '{habit.name}' not yet completed today."
                )

        return reminders

    # ------------------------------------------------------------------
    # Internal streak helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _calculate_current_streak(dates: list[date]) -> int:
        """Count consecutive days ending today (or yesterday).

        Args:
            dates: Sorted list of completion dates (ascending, deduplicated).

        Returns:
            Current streak length in days.
        """
        if not dates:
            return 0

        today = datetime.now(timezone.utc).date()
        yesterday = today - timedelta(days=1)

        # Streak must end today or yesterday to be "current"
        if dates[-1] < yesterday:
            return 0

        streak = 1
        for i in range(len(dates) - 1, 0, -1):
            if (dates[i] - dates[i - 1]).days == 1:
                streak += 1
            else:
                break
        return streak

    @staticmethod
    def _calculate_longest_streak(dates: list[date]) -> int:
        """Find the longest run of consecutive days.

        Args:
            dates: Sorted list of completion dates (ascending, deduplicated).

        Returns:
            Longest consecutive streak length in days.
        """
        if not dates:
            return 0

        longest = 1
        current = 1
        for i in range(1, len(dates)):
            if (dates[i] - dates[i - 1]).days == 1:
                current += 1
                longest = max(longest, current)
            else:
                current = 1
        return longest

    @staticmethod
    def _expected_completions(frequency: HabitFrequency, days: int) -> int:
        """Estimate expected completions for a frequency over *days* days.

        Args:
            frequency: Habit frequency.
            days: Window length in days.

        Returns:
            Approximate expected completion count.
        """
        if frequency == HabitFrequency.DAILY:
            return days
        if frequency == HabitFrequency.WEEKDAYS:
            return max(1, int(days * 5 / 7))
        if frequency == HabitFrequency.WEEKLY:
            return max(1, days // 7)
        return max(1, days // 7)  # CUSTOM defaults to weekly

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"HealthTracker("
            f"metrics={len(self._metrics)}, "
            f"habits={len(self._habits)}, "
            f"entries={len(self._habit_entries)})"
        )
