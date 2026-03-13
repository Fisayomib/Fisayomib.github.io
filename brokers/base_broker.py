"""
Abstract base class for all broker integrations.

Every broker (MT5, OANDA, paper) must implement this interface.
The rest of the system only talks to BaseBroker — swapping brokers
requires zero changes outside the brokers/ package.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from core.models import Candle, Tick


# ── Broker-specific exceptions ────────────────────────────────────────

class BrokerConnectionError(Exception):
    """Raised when a broker connection cannot be established or is lost."""
    pass


class BrokerOrderError(Exception):
    """Raised when an order placement or modification fails."""
    pass


class BrokerDataError(Exception):
    """Raised when candle or tick data cannot be retrieved."""
    pass


# ── Account information ───────────────────────────────────────────────

@dataclass
class AccountInfo:
    """Snapshot of the trading account state."""
    balance:     float    # Total account balance
    equity:      float    # Balance + unrealised P&L
    margin:      float    # Used margin
    free_margin: float    # Available margin
    margin_level: Optional[float]  # equity/margin * 100
    currency:    str      # Account currency (e.g. "USD")
    leverage:    int      # Account leverage (e.g. 100 for 1:100)


# ── Order management ──────────────────────────────────────────────────

@dataclass
class OrderRequest:
    """Parameters for a new order."""
    symbol:     str
    direction:  str          # "buy" | "sell"
    lot_size:   float
    entry:      Optional[float]   # None for market orders
    stop_loss:  float
    take_profit: float
    comment:    str = ""
    magic:      int = 0          # Identifies bot orders


@dataclass
class OrderResult:
    """Result of an order placement attempt."""
    success:     bool
    ticket:      Optional[int]   # Broker order ID
    entry_price: Optional[float]
    error_code:  Optional[int]
    error_msg:   str = ""


@dataclass
class OpenPosition:
    """Represents a currently open position."""
    ticket:      int
    symbol:      str
    direction:   str
    lot_size:    float
    entry_price: float
    stop_loss:   float
    take_profit: float
    open_time:   datetime
    current_price: float
    unrealised_pnl: float
    swap:        float = 0.0


# ── Abstract broker interface ─────────────────────────────────────────

class BaseBroker(ABC):
    """
    Abstract broker interface. All brokers must implement these methods.

    Connection lifecycle:
        await broker.connect()
        # ... use the broker ...
        await broker.disconnect()

    Data methods are async to support both REST APIs and local IPC (MT5).
    """

    @abstractmethod
    async def connect(self) -> bool:
        """
        Establish connection to the broker.

        Returns:
            True if connected successfully.

        Raises:
            BrokerConnectionError: If connection fails.
        """
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        """Gracefully close the broker connection."""
        ...

    @abstractmethod
    def is_connected(self) -> bool:
        """Return True if the broker connection is active."""
        ...

    @abstractmethod
    async def get_account_info(self) -> AccountInfo:
        """
        Fetch current account balance, equity, and margin.

        Returns:
            AccountInfo snapshot.

        Raises:
            BrokerConnectionError: If not connected.
        """
        ...

    @abstractmethod
    async def get_candles(
        self,
        symbol: str,
        timeframe: str,
        count: int = 500,
        from_date: Optional[datetime] = None,
    ) -> list[Candle]:
        """
        Fetch historical OHLCV candles.

        Args:
            symbol:    Trading symbol, e.g. "EURUSD".
            timeframe: Timeframe string, e.g. "M15".
            count:     Number of candles to fetch (most recent first).
            from_date: Fetch candles from this UTC date (optional).

        Returns:
            List of Candle objects in chronological order (oldest first).

        Raises:
            BrokerDataError: If data cannot be retrieved.
        """
        ...

    @abstractmethod
    async def get_tick(self, symbol: str) -> Tick:
        """
        Fetch the latest bid/ask tick for a symbol.

        Args:
            symbol: Trading symbol.

        Returns:
            Current Tick with bid, ask, and timestamp.

        Raises:
            BrokerDataError: If tick cannot be retrieved.
        """
        ...

    @abstractmethod
    async def get_spread_pips(self, symbol: str, pip_size: float) -> float:
        """
        Get the current spread for a symbol in pips.

        Args:
            symbol:   Trading symbol.
            pip_size: Size of one pip for the symbol.

        Returns:
            Current spread in pips.
        """
        ...

    @abstractmethod
    async def place_order(self, request: OrderRequest) -> OrderResult:
        """
        Place a new market or pending order.

        Args:
            request: Fully defined order parameters.

        Returns:
            OrderResult with success status and ticket number.
        """
        ...

    @abstractmethod
    async def close_position(self, ticket: int) -> OrderResult:
        """
        Close an open position at market price.

        Args:
            ticket: Broker order ticket number.

        Returns:
            OrderResult with success status.
        """
        ...

    @abstractmethod
    async def modify_position(
        self,
        ticket: int,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
    ) -> OrderResult:
        """
        Modify the SL/TP of an open position.

        Args:
            ticket:      Broker ticket number.
            stop_loss:   New stop loss price (None = no change).
            take_profit: New take profit price (None = no change).

        Returns:
            OrderResult with success status.
        """
        ...

    @abstractmethod
    async def get_open_positions(self) -> list[OpenPosition]:
        """
        Return all currently open positions.

        Returns:
            List of OpenPosition objects.
        """
        ...

    @abstractmethod
    def get_broker_name(self) -> str:
        """Return the human-readable broker name (e.g. 'MetaTrader5')."""
        ...
