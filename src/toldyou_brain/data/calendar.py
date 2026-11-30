"""Official NYSE (``XNYS``) session calendar wrapper."""

from datetime import UTC, date, datetime, timedelta
from functools import lru_cache

import exchange_calendars as xcals  # type: ignore[import-untyped]


@lru_cache(maxsize=1)
def _xnys() -> xcals.ExchangeCalendar:
    return xcals.get_calendar("XNYS")


def is_nyse_session(day: date) -> bool:
    """True when ``day`` is a regular or half-day NYSE trading session."""
    return bool(_xnys().is_session(day.isoformat()))


def nyse_sessions(start: date, end: date) -> tuple[date, ...]:
    """All official NYSE trading sessions in ``[start, end]`` inclusive."""
    if end < start:
        return ()
    sessions = _xnys().sessions_in_range(start.isoformat(), end.isoformat())
    return tuple(ts.date() for ts in sessions)


def next_nyse_session(after: date) -> date:
    """Strictly next NYSE trading session after ``after`` (skips weekends and US holidays)."""
    probe = after + timedelta(days=1)
    # Longest NYSE closure window is <= 10 calendar days; scan 15 days through the calendar.
    upcoming = nyse_sessions(probe, probe + timedelta(days=15))
    if not upcoming:  # pragma: no cover - defensive fallback outside calendar bounds
        while probe.weekday() >= 5:
            probe += timedelta(days=1)
        return probe
    return upcoming[0]


def decision_timestamps_utc(decision_session: date) -> tuple[datetime, datetime]:
    """Deterministic ``(created_at, valid_until)`` UTC timestamps for ``decision_session``.

    ``created_at`` is 21:30 UTC on ``decision_session`` (after regular NYSE close).
    ``valid_until`` is 21:00 UTC on ``next_nyse_session(decision_session)`` so Friday or
    pre-holiday decisions remain valid through the next actual NYSE session's open/close.
    """
    created_at = datetime(
        decision_session.year, decision_session.month, decision_session.day, 21, 30, tzinfo=UTC
    )
    nxt = next_nyse_session(decision_session)
    valid_until = datetime(nxt.year, nxt.month, nxt.day, 21, 0, tzinfo=UTC)
    return created_at, valid_until
