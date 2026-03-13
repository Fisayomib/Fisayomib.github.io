"""
Financial mathematics utilities.

These functions are used by the Risk Management System for precise
position sizing and pip calculations.
"""

import math
from decimal import ROUND_DOWN, Decimal
from typing import Optional

from utils.logger import get_logger

log = get_logger(__name__)


def calculate_pip_distance(
    price_a: float,
    price_b: float,
    pip_size: float,
) -> float:
    """
    Calculate the distance between two prices in pips.

    Args:
        price_a: First price.
        price_b: Second price.
        pip_size: Size of one pip (e.g. 0.0001 for EURUSD, 0.01 for Gold).

    Returns:
        Absolute distance in pips.
    """
    return abs(price_a - price_b) / pip_size


def calculate_lot_size(
    account_equity: float,
    risk_pct: float,
    sl_pips: float,
    pip_value_per_lot: float,
    min_lot: float,
    max_lot: float,
    lot_step: float,
) -> Optional[float]:
    """
    Calculate the appropriate lot size for a trade.

    Formula:
        risk_amount = account_equity * (risk_pct / 100)
        lot_size = risk_amount / (sl_pips * pip_value_per_lot)

    Args:
        account_equity: Current account balance/equity in USD.
        risk_pct: Percentage of equity to risk (e.g. 1.0 for 1%).
        sl_pips: Stop loss distance in pips.
        pip_value_per_lot: USD value of 1 pip per standard lot.
        min_lot: Minimum allowed lot size for the symbol.
        max_lot: Maximum allowed lot size for the symbol.
        lot_step: Lot size increment (e.g. 0.01).

    Returns:
        Calculated lot size rounded to the nearest valid step,
        or None if the calculation is invalid (e.g. SL = 0).
    """
    if sl_pips <= 0:
        log.error("calculate_lot_size_invalid_sl", sl_pips=sl_pips)
        return None
    if pip_value_per_lot <= 0:
        log.error("calculate_lot_size_invalid_pip_value", pip_value_per_lot=pip_value_per_lot)
        return None
    if account_equity <= 0:
        log.error("calculate_lot_size_invalid_equity", account_equity=account_equity)
        return None

    risk_amount = account_equity * (risk_pct / 100.0)
    raw_lot_size = risk_amount / (sl_pips * pip_value_per_lot)

    # Round DOWN to nearest valid step (never risk more than intended)
    lot_size = round_to_step(raw_lot_size, lot_step, round_down=True)

    # Clamp within broker limits
    lot_size = max(min_lot, min(lot_size, max_lot))

    if lot_size < min_lot:
        log.warning(
            "lot_size_below_minimum",
            calculated=raw_lot_size,
            minimum=min_lot,
            risk_pct=risk_pct,
            sl_pips=sl_pips,
        )
        return None

    return lot_size


def calculate_risk_reward(
    entry: float,
    stop_loss: float,
    take_profit: float,
) -> Optional[float]:
    """
    Calculate the risk-reward ratio of a trade.

    Args:
        entry: Entry price.
        stop_loss: Stop loss price.
        take_profit: Take profit price.

    Returns:
        RR ratio as a float (e.g. 2.0 for 1:2), or None if invalid.
    """
    risk = abs(entry - stop_loss)
    reward = abs(take_profit - entry)

    if risk == 0:
        return None

    return reward / risk


def round_to_step(value: float, step: float, round_down: bool = False) -> float:
    """
    Round a value to the nearest valid step increment.

    Args:
        value: The value to round.
        step: The step size (e.g. 0.01 for lot steps).
        round_down: If True, always round down (conservative for lot sizing).

    Returns:
        Value rounded to the nearest step.
    """
    if step <= 0:
        return value

    # Use Decimal for precision
    d_value = Decimal(str(value))
    d_step = Decimal(str(step))

    if round_down:
        result = (d_value / d_step).to_integral_value(rounding=ROUND_DOWN) * d_step
    else:
        result = (d_value / d_step).to_integral_value() * d_step

    # Determine decimal places from step
    step_str = str(step)
    if "." in step_str:
        decimals = len(step_str.split(".")[1])
    else:
        decimals = 0

    return round(float(result), decimals)


def pips_to_price(pips: float, pip_size: float) -> float:
    """Convert pip distance to price distance."""
    return pips * pip_size


def price_to_pips(price_distance: float, pip_size: float) -> float:
    """Convert price distance to pip distance."""
    return price_distance / pip_size


def calculate_take_profit(
    entry: float,
    stop_loss: float,
    rr_ratio: float,
    is_long: bool,
) -> float:
    """
    Calculate take profit price given an RR ratio.

    Args:
        entry: Entry price.
        stop_loss: Stop loss price.
        rr_ratio: Target risk-reward ratio (e.g. 2.0 for 1:2).
        is_long: True for a long (buy) trade, False for short (sell).

    Returns:
        Take profit price.
    """
    risk = abs(entry - stop_loss)
    reward = risk * rr_ratio

    if is_long:
        return entry + reward
    else:
        return entry - reward


def calculate_unrealised_pnl(
    entry_price: float,
    current_price: float,
    lot_size: float,
    pip_value_per_lot: float,
    pip_size: float,
    is_long: bool,
) -> float:
    """
    Calculate the unrealised P&L in USD for an open position.

    Args:
        entry_price: Trade entry price.
        current_price: Current market price.
        lot_size: Trade lot size.
        pip_value_per_lot: USD value of 1 pip per standard lot.
        pip_size: Size of one pip for the symbol.
        is_long: True for long, False for short.

    Returns:
        Unrealised P&L in USD (positive = profit, negative = loss).
    """
    price_diff = (current_price - entry_price) if is_long else (entry_price - current_price)
    pips = price_diff / pip_size
    return pips * pip_value_per_lot * lot_size


def percentage_change(old_value: float, new_value: float) -> float:
    """Calculate percentage change between two values."""
    if old_value == 0:
        return 0.0
    return ((new_value - old_value) / abs(old_value)) * 100.0
