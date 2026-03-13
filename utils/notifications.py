"""
Notification system for the trading agent.

Sends real-time alerts via Telegram for:
  - New trade signals (for supervised mode)
  - Trade executions and closures
  - Circuit breaker triggers
  - Daily performance summaries
  - System errors

Configure in .env:
  TELEGRAM_BOT_TOKEN=...
  TELEGRAM_CHAT_ID=...
"""

import os
from typing import Optional

from utils.logger import get_logger

log = get_logger(__name__)

# Attempt to import Telegram library — gracefully optional
try:
    from telegram import Bot
    from telegram.error import TelegramError
    TELEGRAM_AVAILABLE = True
except ImportError:
    TELEGRAM_AVAILABLE = False
    log.warning("telegram_not_installed", msg="pip install python-telegram-bot to enable alerts")


class NotificationService:
    """
    Sends notifications via Telegram.
    Gracefully degrades to log-only if Telegram is not configured.
    """

    def __init__(self) -> None:
        self._bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        self._chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
        self._enabled = bool(
            TELEGRAM_AVAILABLE
            and self._bot_token
            and self._chat_id
        )
        if self._enabled:
            self._bot = Bot(token=self._bot_token)
            log.info("notifications_enabled", channel="telegram")
        else:
            log.info("notifications_disabled", reason="Telegram not configured")

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    async def send(self, message: str, parse_mode: str = "HTML") -> bool:
        """
        Send a message to the configured Telegram chat.

        Args:
            message: Message text (supports HTML formatting).
            parse_mode: "HTML" or "Markdown".

        Returns:
            True if sent successfully, False otherwise.
        """
        log.info("notification_send", message_preview=message[:80])

        if not self._enabled:
            return False

        try:
            await self._bot.send_message(
                chat_id=self._chat_id,
                text=message,
                parse_mode=parse_mode,
            )
            return True
        except Exception as e:
            log.error("notification_failed", error=str(e))
            return False

    async def send_trade_signal(
        self,
        symbol: str,
        direction: str,
        entry: float,
        stop_loss: float,
        take_profit: float,
        lot_size: float,
        confidence: float,
        reasoning: str,
    ) -> bool:
        """Send a formatted trade signal notification."""
        arrow = "🟢 LONG" if direction == "buy" else "🔴 SHORT"
        rr = abs(take_profit - entry) / abs(entry - stop_loss) if entry != stop_loss else 0
        message = (
            f"<b>📊 TRADE SIGNAL — {symbol}</b>\n\n"
            f"<b>Direction:</b> {arrow}\n"
            f"<b>Entry:</b> {entry:.5f}\n"
            f"<b>Stop Loss:</b> {stop_loss:.5f}\n"
            f"<b>Take Profit:</b> {take_profit:.5f}\n"
            f"<b>Lot Size:</b> {lot_size:.2f}\n"
            f"<b>R:R Ratio:</b> 1:{rr:.1f}\n"
            f"<b>Confidence:</b> {confidence:.0f}/100\n\n"
            f"<i>{reasoning[:200]}</i>"
        )
        return await self.send(message)

    async def send_trade_opened(
        self,
        symbol: str,
        direction: str,
        entry: float,
        lot_size: float,
        ticket: int,
    ) -> bool:
        """Send notification when a trade is executed."""
        arrow = "🟢" if direction == "buy" else "🔴"
        message = (
            f"{arrow} <b>TRADE OPENED — {symbol}</b>\n\n"
            f"<b>Direction:</b> {direction.upper()}\n"
            f"<b>Entry:</b> {entry:.5f}\n"
            f"<b>Lots:</b> {lot_size:.2f}\n"
            f"<b>Ticket:</b> #{ticket}"
        )
        return await self.send(message)

    async def send_trade_closed(
        self,
        symbol: str,
        direction: str,
        entry: float,
        close_price: float,
        pnl_usd: float,
        pips: float,
        ticket: int,
    ) -> bool:
        """Send notification when a trade is closed."""
        outcome = "✅ WIN" if pnl_usd > 0 else "❌ LOSS"
        sign = "+" if pnl_usd > 0 else ""
        message = (
            f"{outcome} <b>TRADE CLOSED — {symbol}</b>\n\n"
            f"<b>Direction:</b> {direction.upper()}\n"
            f"<b>Entry:</b> {entry:.5f} → <b>Exit:</b> {close_price:.5f}\n"
            f"<b>P&L:</b> {sign}${pnl_usd:.2f} ({sign}{pips:.1f} pips)\n"
            f"<b>Ticket:</b> #{ticket}"
        )
        return await self.send(message)

    async def send_circuit_breaker(self, reason: str) -> bool:
        """Send urgent alert when a circuit breaker is triggered."""
        message = (
            f"🚨 <b>CIRCUIT BREAKER TRIGGERED</b> 🚨\n\n"
            f"<b>Reason:</b> {reason}\n\n"
            f"<i>All trading has been halted. Manual review required.</i>"
        )
        return await self.send(message)

    async def send_daily_summary(
        self,
        trades: int,
        wins: int,
        losses: int,
        pnl_usd: float,
        win_rate: float,
        account_balance: float,
    ) -> bool:
        """Send end-of-day performance summary."""
        sign = "+" if pnl_usd >= 0 else ""
        emoji = "📈" if pnl_usd >= 0 else "📉"
        message = (
            f"{emoji} <b>DAILY SUMMARY</b>\n\n"
            f"<b>Trades:</b> {trades} (W: {wins} / L: {losses})\n"
            f"<b>Win Rate:</b> {win_rate:.1f}%\n"
            f"<b>Daily P&L:</b> {sign}${pnl_usd:.2f}\n"
            f"<b>Account Balance:</b> ${account_balance:.2f}"
        )
        return await self.send(message)

    async def send_system_error(self, error: str, component: str) -> bool:
        """Send alert for system errors."""
        message = (
            f"⚠️ <b>SYSTEM ERROR</b>\n\n"
            f"<b>Component:</b> {component}\n"
            f"<b>Error:</b> {error[:300]}"
        )
        return await self.send(message)
