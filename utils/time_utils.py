"""
Time and session utilities for the trading agent.

Market session detection is critical for:
  - Filtering low-quality trades during off-hours
  - Scoring session quality in the confluence scorer
  - Correctly interpreting market closure status
"""

from datetime import datetime, time, timezone
from typing import Optional

from utils.logger import get_logger

log = get_logger(__name__)

# ── Session definitions (all times in UTC) ────────────────────────────

SESSION_SCHEDULE: dict[str, tuple[time, time]] = {
    "sydney":   (time(21, 0), time(6, 0)),    # wraps midnight
    "tokyo":    (time(0, 0),  time(9, 0)),
    "london":   (time(8, 0),  time(17, 0)),
    "new_york": (time(13, 0), time(22, 0)),
}

# Sessions considered high-quality for trading
HIGH_QUALITY_SESSIONS = {"london", "new_york"}

# Timeframe string to seconds mapping
TIMEFRAME_SECONDS: dict[str, int] = {
    "M1":  60,
    "M5":  300,
    "M15": 900,
    "H1":  3600,
    "H4":  14400,
    "D1":  86400,
    "W1":  604800,
}


def utc_now() -> datetime:
    """Return current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


def timeframe_to_seconds(timeframe: str) -> int:
    """
    Convert a timeframe string to its duration in seconds.

    Args:
        timeframe: e.g. "M1", "M5", "H1", "H4"

    Returns:
        Duration in seconds.

    Raises:
        ValueError: If timeframe is not recognised.
    """
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError(
            f"Unknown timeframe '{timeframe}'. "
            f"Valid options: {list(TIMEFRAME_SECONDS.keys())}"
        )
    return TIMEFRAME_SECONDS[timeframe]


def _is_in_session(current_time: time, open_time: time, close_time: time) -> bool:
    """
    Check if current_time falls within a session window.
    Handles sessions that wrap across midnight (e.g. Sydney).
    """
    if open_time < close_time:
        return open_time <= current_time < close_time
    else:
        # Session wraps midnight
        return current_time >= open_time or current_time < close_time


def get_active_sessions(dt: Optional[datetime] = None) -> list[str]:
    """
    Return list of currently active trading sessions.

    Args:
        dt: UTC datetime to check. Defaults to now.

    Returns:
        List of session names (may be multiple during overlaps).
    """
    if dt is None:
        dt = utc_now()
    current_time = dt.time()

    active = [
        name
        for name, (open_t, close_t) in SESSION_SCHEDULE.items()
        if _is_in_session(current_time, open_t, close_t)
    ]
    return active


def get_current_session(dt: Optional[datetime] = None) -> str:
    """
    Return the dominant session name, or 'off_hours' if no session is active.
    Priority: london_ny_overlap > london > new_york > tokyo > sydney > off_hours
    """
    active = get_active_sessions(dt)
    if not active:
        return "off_hours"

    # Check for high-value overlaps first
    if "london" in active and "new_york" in active:
        return "london_ny_overlap"
    if "tokyo" in active and "london" in active:
        return "tokyo_london_overlap"

    # Priority order for single sessions
    for priority_session in ["london", "new_york", "tokyo", "sydney"]:
        if priority_session in active:
            return priority_session

    return active[0]


def is_market_open(symbol: str = "EURUSD", dt: Optional[datetime] = None) -> bool:
    """
    Determine if the forex market is open for a given symbol.

    Forex is closed from Friday 22:00 UTC to Sunday 22:00 UTC.
    Some brokers extend or restrict this — this is a conservative check.

    Args:
        symbol: Trading symbol (future: add CME hours for Gold).
        dt: UTC datetime to check. Defaults to now.

    Returns:
        True if market is considered open.
    """
    if dt is None:
        dt = utc_now()

    weekday = dt.weekday()  # 0=Monday, 6=Sunday
    current_time = dt.time()

    # Market closed: Friday after 22:00 UTC
    if weekday == 4 and current_time >= time(22, 0):
        return False

    # Market closed: All of Saturday
    if weekday == 5:
        return False

    # Market closed: Sunday before 22:00 UTC
    if weekday == 6 and current_time < time(22, 0):
        return False

    return True


def is_high_quality_session(dt: Optional[datetime] = None) -> bool:
    """Return True if current time is in a high-quality trading session."""
    session = get_current_session(dt)
    return session in {
        "london_ny_overlap",
        "london_open",
        "london",
        "new_york",
        "new_york_open",
    }


def get_session_score(dt: Optional[datetime] = None) -> int:
    """
    Return a quality score (0-100) for the current session.
    Used by the confluence scorer.
    """
    session = get_current_session(dt)
    scores = {
        "london_ny_overlap":    100,
        "london":               75,
        "new_york":             70,
        "tokyo_london_overlap": 60,
        "tokyo":                40,
        "sydney":               30,
        "off_hours":            0,
    }
    return scores.get(session, 0)


def candle_expected_close_time(open_time: datetime, timeframe: str) -> datetime:
    """
    Calculate when a candle with the given open time should close.

    Args:
        open_time: UTC open time of the candle.
        timeframe: Timeframe string, e.g. "M15".

    Returns:
        Expected close datetime in UTC.
    """
    from datetime import timedelta
    seconds = timeframe_to_seconds(timeframe)
    return open_time + timedelta(seconds=seconds)


def seconds_until_candle_close(open_time: datetime, timeframe: str) -> float:
    """
    Return seconds remaining until the current candle closes.
    Returns 0 if the candle has already closed.
    """
    close_time = candle_expected_close_time(open_time, timeframe)
    now = utc_now()
    if now >= close_time:
        return 0.0
    return (close_time - now).total_seconds()
