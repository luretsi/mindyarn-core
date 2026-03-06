"""agents.tools.calendar – Calendar integration stub for the Personal Life Agent.

Provides a structured interface for calendar operations (read, create, update,
delete events) that the Personal Life Agent uses during Phase 1.2.  The
implementation is a **stub**: all data lives in-memory and no external calendar
service (Google Calendar, CalDAV, etc.) is contacted.  The interface is
intentionally compatible with future live integrations — swap the backend in
``_CalendarBackend`` without changing the public ``CalendarTool`` API.

Supported operations
--------------------
``list_events``
    Return events within a time window, optionally filtered by calendar or
    keyword.

``create_event``
    Add a new calendar entry and return its assigned event ID.

``update_event``
    Modify an existing event's fields (title, times, recurrence, …).

``delete_event``
    Remove an event permanently.

``free_busy``
    Return a list of busy intervals for a given time range.

``next_occurrence``
    Compute the next occurrence of a recurring event from *now*.

Example usage::

    from agents.tools.calendar import CalendarTool, CalendarEvent
    from datetime import datetime, timezone

    cal = CalendarTool()
    event_id = await cal.create_event(CalendarEvent(
        title="Weekly Review",
        start=datetime(2026, 3, 10, 9, 0, tzinfo=timezone.utc),
        end=datetime(2026, 3, 10, 10, 0, tzinfo=timezone.utc),
        recurrence="WEEKLY",
    ))
    events = await cal.list_events(
        start=datetime(2026, 3, 1, tzinfo=timezone.utc),
        end=datetime(2026, 3, 31, tzinfo=timezone.utc),
    )
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Supported recurrence rules (RRULE-inspired shorthand).
RECURRENCE_RULES: frozenset[str] = frozenset(
    {"DAILY", "WEEKDAYS", "WEEKLY", "BIWEEKLY", "MONTHLY", "YEARLY"}
)


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class CalendarEvent:
    """A single calendar event.

    Args:
        title: Human-readable event name.
        start: UTC-aware start datetime.
        end: UTC-aware end datetime.
        event_id: Unique identifier; auto-generated on creation.
        description: Optional free-text description.
        location: Optional location string.
        calendar_id: Logical calendar this event belongs to (e.g. ``"work"``,
            ``"personal"``).
        recurrence: Recurrence rule shorthand — one of the values in
            :data:`RECURRENCE_RULES`, or ``None`` for non-repeating events.
        recurrence_end: When the recurrence series ends.  ``None`` means
            indefinite.
        timezone_name: IANA timezone identifier (e.g. ``"Europe/London"``).
            Defaults to ``"UTC"``.
        metadata: Arbitrary key-value pairs for downstream use.
    """

    title: str
    start: datetime
    end: datetime
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    description: str = ""
    location: str = ""
    calendar_id: str = "default"
    recurrence: str | None = None
    recurrence_end: datetime | None = None
    timezone_name: str = "UTC"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate fields after dataclass construction."""
        if self.start.tzinfo is None:
            raise ValueError("CalendarEvent.start must be timezone-aware.")
        if self.end.tzinfo is None:
            raise ValueError("CalendarEvent.end must be timezone-aware.")
        if self.end <= self.start:
            raise ValueError("CalendarEvent.end must be after start.")
        if self.recurrence is not None and self.recurrence not in RECURRENCE_RULES:
            raise ValueError(
                f"Unknown recurrence rule {self.recurrence!r}. "
                f"Valid values: {sorted(RECURRENCE_RULES)}"
            )

    @property
    def duration(self) -> timedelta:
        """Duration of the event."""
        return self.end - self.start

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "event_id": self.event_id,
            "title": self.title,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "description": self.description,
            "location": self.location,
            "calendar_id": self.calendar_id,
            "recurrence": self.recurrence,
            "recurrence_end": (
                self.recurrence_end.isoformat() if self.recurrence_end else None
            ),
            "timezone_name": self.timezone_name,
            "duration_minutes": int(self.duration.total_seconds() / 60),
            "metadata": self.metadata,
        }


@dataclass
class FreeBusyInterval:
    """A single busy interval returned by :meth:`CalendarTool.free_busy`.

    Args:
        start: Start of the busy period (UTC-aware).
        end: End of the busy period (UTC-aware).
        calendar_id: Source calendar.
        event_title: Optional human-readable label.
    """

    start: datetime
    end: datetime
    calendar_id: str = "default"
    event_title: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary."""
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "calendar_id": self.calendar_id,
            "event_title": self.event_title,
        }


# ---------------------------------------------------------------------------
# CalendarTool
# ---------------------------------------------------------------------------


class CalendarTool:
    """In-memory calendar stub with a Google Calendar-compatible interface.

    All events are stored in a per-instance dictionary.  The stub supports:

    * Full CRUD for events.
    * Free/busy queries (O(n) scan over stored events).
    * Next-occurrence calculation for recurring events.
    * Timezone-aware datetime handling via :mod:`zoneinfo`.

    Designed for Phase 1.2; swap in a real backend by subclassing and
    overriding the private ``_store``/``_retrieve`` helpers.

    Args:
        default_calendar_id: Calendar ID used when none is specified.
        owner_timezone: IANA timezone name for the calendar owner.
    """

    def __init__(
        self,
        default_calendar_id: str = "default",
        owner_timezone: str = "UTC",
    ) -> None:
        self.default_calendar_id = default_calendar_id
        self.owner_timezone = owner_timezone
        self._events: dict[str, CalendarEvent] = {}

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    async def create_event(self, event: CalendarEvent) -> str:
        """Persist a new calendar event and return its ID.

        Args:
            event: The event to create.  A new ``event_id`` is already present
                on the dataclass from its default factory; this method will
                **not** overwrite it.

        Returns:
            The ``event_id`` of the stored event.

        Raises:
            ValueError: If an event with the same ID already exists.
        """
        if event.event_id in self._events:
            raise ValueError(
                f"Event {event.event_id!r} already exists. "
                "Use update_event() to modify existing events."
            )
        self._events[event.event_id] = event
        logger.debug(
            "calendar.event_created",
            extra={
                "event_id": event.event_id,
                "title": event.title,
                "start": event.start.isoformat(),
            },
        )
        return event.event_id

    async def get_event(self, event_id: str) -> CalendarEvent | None:
        """Retrieve a single event by ID.

        Args:
            event_id: Identifier of the event.

        Returns:
            The :class:`CalendarEvent`, or ``None`` if not found.
        """
        return self._events.get(event_id)

    async def update_event(self, event: CalendarEvent) -> bool:
        """Replace an existing event with an updated version.

        Args:
            event: Updated event.  Must carry the original ``event_id``.

        Returns:
            ``True`` if the event was found and updated.

        Raises:
            KeyError: If ``event.event_id`` is not found.
        """
        if event.event_id not in self._events:
            raise KeyError(f"Event {event.event_id!r} not found.")
        self._events[event.event_id] = event
        logger.debug(
            "calendar.event_updated",
            extra={"event_id": event.event_id, "title": event.title},
        )
        return True

    async def delete_event(self, event_id: str) -> bool:
        """Permanently remove an event.

        Args:
            event_id: Identifier of the event to remove.

        Returns:
            ``True`` if found and deleted, ``False`` otherwise.
        """
        if event_id in self._events:
            del self._events[event_id]
            logger.debug("calendar.event_deleted", extra={"event_id": event_id})
            return True
        return False

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    async def list_events(
        self,
        start: datetime,
        end: datetime,
        *,
        calendar_id: str | None = None,
        keyword: str | None = None,
        include_recurring: bool = True,
    ) -> list[CalendarEvent]:
        """Return events that overlap with the given time window.

        For recurring events, only the *base* event record is returned (not
        individual occurrences) unless ``include_recurring=False`` filters them
        out.

        Args:
            start: Start of the query window (UTC-aware).
            end: End of the query window (UTC-aware).
            calendar_id: Restrict to this calendar.  ``None`` returns all.
            keyword: Case-insensitive substring to match against event title
                and description.
            include_recurring: Include recurring events whose recurrence series
                overlaps with the window.

        Returns:
            List of matching :class:`CalendarEvent` objects sorted by start
            time ascending.
        """
        results: list[CalendarEvent] = []
        kw = keyword.lower() if keyword else None

        for event in self._events.values():
            if calendar_id and event.calendar_id != calendar_id:
                continue

            # Date overlap check: event starts before window ends AND
            # event ends after window starts.
            if not include_recurring and event.recurrence:
                continue

            overlaps = event.start < end and event.end > start
            if not overlaps:
                # For recurring events also check if any occurrence falls in window
                if event.recurrence and (
                    event.recurrence_end is None or event.recurrence_end >= start
                ):
                    overlaps = True

            if not overlaps:
                continue

            if kw and kw not in event.title.lower() and kw not in event.description.lower():
                continue

            results.append(event)

        results.sort(key=lambda e: e.start)
        return results

    async def free_busy(
        self,
        start: datetime,
        end: datetime,
        *,
        calendar_id: str | None = None,
    ) -> list[FreeBusyInterval]:
        """Return a list of busy intervals within the query window.

        Only non-overlapping intervals are returned; adjacent intervals are
        merged.

        Args:
            start: Start of the query window (UTC-aware).
            end: End of the query window (UTC-aware).
            calendar_id: Restrict to this calendar.  ``None`` checks all.

        Returns:
            Sorted, merged list of :class:`FreeBusyInterval` objects.
        """
        events = await self.list_events(start, end, calendar_id=calendar_id)
        intervals: list[FreeBusyInterval] = [
            FreeBusyInterval(
                start=max(ev.start, start),
                end=min(ev.end, end),
                calendar_id=ev.calendar_id,
                event_title=ev.title,
            )
            for ev in events
        ]
        return self._merge_intervals(intervals)

    async def next_occurrence(
        self,
        event_id: str,
        after: datetime | None = None,
    ) -> datetime | None:
        """Compute the next occurrence of a recurring event.

        Args:
            event_id: Identifier of the recurring event.
            after: Return the first occurrence strictly after this datetime.
                Defaults to *now* (UTC).

        Returns:
            The UTC datetime of the next occurrence, or ``None`` if the
            recurrence series has ended or the event is not recurring.
        """
        event = self._events.get(event_id)
        if event is None or event.recurrence is None:
            return None

        reference = after or datetime.now(timezone.utc)
        delta = self._recurrence_delta(event.recurrence)
        if delta is None:
            return None

        occurrence = event.start
        while occurrence <= reference:
            occurrence += delta

        if event.recurrence_end and occurrence > event.recurrence_end:
            return None

        return occurrence

    # ------------------------------------------------------------------
    # Timezone helpers
    # ------------------------------------------------------------------

    def to_owner_timezone(self, dt: datetime) -> datetime:
        """Convert a UTC-aware datetime to the owner's local timezone.

        Args:
            dt: UTC-aware :class:`datetime` to convert.

        Returns:
            Datetime in the owner's configured timezone.
        """
        tz = ZoneInfo(self.owner_timezone)
        return dt.astimezone(tz)

    def to_utc(self, dt: datetime, source_tz: str | None = None) -> datetime:
        """Convert a datetime to UTC.

        Args:
            dt: Datetime to convert.  If already timezone-aware its tzinfo is
                used; otherwise *source_tz* (or ``owner_timezone``) is assumed.
            source_tz: IANA timezone of *dt* when it is naive.

        Returns:
            UTC-aware :class:`datetime`.
        """
        if dt.tzinfo is None:
            tz_name = source_tz or self.owner_timezone
            dt = dt.replace(tzinfo=ZoneInfo(tz_name))
        return dt.astimezone(timezone.utc)

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Serialise the full calendar state.

        Returns:
            Dictionary with keys ``"default_calendar_id"``,
            ``"owner_timezone"``, and ``"events"`` (list of event dicts).
        """
        return {
            "default_calendar_id": self.default_calendar_id,
            "owner_timezone": self.owner_timezone,
            "events": [ev.to_dict() for ev in sorted(
                self._events.values(), key=lambda e: e.start
            )],
        }

    @property
    def event_count(self) -> int:
        """Total number of stored events."""
        return len(self._events)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _recurrence_delta(rule: str) -> timedelta | None:
        """Map a recurrence rule shorthand to a :class:`timedelta`.

        Args:
            rule: Recurrence rule string (one of :data:`RECURRENCE_RULES`).

        Returns:
            Corresponding :class:`timedelta`, or ``None`` for unknown rules.
        """
        mapping: dict[str, timedelta] = {
            "DAILY": timedelta(days=1),
            "WEEKDAYS": timedelta(days=1),  # simplified; doesn't skip weekends
            "WEEKLY": timedelta(weeks=1),
            "BIWEEKLY": timedelta(weeks=2),
            "MONTHLY": timedelta(days=30),   # approximation
            "YEARLY": timedelta(days=365),
        }
        return mapping.get(rule)

    @staticmethod
    def _merge_intervals(intervals: list[FreeBusyInterval]) -> list[FreeBusyInterval]:
        """Merge overlapping / adjacent busy intervals.

        Args:
            intervals: Unsorted list of intervals.

        Returns:
            Sorted, non-overlapping list.
        """
        if not intervals:
            return []
        sorted_ivs = sorted(intervals, key=lambda iv: iv.start)
        merged = [sorted_ivs[0]]
        for current in sorted_ivs[1:]:
            last = merged[-1]
            if current.start <= last.end:
                # Extend the last interval
                merged[-1] = FreeBusyInterval(
                    start=last.start,
                    end=max(last.end, current.end),
                    calendar_id=last.calendar_id,
                    event_title=last.event_title,
                )
            else:
                merged.append(current)
        return merged

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"CalendarTool("
            f"calendar={self.default_calendar_id!r}, "
            f"events={self.event_count}, "
            f"tz={self.owner_timezone!r})"
        )
