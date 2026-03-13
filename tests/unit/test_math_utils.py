"""
Unit tests for math_utils — position sizing and financial calculations.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pytest

from utils.math_utils import (
    calculate_lot_size,
    calculate_pip_distance,
    calculate_risk_reward,
    calculate_take_profit,
    calculate_unrealised_pnl,
    round_to_step,
)


class TestCalculatePipDistance:
    def test_eurusd_pip_distance(self):
        pips = calculate_pip_distance(1.0900, 1.0850, pip_size=0.0001)
        assert abs(pips - 50.0) < 0.001

    def test_gold_pip_distance(self):
        pips = calculate_pip_distance(2010.0, 1990.0, pip_size=0.01)
        assert abs(pips - 2000.0) < 0.001

    def test_distance_is_always_positive(self):
        pips = calculate_pip_distance(1.0850, 1.0900, pip_size=0.0001)
        assert pips > 0


class TestCalculateLotSize:
    def test_standard_calculation(self):
        """
        Account: $10,000, Risk: 1%, SL: 20 pips
        Expected: $10,000 * 0.01 / (20 * $10) = $100 / $200 = 0.50 lots
        """
        lot = calculate_lot_size(
            account_equity=10_000.0,
            risk_pct=1.0,
            sl_pips=20.0,
            pip_value_per_lot=10.0,
            min_lot=0.01,
            max_lot=100.0,
            lot_step=0.01,
        )
        assert lot == pytest.approx(0.50, abs=0.01)

    def test_zero_sl_returns_none(self):
        lot = calculate_lot_size(10_000, 1.0, 0.0, 10.0, 0.01, 100.0, 0.01)
        assert lot is None

    def test_result_clipped_to_max(self):
        lot = calculate_lot_size(
            account_equity=10_000_000.0,   # Very large account
            risk_pct=2.0,
            sl_pips=1.0,
            pip_value_per_lot=10.0,
            min_lot=0.01,
            max_lot=100.0,
            lot_step=0.01,
        )
        assert lot <= 100.0

    def test_result_rounds_down_to_step(self):
        """Lot size must be rounded DOWN to avoid risking more than intended."""
        lot = calculate_lot_size(
            account_equity=10_000.0,
            risk_pct=1.0,
            sl_pips=33.0,   # Produces a fractional lot
            pip_value_per_lot=10.0,
            min_lot=0.01,
            max_lot=100.0,
            lot_step=0.01,
        )
        # 10000 * 0.01 / (33 * 10) = 100 / 330 = 0.303... → rounds DOWN to 0.30
        assert lot == pytest.approx(0.30, abs=0.001)

    def test_negative_equity_returns_none(self):
        lot = calculate_lot_size(-10_000, 1.0, 20.0, 10.0, 0.01, 100.0, 0.01)
        assert lot is None


class TestCalculateRiskReward:
    def test_1r2_ratio(self):
        rr = calculate_risk_reward(entry=1.0850, stop_loss=1.0820, take_profit=1.0910)
        assert abs(rr - 2.0) < 0.001

    def test_1r3_ratio(self):
        rr = calculate_risk_reward(entry=1.0850, stop_loss=1.0820, take_profit=1.0940)
        assert abs(rr - 3.0) < 0.001

    def test_zero_risk_returns_none(self):
        rr = calculate_risk_reward(entry=1.0850, stop_loss=1.0850, take_profit=1.0900)
        assert rr is None

    def test_short_trade_rr(self):
        rr = calculate_risk_reward(entry=1.0900, stop_loss=1.0930, take_profit=1.0840)
        assert abs(rr - 2.0) < 0.001


class TestRoundToStep:
    def test_round_to_lot_step(self):
        assert round_to_step(0.333, 0.01) == pytest.approx(0.33, abs=0.001)

    def test_round_down(self):
        assert round_to_step(0.339, 0.01, round_down=True) == pytest.approx(0.33, abs=0.001)

    def test_exact_multiple_unchanged(self):
        assert round_to_step(0.50, 0.01) == pytest.approx(0.50, abs=0.001)

    def test_zero_step_returns_value(self):
        assert round_to_step(0.333, 0) == pytest.approx(0.333)


class TestCalculateTakeProfit:
    def test_long_take_profit(self):
        tp = calculate_take_profit(entry=1.0850, stop_loss=1.0820, rr_ratio=2.0, is_long=True)
        expected = 1.0850 + (1.0850 - 1.0820) * 2.0
        assert abs(tp - expected) < 0.00001

    def test_short_take_profit(self):
        tp = calculate_take_profit(entry=1.0900, stop_loss=1.0930, rr_ratio=2.0, is_long=False)
        expected = 1.0900 - (1.0930 - 1.0900) * 2.0
        assert abs(tp - expected) < 0.00001
