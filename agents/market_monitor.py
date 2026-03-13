"""
Market Monitor Agent — Phase 1 agent.

Subscribes to all data and system events from the event bus and:
  1. Logs significant events (new candles, feed health, errors)
  2. Enforces circuit breakers (halts trading on critical conditions)
  3. Monitors account state periodically
  4. Sends Telegram notifications for important events
  5. Exposes a status API for the dashboard

This agent is intentionally simple in Phase 1 — it is the observer.
In Phase 2, the AnalysisAgent is wired in to process CANDLE_CLOSED events.
"""

import asyncio
from datetime import datetime, timedelta
from typing import Optional

from brokers.base_broker import BaseBroker
from core.data.event_bus import EventBus, EventTopic
from core.models import AppConfig
from utils.logger import get_logger
from utils.notifications import NotificationService
from utils.time_utils import is_market_open, utc_now

log = get_logger(__name__)


class MarketMonitorAgent:
    """
    Monitors the health of the entire trading system.

    Responsibilities:
      - Subscribe to event bus topics and log/act on them
      - Maintain trading_halted state (circuit breaker enforcement)
      - Periodic account state polling
      - Notification dispatch
    """

    def __init__(
        self,
        event_bus: EventBus,
        broker: BaseBroker,
        config: AppConfig,
        notifications: Optional[NotificationService] = None,
    ) -> None:
        self._bus           = event_bus
        self._broker        = broker
        self._config        = config
        self._notifications = notifications or NotificationService()

        # Circuit breaker state
        self._trading_halted    = False
        self._halt_reason       = ""
        self._halt_time:        Optional[datetime] = None

        # Account state cache
        self._last_account_check: Optional[datetime] = None
        self._account_balance:    Optional[float] = None
        self._account_equity:     Optional[float] = None
        self._daily_start_equity: Optional[float] = None
        self._daily_loss_usd:     float = 0.0

        # Statistics
        self._candles_received:  dict[str, int] = {}
        self._feed_errors:       dict[str, int] = {}
        self._start_time:        datetime = utc_now()

        self._monitor_task: Optional[asyncio.Task] = None

    # ── Lifecycle ─────────────────────────────────────────────────────

    async def start(self) -> None:
        """Register event subscriptions and start periodic monitoring."""
        self._register_subscriptions()

        # Capture opening account state
        await self._poll_account_state()
        self._daily_start_equity = self._account_equity

        # Start periodic account monitor
        self._monitor_task = asyncio.create_task(
            self._periodic_monitor_loop(),
            name="market_monitor_periodic",
        )

        log.info(
            "market_monitor_started",
            mode=self._config.mode,
            broker=self._broker.get_broker_name(),
            starting_equity=self._account_equity,
        )

    async def stop(self) -> None:
        """Stop the monitor agent."""
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass

        log.info(
            "market_monitor_stopped",
            candles_received=sum(self._candles_received.values()),
            uptime_seconds=(utc_now() - self._start_time).total_seconds(),
        )

    # ── Event subscriptions ───────────────────────────────────────────

    def _register_subscriptions(self) -> None:
        """Wire up all event handlers."""
        self._bus.subscribe(EventTopic.CANDLE_CLOSED,   self._on_candle_closed)
        self._bus.subscribe(EventTopic.CANDLE_INVALID,  self._on_candle_invalid)
        self._bus.subscribe(EventTopic.FEED_UNHEALTHY,  self._on_feed_unhealthy)
        self._bus.subscribe(EventTopic.FEED_HEALTHY,    self._on_feed_healthy)
        self._bus.subscribe(EventTopic.SPREAD_ALERT,    self._on_spread_alert)
        self._bus.subscribe(EventTopic.CIRCUIT_BREAKER, self._on_circuit_breaker)
        self._bus.subscribe(EventTopic.SYSTEM_ERROR,    self._on_system_error)
        self._bus.subscribe(EventTopic.SYSTEM_STARTED,  self._on_system_started)

        log.debug("market_monitor_subscribed", topics=7)

    # ── Event handlers ────────────────────────────────────────────────

    async def _on_candle_closed(self, data: dict) -> None:
        """Track received candles and check market status."""
        symbol    = data.get("symbol", "")
        timeframe = data.get("timeframe", "")
        candle    = data.get("candle")

        key = f"{symbol}/{timeframe}"
        self._candles_received[key] = self._candles_received.get(key, 0) + 1

        # Check if market is open (only log M1 candles to avoid noise)
        if timeframe == "M1" and not is_market_open(symbol):
            log.warning(
                "candle_received_market_closed",
                symbol=symbol,
                note="Broker may be providing data outside market hours",
            )

        # Log periodic milestone every 100 candles per feed
        count = self._candles_received[key]
        if count % 100 == 0:
            log.info(
                "candle_milestone",
                feed=key,
                count=count,
                last_close=candle.close if candle else None,
            )

    async def _on_candle_invalid(self, data: dict) -> None:
        """Log invalid candles and track by feed."""
        symbol    = data.get("symbol", "")
        timeframe = data.get("timeframe", "")
        reason    = data.get("reason", "")
        severity  = data.get("severity", "warning")

        key = f"{symbol}/{timeframe}"
        self._feed_errors[key] = self._feed_errors.get(key, 0) + 1

        log.warning(
            "invalid_candle_received",
            feed=key,
            reason=reason,
            severity=severity,
            total_errors=self._feed_errors[key],
        )

    async def _on_feed_unhealthy(self, data: dict) -> None:
        """Handle feed health issues."""
        symbol    = data.get("symbol", "")
        timeframe = data.get("timeframe", "")
        reason    = data.get("reason", "Feed unhealthy")
        error_type = data.get("type", "error")

        log.error(
            "feed_unhealthy",
            symbol=symbol,
            timeframe=timeframe,
            reason=reason,
            error_type=error_type,
        )

    async def _on_feed_healthy(self, data: dict) -> None:
        """Log feed recovery."""
        log.info(
            "feed_recovered",
            symbol=data.get("symbol"),
            timeframe=data.get("timeframe"),
        )

    async def _on_spread_alert(self, data: dict) -> None:
        """Handle abnormal spread — log and optionally notify."""
        symbol         = data.get("symbol", "")
        spread         = data.get("current_spread", 0)
        max_spread     = data.get("max_spread", 0)

        log.warning(
            "spread_alert",
            symbol=symbol,
            current_spread_pips=spread,
            max_allowed_pips=max_spread,
        )

        await self._notifications.send(
            f"⚠️ <b>Spread Alert — {symbol}</b>\n"
            f"Current: {spread:.1f} pips | Max: {max_spread:.1f} pips\n"
            f"<i>Trade execution suspended for this symbol.</i>"
        )

    async def _on_circuit_breaker(self, data: dict) -> None:
        """
        Handle circuit breaker trigger — halt all trading immediately.
        This is the most critical event in the system.
        """
        reason = data.get("reason", "Unknown circuit breaker trigger")

        self._trading_halted = True
        self._halt_reason    = reason
        self._halt_time      = utc_now()

        log.critical(
            "CIRCUIT_BREAKER_TRIGGERED",
            reason=reason,
            halt_time=self._halt_time.isoformat(),
        )

        await self._notifications.send_circuit_breaker(reason)

        # Publish trading halted event for all other agents
        await self._bus.publish(EventTopic.TRADING_HALTED, {
            "reason": reason,
            "halt_time": self._halt_time.isoformat(),
        })

    async def _on_system_error(self, data: dict) -> None:
        """Log and notify on system errors."""
        error     = data.get("error", "Unknown error")
        component = data.get("component", "Unknown")

        log.error("system_error", component=component, error=error)
        await self._notifications.send_system_error(error, component)

    async def _on_system_started(self, data: dict) -> None:
        """Log and notify on system startup."""
        symbols    = data.get("symbols", [])
        timeframes = data.get("timeframes", [])
        broker     = data.get("broker", "Unknown")

        log.info(
            "system_started_notification",
            symbols=symbols,
            timeframes=timeframes,
            broker=broker,
        )
        await self._notifications.send(
            f"🚀 <b>Trading Agent Started</b>\n\n"
            f"<b>Mode:</b> {self._config.mode.upper()}\n"
            f"<b>Broker:</b> {broker}\n"
            f"<b>Symbols:</b> {', '.join(symbols)}\n"
            f"<b>Timeframes:</b> {', '.join(timeframes)}\n"
            f"<b>Account Balance:</b> ${self._account_balance or 0:.2f}"
        )

    # ── Periodic monitoring ───────────────────────────────────────────

    async def _periodic_monitor_loop(self) -> None:
        """
        Run periodic checks every 60 seconds:
          - Poll account state
          - Check daily drawdown
          - Check market hours
          - Log system status
        """
        while True:
            await asyncio.sleep(60)
            try:
                await self._poll_account_state()
                await self._check_drawdown_limits()
                self._log_status_summary()
            except Exception as e:
                log.error("periodic_monitor_error", error=str(e))

    async def _poll_account_state(self) -> None:
        """Fetch current account balance and equity from broker."""
        try:
            info = await self._broker.get_account_info()
            self._account_balance  = info.balance
            self._account_equity   = info.equity
            self._last_account_check = utc_now()

            log.debug(
                "account_state_updated",
                balance=info.balance,
                equity=info.equity,
                margin_level=info.margin_level,
            )
        except Exception as e:
            log.error("account_poll_failed", error=str(e))

    async def _check_drawdown_limits(self) -> None:
        """
        Check if daily or account drawdown limits have been breached.
        Triggers circuit breaker if limits are exceeded.
        """
        if self._account_equity is None or self._daily_start_equity is None:
            return
        if self._trading_halted:
            return

        # ── Daily loss check ──────────────────────────────────────────
        daily_loss_pct = (
            (self._daily_start_equity - self._account_equity)
            / self._daily_start_equity * 100
        )
        max_daily = self._config.risk.max_daily_loss_pct

        if daily_loss_pct >= max_daily:
            await self._bus.publish(EventTopic.CIRCUIT_BREAKER, {
                "reason": (
                    f"Daily loss limit reached: -{daily_loss_pct:.2f}% "
                    f"(limit: {max_daily}%)"
                ),
                "type": "daily_loss_limit",
                "daily_loss_pct": daily_loss_pct,
            })
            return

        # ── Account drawdown check ────────────────────────────────────
        # Compare equity to starting balance
        if self._account_balance:
            drawdown_pct = (
                (self._account_balance - self._account_equity)
                / self._account_balance * 100
            )
            max_dd = self._config.risk.max_account_drawdown_pct
            warn_dd = self._config.risk.drawdown_warning_pct

            if drawdown_pct >= max_dd:
                await self._bus.publish(EventTopic.CIRCUIT_BREAKER, {
                    "reason": (
                        f"Account drawdown limit reached: -{drawdown_pct:.2f}% "
                        f"(limit: {max_dd}%)"
                    ),
                    "type": "account_drawdown",
                    "drawdown_pct": drawdown_pct,
                })
            elif drawdown_pct >= warn_dd:
                log.warning(
                    "drawdown_warning",
                    drawdown_pct=drawdown_pct,
                    limit_pct=max_dd,
                )

    def _log_status_summary(self) -> None:
        """Log a concise system status summary."""
        uptime = (utc_now() - self._start_time).total_seconds()
        total_candles = sum(self._candles_received.values())

        log.info(
            "system_status",
            uptime_seconds=int(uptime),
            trading_halted=self._trading_halted,
            halt_reason=self._halt_reason if self._trading_halted else None,
            total_candles=total_candles,
            account_equity=self._account_equity,
            daily_start_equity=self._daily_start_equity,
        )

    # ── Public API (for dashboard) ────────────────────────────────────

    @property
    def trading_halted(self) -> bool:
        """True if trading has been halted by a circuit breaker."""
        return self._trading_halted

    @property
    def halt_reason(self) -> str:
        """Reason for the current trading halt."""
        return self._halt_reason

    def get_status(self) -> dict:
        """Return a full status snapshot for the dashboard or API."""
        uptime = (utc_now() - self._start_time).total_seconds()
        return {
            "running":            True,
            "trading_halted":     self._trading_halted,
            "halt_reason":        self._halt_reason,
            "halt_time":          self._halt_time.isoformat() if self._halt_time else None,
            "uptime_seconds":     int(uptime),
            "account_balance":    self._account_balance,
            "account_equity":     self._account_equity,
            "daily_start_equity": self._daily_start_equity,
            "candles_received":   self._candles_received,
            "feed_errors":        self._feed_errors,
            "mode":               self._config.mode,
            "broker":             self._broker.get_broker_name(),
            "symbols":            [s.name for s in self._config.symbols],
        }
