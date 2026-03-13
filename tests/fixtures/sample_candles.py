"""
Sample candle data for unit tests.
All timestamps are UTC-aware.
"""

from datetime import datetime, timezone, timedelta

from core.models import Candle


def make_candle(
    symbol: str = "EURUSD",
    timeframe: str = "M15",
    timestamp: datetime = None,
    open: float = 1.0850,
    high: float = 1.0870,
    low: float = 1.0840,
    close: float = 1.0860,
    volume: float = 1000.0,
    spread: float = 1.2,
) -> Candle:
    if timestamp is None:
        timestamp = datetime(2024, 1, 15, 10, 0, 0, tzinfo=timezone.utc)
    return Candle(
        symbol=symbol,
        timeframe=timeframe,
        timestamp=timestamp,
        open=open,
        high=high,
        low=low,
        close=close,
        volume=volume,
        spread=spread,
    )


def make_candle_sequence(
    symbol: str = "EURUSD",
    timeframe: str = "M15",
    count: int = 10,
    base_price: float = 1.0850,
    interval_minutes: int = 15,
) -> list[Candle]:
    """Generate a sequence of valid consecutive candles."""
    start = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
    candles = []
    price = base_price

    for i in range(count):
        ts = start + timedelta(minutes=interval_minutes * i)
        candles.append(Candle(
            symbol=symbol,
            timeframe=timeframe,
            timestamp=ts,
            open=price,
            high=price + 0.0010,
            low=price - 0.0005,
            close=price + 0.0005,
            volume=float(1000 + i * 10),
        ))
        price += 0.0002   # Slight upward drift

    return candles


# Pre-built fixtures
EURUSD_M15_BULLISH = make_candle(close=1.0870, open=1.0845, high=1.0875, low=1.0840)
EURUSD_M15_BEARISH = make_candle(close=1.0820, open=1.0850, high=1.0855, low=1.0815)

INVALID_CANDLE_HIGH_BELOW_CLOSE = make_candle(high=1.0855, close=1.0870)  # high < close
INVALID_CANDLE_NEGATIVE_PRICE   = make_candle(open=-1.0, high=1.0, low=-1.5, close=0.5)
INVALID_CANDLE_ZERO_PRICE       = make_candle(open=0.0, high=0.0, low=0.0, close=0.0)
