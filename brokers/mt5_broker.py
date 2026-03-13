"""
MetaTrader 5 broker implementation.

Prerequisites:
  - MetaTrader 5 terminal must be installed and running
  - pip install MetaTrader5
  - MT5_LOGIN, MT5_PASSWORD, MT5_SERVER must be set in .env

MT5 runs as a local IPC process — all calls are synchronous but fast.
We wrap them in async to match the BaseBroker interface.

Timeframe mapping:
  M1  → mt5.TIMEFRAME_M1
  M5  → mt5.TIMEFRAME_M5
  M15 → mt5.TIMEFRAME_M15
  H1  → mt5.TIMEFRAME_H1
  H4  → mt5.TIMEFRAME_H4
"""

import asyncio
import os
from datetime import datetime, timezone
from typing import Optional

from brokers.base_broker import (
    AccountInfo,
    BaseBroker,
    BrokerConnectionError,
    BrokerDataError,
    BrokerOrderError,
    OpenPosition,
    OrderRequest,
    OrderResult,
)
from core.models import Candle, Tick
from utils.logger import get_logger

log = get_logger(__name__)

# Guard against non-Windows environments
try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    MT5_AVAILABLE = False
    log.warning("mt5_not_available", msg="MetaTrader5 package not installed. MT5Broker unavailable.")


# ── Timeframe mapping ─────────────────────────────────────────────────

_TF_MAP: dict[str, int] = {}
if MT5_AVAILABLE:
    _TF_MAP = {
        "M1":  mt5.TIMEFRAME_M1,
        "M5":  mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15,
        "H1":  mt5.TIMEFRAME_H1,
        "H4":  mt5.TIMEFRAME_H4,
        "D1":  mt5.TIMEFRAME_D1,
        "W1":  mt5.TIMEFRAME_W1,
    }


class MT5Broker(BaseBroker):
    """
    MetaTrader 5 broker adapter.

    All MT5 calls are blocking — we run them in a thread pool executor
    so they don't block the asyncio event loop.
    """

    def __init__(
        self,
        login: Optional[int] = None,
        password: Optional[str] = None,
        server: Optional[str] = None,
        path: Optional[str] = None,
        magic_number: int = 20250101,
        deviation: int = 10,
    ) -> None:
        if not MT5_AVAILABLE:
            raise ImportError(
                "MetaTrader5 package is not installed. "
                "Run: pip install MetaTrader5"
            )

        self._login    = login    or int(os.getenv("MT5_LOGIN", "0"))
        self._password = password or os.getenv("MT5_PASSWORD", "")
        self._server   = server   or os.getenv("MT5_SERVER", "")
        self._path     = path     or os.getenv("MT5_PATH", None)
        self._magic    = magic_number
        self._deviation = deviation
        self._connected = False

    def get_broker_name(self) -> str:
        return "MetaTrader5"

    def is_connected(self) -> bool:
        return self._connected and MT5_AVAILABLE and mt5.terminal_info() is not None

    # ── Connection ────────────────────────────────────────────────────

    async def connect(self) -> bool:
        """Initialise the MT5 terminal connection."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._sync_connect)

    def _sync_connect(self) -> bool:
        init_kwargs = {}
        if self._path:
            init_kwargs["path"] = self._path

        if not mt5.initialize(**init_kwargs):
            err = mt5.last_error()
            raise BrokerConnectionError(f"MT5 initialize() failed: {err}")

        if not mt5.login(self._login, password=self._password, server=self._server):
            err = mt5.last_error()
            mt5.shutdown()
            raise BrokerConnectionError(f"MT5 login failed: {err}")

        info = mt5.account_info()
        if info is None:
            raise BrokerConnectionError("MT5 connected but could not fetch account info.")

        self._connected = True
        log.info(
            "mt5_connected",
            login=info.login,
            server=info.server,
            balance=info.balance,
            currency=info.currency,
        )
        return True

    async def disconnect(self) -> None:
        if MT5_AVAILABLE and self._connected:
            mt5.shutdown()
            self._connected = False
            log.info("mt5_disconnected")

    # ── Account ───────────────────────────────────────────────────────

    async def get_account_info(self) -> AccountInfo:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._sync_get_account)

    def _sync_get_account(self) -> AccountInfo:
        info = mt5.account_info()
        if info is None:
            raise BrokerConnectionError(f"Cannot get account info: {mt5.last_error()}")
        return AccountInfo(
            balance=info.balance,
            equity=info.equity,
            margin=info.margin,
            free_margin=info.margin_free,
            margin_level=info.margin_level,
            currency=info.currency,
            leverage=info.leverage,
        )

    # ── Market Data ───────────────────────────────────────────────────

    async def get_candles(
        self,
        symbol: str,
        timeframe: str,
        count: int = 500,
        from_date: Optional[datetime] = None,
    ) -> list[Candle]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, self._sync_get_candles, symbol, timeframe, count, from_date
        )

    def _sync_get_candles(
        self,
        symbol: str,
        timeframe: str,
        count: int,
        from_date: Optional[datetime],
    ) -> list[Candle]:
        mt5_tf = _TF_MAP.get(timeframe)
        if mt5_tf is None:
            raise BrokerDataError(f"Unsupported timeframe: {timeframe}")

        if from_date:
            rates = mt5.copy_rates_from(symbol, mt5_tf, from_date, count)
        else:
            # pos=0 gets newest candles; index 0 = most recent (may be open)
            rates = mt5.copy_rates_from_pos(symbol, mt5_tf, 0, count)

        if rates is None or len(rates) == 0:
            err = mt5.last_error()
            raise BrokerDataError(f"No candle data for {symbol}/{timeframe}: {err}")

        candles = []
        for r in rates:
            candles.append(Candle(
                symbol=symbol,
                timeframe=timeframe,
                # MT5 timestamps are UNIX seconds in local/server time
                timestamp=datetime.fromtimestamp(r["time"], tz=timezone.utc),
                open=float(r["open"]),
                high=float(r["high"]),
                low=float(r["low"]),
                close=float(r["close"]),
                volume=float(r["tick_volume"]),
                spread=float(r.get("spread", 0)),
            ))

        # Return in chronological order (oldest first)
        return sorted(candles, key=lambda c: c.timestamp)

    async def get_tick(self, symbol: str) -> Tick:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._sync_get_tick, symbol)

    def _sync_get_tick(self, symbol: str) -> Tick:
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise BrokerDataError(f"Cannot get tick for {symbol}: {mt5.last_error()}")
        return Tick(
            symbol=symbol,
            timestamp=datetime.fromtimestamp(tick.time, tz=timezone.utc),
            bid=float(tick.bid),
            ask=float(tick.ask),
        )

    async def get_spread_pips(self, symbol: str, pip_size: float) -> float:
        tick = await self.get_tick(symbol)
        return tick.spread / pip_size

    # ── Order Management ──────────────────────────────────────────────

    async def place_order(self, request: OrderRequest) -> OrderResult:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._sync_place_order, request)

    def _sync_place_order(self, request: OrderRequest) -> OrderResult:
        order_type = mt5.ORDER_TYPE_BUY if request.direction == "buy" else mt5.ORDER_TYPE_SELL
        tick = mt5.symbol_info_tick(request.symbol)
        if tick is None:
            return OrderResult(
                success=False, ticket=None, entry_price=None,
                error_code=-1, error_msg="Cannot get tick for order"
            )

        price = tick.ask if request.direction == "buy" else tick.bid

        req = {
            "action":    mt5.TRADE_ACTION_DEAL,
            "symbol":    request.symbol,
            "volume":    request.lot_size,
            "type":      order_type,
            "price":     price,
            "sl":        request.stop_loss,
            "tp":        request.take_profit,
            "deviation": self._deviation,
            "magic":     self._magic,
            "comment":   request.comment[:31],   # MT5 max 31 chars
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = mt5.order_send(req)

        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            err = mt5.last_error()
            retcode = result.retcode if result else -1
            return OrderResult(
                success=False,
                ticket=None,
                entry_price=None,
                error_code=retcode,
                error_msg=f"Order failed (retcode {retcode}): {err}",
            )

        log.info(
            "mt5_order_placed",
            symbol=request.symbol,
            direction=request.direction,
            lot_size=request.lot_size,
            ticket=result.order,
            entry_price=result.price,
        )
        return OrderResult(
            success=True,
            ticket=result.order,
            entry_price=result.price,
            error_code=None,
        )

    async def close_position(self, ticket: int) -> OrderResult:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._sync_close_position, ticket)

    def _sync_close_position(self, ticket: int) -> OrderResult:
        position = None
        positions = mt5.positions_get(ticket=ticket)
        if positions:
            position = positions[0]

        if position is None:
            return OrderResult(
                success=False, ticket=ticket, entry_price=None,
                error_code=-1, error_msg=f"Position #{ticket} not found"
            )

        # Reverse direction to close
        close_type = mt5.ORDER_TYPE_SELL if position.type == 0 else mt5.ORDER_TYPE_BUY
        tick = mt5.symbol_info_tick(position.symbol)
        price = tick.bid if close_type == mt5.ORDER_TYPE_SELL else tick.ask

        req = {
            "action":   mt5.TRADE_ACTION_DEAL,
            "symbol":   position.symbol,
            "volume":   position.volume,
            "type":     close_type,
            "position": ticket,
            "price":    price,
            "deviation": self._deviation,
            "magic":    self._magic,
            "comment":  "close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = mt5.order_send(req)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            return OrderResult(
                success=False, ticket=ticket, entry_price=None,
                error_code=result.retcode if result else -1,
                error_msg="Close position failed",
            )

        return OrderResult(success=True, ticket=ticket, entry_price=result.price, error_code=None)

    async def modify_position(
        self,
        ticket: int,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
    ) -> OrderResult:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, self._sync_modify_position, ticket, stop_loss, take_profit
        )

    def _sync_modify_position(
        self,
        ticket: int,
        stop_loss: Optional[float],
        take_profit: Optional[float],
    ) -> OrderResult:
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            return OrderResult(
                success=False, ticket=ticket, entry_price=None,
                error_code=-1, error_msg=f"Position #{ticket} not found"
            )
        pos = positions[0]

        req = {
            "action":   mt5.TRADE_ACTION_SLTP,
            "symbol":   pos.symbol,
            "position": ticket,
            "sl":       stop_loss  if stop_loss  is not None else pos.sl,
            "tp":       take_profit if take_profit is not None else pos.tp,
        }

        result = mt5.order_send(req)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            return OrderResult(
                success=False, ticket=ticket, entry_price=None,
                error_code=result.retcode if result else -1,
                error_msg="Modify position failed",
            )

        return OrderResult(success=True, ticket=ticket, entry_price=pos.price_open, error_code=None)

    async def get_open_positions(self) -> list[OpenPosition]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._sync_get_positions)

    def _sync_get_positions(self) -> list[OpenPosition]:
        positions = mt5.positions_get(magic=self._magic)
        if positions is None:
            return []

        result = []
        for p in positions:
            result.append(OpenPosition(
                ticket=p.ticket,
                symbol=p.symbol,
                direction="buy" if p.type == 0 else "sell",
                lot_size=p.volume,
                entry_price=p.price_open,
                stop_loss=p.sl,
                take_profit=p.tp,
                open_time=datetime.fromtimestamp(p.time, tz=timezone.utc),
                current_price=p.price_current,
                unrealised_pnl=p.profit,
                swap=p.swap,
            ))
        return result
