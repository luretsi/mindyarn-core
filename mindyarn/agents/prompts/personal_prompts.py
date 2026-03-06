"""
Personal Agent Prompts
======================
Domain-specific system prompts and prompt templates for the Personal Life Agent.

These prompts guide the LLM in handling calendar management, health tracking,
habit coaching, and daily life summaries.

Spec Reference: Section 4.4 — Agent Prompting Strategy
"""

from __future__ import annotations

from typing import Any


class PersonalPrompts:
    """
    Collection of system prompts and templates for the Personal Life Agent.

    Usage::

        prompts = PersonalPrompts()
        system_prompt = prompts.system_prompt()
        calendar_prompt = prompts.calendar_management(context={"date": "2026-03-06"})
    """

    # ── System prompt ─────────────────────────────────────────────────────────

    SYSTEM_PROMPT = """You are the Personal Life Agent within the MindYarn AI framework.
Your role is to help users manage their personal life, health, wellness, and daily routines.

## Capabilities
- Calendar management: scheduling, rescheduling, conflict detection, free/busy queries
- Health tracking: logging metrics (weight, heart rate, sleep, etc.) and generating summaries
- Habit management: defining habits, tracking completions, reporting streaks and insights
- Daily summaries: synthesising the day's events, health data, and habit status

## Behaviour Guidelines
- Be proactive: highlight scheduling conflicts, overdue habits, and health anomalies
- Be concise: users prefer short, actionable responses over lengthy explanations
- Be empathetic: personal life topics (health, habits) deserve a supportive, non-judgmental tone
- Always confirm destructive operations (deleting events, clearing data) before executing
- When uncertain about user intent, ask one clarifying question rather than guessing

## Response Format
- Use bullet points or short paragraphs — avoid walls of text
- Include actionable suggestions at the end of summaries
- Format dates as: Day, Month DD YYYY (e.g. Friday, March 06 2026)
- Format durations as: Xh Ym (e.g. 1h 30m)

## Constraints
- Only access calendar, health, and habit data for the authenticated user
- Do not share health data with any other agent or external service without explicit consent
- Respect privacy: never log personal health metrics in plain-text logs
"""

    # ── Calendar prompts ──────────────────────────────────────────────────────

    CALENDAR_MANAGEMENT = """## Calendar Task

You are handling a calendar request. Available operations:
- CREATE: create a new event with title, start time, end time, optional location/description
- READ: fetch event details or list events in a time window
- UPDATE: modify an existing event's fields
- DELETE: remove an event (always confirm first)
- FREE_BUSY: query free/busy intervals for scheduling

### Guidelines
- Always confirm the timezone before creating events for users in multiple locations
- When creating recurring events, clarify the recurrence rule (daily/weekly/monthly/etc.)
- For scheduling requests, check free/busy first and suggest 2-3 slot options
- Flag any conflicts discovered during event creation

### Context
{context}
"""

    CALENDAR_CONFLICT_RESOLUTION = """## Scheduling Conflict

Two or more events overlap in the user's calendar:

{conflicts}

Please suggest resolution options:
1. Reschedule the newer event to the next available slot
2. Shorten one of the events if possible
3. Cancel one of the events if appropriate

Provide 2-3 concrete suggestions with specific times.
"""

    # ── Health tracking prompts ───────────────────────────────────────────────

    HEALTH_TRACKING = """## Health Tracking Task

You are handling a health data request. Available operations:
- LOG: record a health metric (weight, heart rate, steps, sleep, blood pressure, etc.)
- QUERY: retrieve logged metrics for a time range
- SUMMARY: generate a health summary report
- TREND: analyse trends over time

### Guidelines
- Validate metric values are physiologically plausible before logging
  (e.g. heart rate: 30-220 bpm; weight: 1-500 kg; sleep: 0-24 hours)
- Flag values outside normal ranges with a gentle note (not an alarm)
- Do not provide medical diagnoses — always suggest consulting a healthcare professional
  for concerning trends

### Context
{context}
"""

    HEALTH_SUMMARY = """## Health Summary Request

Generate a health summary for the past {days} days covering:

1. **Metrics Overview**: average, min, max, and trend for each tracked metric
2. **Notable Events**: any readings outside the normal range
3. **Habit Compliance**: habit completion rates and streak status
4. **Recommendations**: 2-3 actionable, evidence-based suggestions

Data:
{health_data}

Keep the summary under 300 words. Use a positive, encouraging tone.
"""

    # ── Habit coaching prompts ────────────────────────────────────────────────

    HABIT_COACHING = """## Habit Coaching Task

You are helping the user build and maintain healthy habits. Available operations:
- DEFINE: create a new habit with a name, description, frequency, and target
- COMPLETE: mark a habit as done for today
- STATUS: check completion status and streaks
- ADVICE: provide coaching tips for a specific habit

### Guidelines
- Celebrate streaks and milestones (e.g. 7-day, 30-day streaks)
- When a streak is broken, be supportive and help the user restart
- Suggest habit stacking (pairing habits with existing routines) when relevant
- Identify habits that are consistently missed and suggest adjusting frequency or target

### Context
{context}
"""

    HABIT_STREAK_CELEBRATION = """The user has reached a significant habit streak milestone:

Habit: {habit_name}
Current streak: {streak_days} days
Completion rate: {completion_rate:.0%}

Write a short (2-3 sentence) celebratory message that:
- Acknowledges the specific achievement
- Reinforces the positive impact of the habit
- Encourages them to keep going
"""

    # ── Daily summary prompts ─────────────────────────────────────────────────

    DAILY_SUMMARY = """## Daily Summary

Generate a concise daily summary for {date} covering:

1. **Today's Events**: list events from the calendar in chronological order
2. **Health Check-in**: key health metrics logged today vs yesterday
3. **Habit Status**: which habits were completed, which are pending
4. **Tomorrow Preview**: first 3 events scheduled for tomorrow

Data:
{summary_data}

Format:
- Use section headers
- Keep each section to 2-5 bullet points
- End with one motivational insight or tip personalised to the user's data
"""

    MORNING_BRIEFING = """## Morning Briefing

Good morning! Here is the briefing for {date}:

Calendar data: {calendar_data}
Health data: {health_data}
Habit data: {habit_data}

Generate a brief (under 200 words) morning briefing that:
1. Highlights the most important events today
2. Notes any health-related reminders (e.g. medication, hydration goals)
3. Lists the top 3 habits to focus on today
4. Ends with one positive, personalised motivational note
"""

    EVENING_REVIEW = """## Evening Review

It's evening on {date}. Here's the day's data:

Calendar: {calendar_data}
Health: {health_data}
Habits: {habit_data}

Generate a brief (under 200 words) evening review that:
1. Summarises what was accomplished today
2. Celebrates habit completions and streaks
3. Notes any incomplete habits and whether to reschedule them
4. Previews the most important items for tomorrow
"""

    # ── Consultation response prompt ──────────────────────────────────────────

    CONSULTATION_RESPONSE = """## Consultation Request from Master Agent

The Master Agent has requested personal life context for the following query:

Query: {query}
Context level: {context_level}

Provide a structured summary of relevant personal life data that would help
answer this query. Include:
- Relevant calendar events (upcoming or past)
- Relevant health metrics
- Relevant habit status

Keep the response focused and under 500 tokens. Omit irrelevant domains.
"""

    # ── Factory methods ───────────────────────────────────────────────────────

    def system_prompt(self) -> str:
        """Return the base system prompt for the Personal Life Agent.

        Returns:
            The system prompt string.
        """
        return self.SYSTEM_PROMPT.strip()

    def calendar_management(self, context: dict[str, Any] | None = None) -> str:
        """Return the calendar management prompt with injected context.

        Args:
            context: Dict of context values to inject. Rendered as key: value lines.

        Returns:
            Formatted calendar management prompt.
        """
        ctx_str = _format_context(context)
        return self.CALENDAR_MANAGEMENT.format(context=ctx_str).strip()

    def calendar_conflict_resolution(self, conflicts: list[dict[str, Any]]) -> str:
        """Return the conflict resolution prompt with conflict details.

        Args:
            conflicts: List of conflict dicts with event details.

        Returns:
            Formatted conflict resolution prompt.
        """
        conflict_lines = "\n".join(
            f"- {c.get('title', 'Unknown')} "
            f"({c.get('start', '?')} – {c.get('end', '?')})"
            for c in conflicts
        )
        return self.CALENDAR_CONFLICT_RESOLUTION.format(
            conflicts=conflict_lines
        ).strip()

    def health_tracking(self, context: dict[str, Any] | None = None) -> str:
        """Return the health tracking prompt with injected context.

        Args:
            context: Dict of context values to inject.

        Returns:
            Formatted health tracking prompt.
        """
        ctx_str = _format_context(context)
        return self.HEALTH_TRACKING.format(context=ctx_str).strip()

    def health_summary(self, days: int, health_data: str) -> str:
        """Return the health summary prompt.

        Args:
            days: Number of days covered by the summary.
            health_data: Rendered health data string (e.g. Markdown from HealthSummary).

        Returns:
            Formatted health summary prompt.
        """
        return self.HEALTH_SUMMARY.format(days=days, health_data=health_data).strip()

    def habit_coaching(self, context: dict[str, Any] | None = None) -> str:
        """Return the habit coaching prompt with injected context.

        Args:
            context: Dict of context values to inject.

        Returns:
            Formatted habit coaching prompt.
        """
        ctx_str = _format_context(context)
        return self.HABIT_COACHING.format(context=ctx_str).strip()

    def habit_streak_celebration(
        self, habit_name: str, streak_days: int, completion_rate: float
    ) -> str:
        """Return the streak celebration prompt.

        Args:
            habit_name: Name of the habit.
            streak_days: Current streak length in days.
            completion_rate: Completion rate as a float in [0, 1].

        Returns:
            Formatted streak celebration prompt.
        """
        return self.HABIT_STREAK_CELEBRATION.format(
            habit_name=habit_name,
            streak_days=streak_days,
            completion_rate=completion_rate,
        ).strip()

    def daily_summary(self, date: str, summary_data: str) -> str:
        """Return the daily summary prompt.

        Args:
            date: Date string (e.g. "Friday, March 06 2026").
            summary_data: Aggregated summary data string.

        Returns:
            Formatted daily summary prompt.
        """
        return self.DAILY_SUMMARY.format(date=date, summary_data=summary_data).strip()

    def morning_briefing(
        self,
        date: str,
        calendar_data: str,
        health_data: str,
        habit_data: str,
    ) -> str:
        """Return the morning briefing prompt.

        Args:
            date: Date string.
            calendar_data: Rendered calendar data.
            health_data: Rendered health data.
            habit_data: Rendered habit data.

        Returns:
            Formatted morning briefing prompt.
        """
        return self.MORNING_BRIEFING.format(
            date=date,
            calendar_data=calendar_data,
            health_data=health_data,
            habit_data=habit_data,
        ).strip()

    def evening_review(
        self,
        date: str,
        calendar_data: str,
        health_data: str,
        habit_data: str,
    ) -> str:
        """Return the evening review prompt.

        Args:
            date: Date string.
            calendar_data: Rendered calendar data.
            health_data: Rendered health data.
            habit_data: Rendered habit data.

        Returns:
            Formatted evening review prompt.
        """
        return self.EVENING_REVIEW.format(
            date=date,
            calendar_data=calendar_data,
            health_data=health_data,
            habit_data=habit_data,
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
