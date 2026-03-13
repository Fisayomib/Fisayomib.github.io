"""
Unit tests for time_utils — session detection and market hours.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from datetime import datetime, timezone

import pytest

from utils.time_utils import (
    get_active_sessions,
    get_current_session,
    get_session_score,
    is_market_open,
    timeframe_to_seconds,
)


class TestTimeframeToSeconds:
    def test_m1(self):  assert timeframe_to_seconds("M1")  == 60
    def test_m5(self):  assert timeframe_to_seconds("M5")  == 300
    def test_m15(self): assert timeframe_to_seconds("M15") == 900
    def test_h1(self):  assert timeframe_to_seconds("H1")  == 3600
    def test_h4(self):  assert timeframe_to_seconds("H4")  == 14400

    def test_invalid_timeframe_raises(self):
        with pytest.raises(ValueError):
            timeframe_to_seconds("X99")


class TestMarketOpen:
    def _dt(self, weekday_offset: int, hour: int, minute: int = 0) -> datetime:
        """Create a UTC datetime. weekday_offset: 0=Monday, 4=Friday, 6=Sunday."""
        # Start from a known Monday
        base = datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc)  # Monday
        from datetime import timedelta
        return base + timedelta(days=weekday_offset, hours=hour, minutes=minute)

    def test_monday_noon_is_open(self):
        assert is_market_open(dt=self._dt(0, 12)) is True

    def test_wednesday_noon_is_open(self):
        assert is_market_open(dt=self._dt(2, 12)) is True

    def test_friday_before_22_is_open(self):
        assert is_market_open(dt=self._dt(4, 21, 59)) is True

    def test_friday_after_22_is_closed(self):
        assert is_market_open(dt=self._dt(4, 22)) is False

    def test_saturday_is_closed(self):
        assert is_market_open(dt=self._dt(5, 12)) is False

    def test_sunday_before_22_is_closed(self):
        assert is_market_open(dt=self._dt(6, 10)) is False

    def test_sunday_after_22_is_open(self):
        assert is_market_open(dt=self._dt(6, 22)) is True


class TestSessionDetection:
    def _utc(self, hour: int, minute: int = 0) -> datetime:
        return datetime(2024, 1, 3, hour, minute, tzinfo=timezone.utc)  # Wednesday

    def test_london_session(self):
        sessions = get_active_sessions(self._utc(10))
        assert "london" in sessions

    def test_new_york_session(self):
        sessions = get_active_sessions(self._utc(15))
        assert "new_york" in sessions

    def test_london_ny_overlap(self):
        session = get_current_session(self._utc(14))
        assert session == "london_ny_overlap"

    def test_tokyo_session(self):
        sessions = get_active_sessions(self._utc(3))
        assert "tokyo" in sessions

    def test_off_hours(self):
        session = get_current_session(self._utc(23))
        assert session == "off_hours"


class TestSessionScore:
    def _utc(self, hour: int) -> datetime:
        return datetime(2024, 1, 3, hour, 0, tzinfo=timezone.utc)

    def test_overlap_highest_score(self):
        score = get_session_score(self._utc(14))   # London/NY overlap
        assert score == 100

    def test_london_high_score(self):
        score = get_session_score(self._utc(9))    # London only
        assert score >= 70

    def test_off_hours_zero(self):
        score = get_session_score(self._utc(23))   # Off hours
        assert score == 0
