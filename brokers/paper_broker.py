"""
Paper trading broker — simulates a real broker without real money.

Data sources (in priority order):
  1. CSV files in data/historical/ (MT5 export format)
  2. yfinance API (free, good for initial testing)
  3. Synthetic random-walk data (unit tests only)

The paper broker tracks simulated positions, applies spreads and
slippage, and calculates P&L — giving realistic feedback on strategy
performance without financial risk.

CSV filename convention: EURUSD_M15.csv, GBPUSD_H1.csv, XAUUSD_M5.csv
MT5 CSV format: DATE,TIME,OPEN,HIGH,LOW,CLOSE,TICKVOL,VOL,SPREAD
"""

import asyncio
import os
import random
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

from brokers.base_broker import (
    AccountInfo,
    BaseBroker,
    BrokerDataError,
    OpenPosition,
    OrderRequest,
    OrderResult,
)
from core.models import Candle, Tick
from utils.logger import get_logger
from utils.time_utils import utc_now

log = get_logger(__name__)

# yfinance symbol mapping for forex
_YFINANCE_SYMBOLS: dict[str, str] = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "XAUUSD": "GC=F",      # Gold futures
    "USDJPY": "USDJPY=X",
    "AUDUSD": "AUDUSD=X",
}

# yfinance interval mapping
_YFINANCE_INTERVALS: dict[str, str] = {
    "M1":  "1m",
    "M5":  "5m",
    "M15": "15m",
    "H1":  "1h",
    "H4":  "4h",
    "D1":  "1d",
}

# yfinance period to fetch (max available per interval)
_YFINANCE_PERIODS: dict[str, str] = {
    "M1":  "7d",
    "M5":  "60d",
    "M15": "60d",
    "H1":  "730d",
    "H4":  "730d",
    "D1":  "5y",
}


class PaperBroker(BaseBroker):
    """
    Simulated paper trading broker.
    Provides realistic data and position simulation without real capital.
    """

    def __init__(
        self,
        starting_balance: float = 10_000.0,
        data_source: str = "yfinance",   # yfinance | csv | synthetic
        csv_directory: str = "data/historical",
        simulated_spread_multiplier: float = 1.2,
        simulated_slippage_pips: float = 0.5,
    ) -> None:
        self._starting_balance = starting_balance
        self._balance = starting_balance
        self._data_source = data_source
        self._csv_dir = Path(csv_directory)
        self._spread_multiplier = simulated_spread_multiplier
        self._slippage_pips = simulated_slippage_pips
        self._connected = False

        # Simulated positions: ticket -> OpenPosition
        self._positions: dict[int, OpenPosition] = {}
        self._next_ticket = 1000

        # Candle cache: (symbol, timeframe) -> list[Candle]
        self._candle_cache: dict[tuple, list[Candle]] = {}

        # Default spreads in pips (used when real data unavailable)
        self._default_spreads: dict[str, float] = {
            "EURUSD": 1.2,
            "GBPUSD": 1.5,
            "XAUUSD": 25.0,
        }

    def get_broker_name(self) -> str:
        return f"PaperBroker({self._data_source})"

    def is_connected(self) -> bool:
        return self._connected

    # ── Connection ────────────────────────────────────────────────────

    async def connect(self) -> bool:
        self._connected = True
        log.info(
            "paper_broker_connected",
            starting_balance=self._starting_balance,
            data_source=self._data_source,
        )
        return True

    async def disconnect(self) -> None:
        self._connected = False
        log.info("paper_broker_disconnected", final_balance=self._balance)

    # ── Account ───────────────────────────────────────────────────────

    async def get_account_info(self) -> AccountInfo:
        unrealised_pnl = sum(p.unrealised_pnl for p in self._positions.values())
        equity = self._balance + unrealised_pnl

        return AccountInfo(
            balance=self._balance,
            equity=equity,
            margin=0.0,       # Simplified: no margin tracking in paper mode
            free_margin=equity,
            margin_level=None,
            currency="USD",
            leverage=100,
        )

    # ── Market Data ───────────────────────────────────────────────────

    async def get_candles(
        self,
        symbol: str,
        timeframe: str,
        count: int = 500,
        from_date: Optional[datetime] = None,
    ) -> list[Candle]:
        cache_key = (symbol, timeframe)

        # Return from cache if already loaded
        if cache_key in self._candle_cache:
            cached = self._candle_cache[cache_key]
            return cached[-count:] if len(cached) > count else cached

        # Load data from configured source
        candles = []
        if self._data_source == "csv":
            candles = await self._load_from_csv(symbol, timeframe, count)
        elif self._data_source == "yfinance":
            candles = await self._load_from_yfinance(symbol, timeframe, count)
        elif self._data_source == "synthetic":
            candles = self._generate_synthetic(symbol, timeframe, count)
        else:
            raise BrokerDataError(f"Unknown data source: {self._data_source}")

        if not candles:
            log.warning(
                "paper_broker_no_data",
                symbol=symbol,
                timeframe=timeframe,
                source=self._data_source,
                fallback="synthetic",
            )
            candles = self._generate_synthetic(symbol, timeframe, count)

        self._candle_cache[cache_key] = candles
        log.info(
            "paper_broker_candles_loaded",
            symbol=symbol,
            timeframe=timeframe,
            count=len(candles),
            source=self._data_source,
        )
        return candles[-count:]

    async def _load_from_csv(self, symbol: str, timeframe: str, count: int) -> list[Candle]:
        """Load candles from an MT5-exported CSV file."""
        filename = self._csv_dir / f"{symbol}_{timeframe}.csv"
        if not filename.exists():
            log.warning("csv_not_found", path=str(filename))
            return []

        try:
            # MT5 export format: <DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<TICKVOL>,<VOL>,<SPREAD>
            df = pd.read_csv(filename, header=0)
            df.columns = [c.strip("<>").lower() for c in df.columns]

            if "date" in df.columns and "time" in df.columns:
                df["timestamp"] = pd.to_datetime(
                    df["date"].astype(str) + " " + df["time"].astype(str),
                    format="%Y.%m.%d %H:%M",
                    utc=True,
                )
            else:
                df["timestamp"] = pd.to_datetime(df.iloc[:, 0], utc=True)

            candles = [
                Candle(
                    symbol=symbol,
                    timeframe=timeframe,
                    timestamp=row["timestamp"].to_pydatetime(),
                    open=float(row.get("open", 0)),
                    high=float(row.get("high", 0)),
                    low=float(row.get("low", 0)),
                    close=float(row.get("close", 0)),
                    volume=float(row.get("tickvol", row.get("vol", 0))),
                    spread=float(row.get("spread", 0)),
                )
                for _, row in df.tail(count).iterrows()
            ]
            return candles
        except Exception as e:
            log.error("csv_load_error", file=str(filename), error=str(e))
            return []

    async def _load_from_yfinance(self, symbol: str, timeframe: str, count: int) -> list[Candle]:
        """Fetch candles from Yahoo Finance."""
        try:
            import yfinance as yf
        except ImportError:
            log.warning("yfinance_not_installed", msg="pip install yfinance")
            return []

        yf_symbol = _YFINANCE_SYMBOLS.get(symbol)
        if not yf_symbol:
            log.warning("yfinance_symbol_not_mapped", symbol=symbol)
            return []

        interval = _YFINANCE_INTERVALS.get(timeframe)
        period = _YFINANCE_PERIODS.get(timeframe, "60d")

        if not interval:
            log.warning("yfinance_interval_not_mapped", timeframe=timeframe)
            return []

        try:
            loop = asyncio.get_event_loop()
            df = await loop.run_in_executor(
                None,
                lambda: yf.download(
                    yf_symbol,
                    period=period,
                    interval=interval,
                    progress=False,
                    auto_adjust=True,
                )
            )

            if df.empty:
                return []

            df = df.tail(count)
            candles = []
            for ts, row in df.iterrows():
                # Handle timezone-aware timestamps
                if hasattr(ts, "tzinfo") and ts.tzinfo is not None:
                    dt = ts.to_pydatetime()
                else:
                    dt = ts.to_pydatetime().replace(tzinfo=timezone.utc)

                candles.append(Candle(
                    symbol=symbol,
                    timeframe=timeframe,
                    timestamp=dt,
                    open=float(row["Open"]),
                    high=float(row["High"]),
                    low=float(row["Low"]),
                    close=float(row["Close"]),
                    volume=float(row.get("Volume", 0)),
                ))
            return candles
        except Exception as e:
            log.error("yfinance_fetch_error", symbol=symbol, timeframe=timeframe, error=str(e))
            return []

    def _generate_synthetic(self, symbol: str, timeframe: str, count: int) -> list[Candle]:
        """
        Generate synthetic OHLCV data using a random walk.
        Useful for unit testing the pipeline without real data.
        """
        base_prices = {"EURUSD": 1.0850, "GBPUSD": 1.2700, "XAUUSD": 2000.0}
        base_price = base_prices.get(symbol, 1.0)
        volatility = {"EURUSD": 0.0003, "GBPUSD": 0.0004, "XAUUSD": 2.0}.get(symbol, 0.0003)

        from utils.time_utils import timeframe_to_seconds
        interval_seconds = timeframe_to_seconds(timeframe)
        now = utc_now()
        start = now - timedelta(seconds=interval_seconds * count)

        candles = []
        price = base_price
        rng = random.Random(42)   # Deterministic seed for reproducibility

        for i in range(count):
            timestamp = start + timedelta(seconds=interval_seconds * i)
            change = rng.gauss(0, volatility)
            open_ = price
            close = max(price + change, price * 0.95)
            high = max(open_, close) + abs(rng.gauss(0, volatility * 0.5))
            low  = min(open_, close) - abs(rng.gauss(0, volatility * 0.5))
            volume = rng.randint(500, 5000)

            candles.append(Candle(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=timestamp,
                open=round(open_, 5),
                high=round(high, 5),
                low=round(low, 5),
                close=round(close, 5),
                volume=float(volume),
            ))
            price = close

        return candles

    async def get_tick(self, symbol: str) -> Tick:
        """Return a synthetic tick based on last cached candle."""
        cache_key = (symbol, "M1")
        if cache_key in self._candle_cache and self._candle_cache[cache_key]:
            last = self._candle_cache[cache_key][-1]
            spread_price = self._default_spreads.get(symbol, 1.5) * 0.0001
            return Tick(
                symbol=symbol,
                timestamp=utc_now(),
                bid=last.close,
                ask=last.close + spread_price,
            )
        # Fallback if no candle data
        base_prices = {"EURUSD": 1.0850, "GBPUSD": 1.2700, "XAUUSD": 2000.0}
        price = base_prices.get(symbol, 1.0)
        spread_price = self._default_spreads.get(symbol, 1.5) * 0.0001
        return Tick(symbol=symbol, timestamp=utc_now(), bid=price, ask=price + spread_price)

    async def get_spread_pips(self, symbol: str, pip_size: float) -> float:
        return self._default_spreads.get(symbol, 1.5) * self._spread_multiplier

    # ── Order Management ──────────────────────────────────────────────

    async def place_order(self, request: OrderRequest) -> OrderResult:
        tick = await self.get_tick(request.symbol)
        entry = tick.ask if request.direction == "buy" else tick.bid

        # Apply simulated slippage
        slippage = self._slippage_pips * 0.0001
        if request.direction == "buy":
            entry += slippage
        else:
            entry -= slippage

        ticket = self._next_ticket
        self._next_ticket += 1

        position = OpenPosition(
            ticket=ticket,
            symbol=request.symbol,
            direction=request.direction,
            lot_size=request.lot_size,
            entry_price=entry,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            open_time=utc_now(),
            current_price=entry,
            unrealised_pnl=0.0,
        )
        self._positions[ticket] = position

        log.info(
            "paper_order_placed",
            symbol=request.symbol,
            direction=request.direction,
            lot_size=request.lot_size,
            entry=entry,
            sl=request.stop_loss,
            tp=request.take_profit,
            ticket=ticket,
        )
        return OrderResult(success=True, ticket=ticket, entry_price=entry, error_code=None)

    async def close_position(self, ticket: int) -> OrderResult:
        if ticket not in self._positions:
            return OrderResult(
                success=False, ticket=ticket, entry_price=None,
                error_code=-1, error_msg=f"Paper position #{ticket} not found"
            )

        pos = self._positions.pop(ticket)
        tick = await self.get_tick(pos.symbol)
        close_price = tick.bid if pos.direction == "buy" else tick.ask

        log.info(
            "paper_position_closed",
            ticket=ticket,
            symbol=pos.symbol,
            direction=pos.direction,
            entry=pos.entry_price,
            close=close_price,
            pnl=pos.unrealised_pnl,
        )
        return OrderResult(success=True, ticket=ticket, entry_price=close_price, error_code=None)

    async def modify_position(
        self,
        ticket: int,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
    ) -> OrderResult:
        if ticket not in self._positions:
            return OrderResult(
                success=False, ticket=ticket, entry_price=None,
                error_code=-1, error_msg=f"Paper position #{ticket} not found"
            )

        pos = self._positions[ticket]
        # OpenPosition is a mutable dataclass, update SL/TP
        if stop_loss is not None:
            self._positions[ticket].stop_loss = stop_loss
        if take_profit is not None:
            self._positions[ticket].take_profit = take_profit

        return OrderResult(success=True, ticket=ticket, entry_price=pos.entry_price, error_code=None)

    async def get_open_positions(self) -> list[OpenPosition]:
        return list(self._positions.values())

    def get_balance(self) -> float:
        return self._balance

    def apply_pnl(self, pnl_usd: float) -> None:
        """Apply realised P&L to account balance (called when trade closes)."""
        self._balance += pnl_usd
        log.info("paper_balance_updated", pnl=pnl_usd, new_balance=self._balance)
