"""
Unit tests for DataValidator.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from datetime import datetime, timezone, timedelta

import pytest

from core.data.data_validator import DataValidator
from core.models import SymbolConfig
from tests.fixtures.sample_candles import (
    make_candle,
    make_candle_sequence,
    INVALID_CANDLE_HIGH_BELOW_CLOSE,
    INVALID_CANDLE_NEGATIVE_PRICE,
    INVALID_CANDLE_ZERO_PRICE,
)


# ── Test fixture ─────────────────────────────────────────────────────

EURUSD_CFG = SymbolConfig(
    name="EURUSD",
    display_name="EUR/USD",
    pip_size=0.0001,
    pip_value_per_lot=10.0,
    min_lot=0.01,
    max_lot=100.0,
    lot_step=0.01,
    avg_spread_pips=1.2,
    max_spread_pips=4.0,
)


def make_validator() -> DataValidator:
    return DataValidator(
        symbol_configs={"EURUSD": EURUSD_CFG},
        max_price_deviation_pct=5.0,
    )


# ── Tests ─────────────────────────────────────────────────────────────

class TestPriceSanity:
    def test_valid_candle_passes(self):
        validator = make_validator()
        result = validator.validate_candle(make_candle())
        assert result.is_valid

    def test_zero_open_fails(self):
        validator = make_validator()
        result = validator.validate_candle(INVALID_CANDLE_ZERO_PRICE)
        assert not result.is_valid

    def test_negative_price_fails(self):
        validator = make_validator()
        result = validator.validate_candle(INVALID_CANDLE_NEGATIVE_PRICE)
        assert not result.is_valid


class TestOHLCRelationship:
    def test_high_below_close_fails(self):
        validator = make_validator()
        # high=1.0855 < close=1.0870
        result = validator.validate_candle(INVALID_CANDLE_HIGH_BELOW_CLOSE)
        assert not result.is_valid
        assert "high" in result.reason.lower()

    def test_low_above_open_fails(self):
        validator = make_validator()
        bad = make_candle(open=1.0850, low=1.0860, high=1.0870, close=1.0865)
        result = validator.validate_candle(bad)
        assert not result.is_valid

    def test_high_equals_low_passes(self):
        """Doji candle with zero range should still pass validation."""
        validator = make_validator()
        doji = make_candle(open=1.0850, high=1.0850, low=1.0850, close=1.0850)
        result = validator.validate_candle(doji)
        assert result.is_valid


class TestPriceDeviation:
    def test_no_deviation_check_on_first_candle(self):
        """First candle has no previous to compare against — always passes deviation."""
        validator = make_validator()
        # Even a "strange" price should pass as first candle
        strange = make_candle(close=100.0, open=100.0, high=101.0, low=99.0)
        result = validator.validate_candle(strange)
        assert result.is_valid

    def test_small_deviation_passes(self):
        validator = make_validator()
        c1 = make_candle(close=1.0850)
        validator.validate_candle(c1)  # set baseline

        c2_ts = datetime(2024, 1, 15, 10, 15, 0, tzinfo=timezone.utc)
        c2 = make_candle(close=1.0900, timestamp=c2_ts)  # ~0.46% deviation
        result = validator.validate_candle(c2)
        assert result.is_valid

    def test_large_deviation_fails(self):
        validator = make_validator()
        c1 = make_candle(close=1.0850)
        validator.validate_candle(c1)  # set baseline

        c2_ts = datetime(2024, 1, 15, 10, 15, 0, tzinfo=timezone.utc)
        # 10% deviation from 1.0850 → 1.1935 — well above 5% threshold
        c2 = make_candle(close=1.1935, open=1.1900, high=1.1950, low=1.1890, timestamp=c2_ts)
        result = validator.validate_candle(c2)
        assert not result.is_valid
        assert "deviation" in result.reason.lower()


class TestSpreadValidation:
    def test_normal_spread_passes(self):
        validator = make_validator()
        result = validator.validate_spread("EURUSD", current_spread_pips=1.5)
        assert result.is_valid

    def test_excessive_spread_fails(self):
        validator = make_validator()
        result = validator.validate_spread("EURUSD", current_spread_pips=10.0)
        assert not result.is_valid
        assert "spread" in result.reason.lower()

    def test_unknown_symbol_fails(self):
        validator = make_validator()
        result = validator.validate_spread("UNKNOWN", current_spread_pips=1.0)
        assert not result.is_valid

    def test_spread_at_exact_max_passes(self):
        validator = make_validator()
        # max_spread_pips for EURUSD = 4.0
        result = validator.validate_spread("EURUSD", current_spread_pips=4.0)
        # Should pass (equal to max, not exceeding)
        assert result.is_valid


class TestGapDetection:
    def test_no_gap_in_sequence(self):
        validator = make_validator()
        candles = make_candle_sequence(count=5, interval_minutes=15)
        for c in candles:
            result = validator.validate_candle(c)
            assert result.is_valid

    def test_gap_detected(self):
        validator = make_validator()
        c1 = make_candle(timestamp=datetime(2024, 1, 15, 10, 0, tzinfo=timezone.utc))
        validator.validate_candle(c1)

        # Skip 5 candles (75 minutes gap for M15)
        c2 = make_candle(
            timestamp=datetime(2024, 1, 15, 11, 15, tzinfo=timezone.utc),
            open=1.0855, high=1.0865, low=1.0850, close=1.0860,
        )
        result = validator.validate_candle(c2)
        # Gap is a warning, candle itself still validates (gap check returns warning)
        # The validate_candle method treats gaps as warnings (still stores the candle)
        assert result.is_valid  # Gap warning logged but candle accepted
