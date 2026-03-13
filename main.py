"""
AI Trading Agent — Main Entry Point

Startup sequence:
  1. Load configuration from YAML + .env
  2. Set up structured logging
  3. Initialise the database
  4. Create the broker (paper or MT5)
  5. Connect to broker
  6. Initialise core data components
  7. Start the market data engine
  8. Start the market monitor agent
  9. Run until interrupted (Ctrl+C or SIGTERM)
  10. Graceful shutdown

Usage:
    python main.py                    # Runs in mode specified in .env (default: paper)
    TRADING_MODE=paper python main.py # Force paper mode
    TRADING_MODE=live  python main.py # Force live mode (requires real broker credentials)
"""

import asyncio
import os
import signal
import sys
from pathlib import Path

# ── Ensure project root is in Python path ────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

from agents.market_monitor import MarketMonitorAgent
from brokers.paper_broker import PaperBroker
from config.config_loader import load_config
from core.data.candle_store import CandleStore
from core.data.data_validator import DataValidator
from core.data.event_bus import EventBus
from core.data.market_data_engine import MarketDataEngine
from core.models import AppConfig
from database.db_manager import DatabaseManager
from utils.logger import get_logger, setup_logging
from utils.notifications import NotificationService


def create_broker(config: AppConfig):
    """
    Instantiate the configured broker.
    Returns the appropriate broker instance based on config.active_broker.
    """
    broker_name = config.active_broker.lower()

    if broker_name == "paper":
        from config.config_loader import _load_yaml
        broker_cfg = _load_yaml("broker.yaml").get("paper", {})
        return PaperBroker(
            starting_balance=broker_cfg.get("starting_balance", 10_000.0),
            data_source=broker_cfg.get("data_source", "yfinance"),
            csv_directory=broker_cfg.get("csv_directory", "data/historical"),
            simulated_spread_multiplier=broker_cfg.get("simulated_spread_multiplier", 1.2),
            simulated_slippage_pips=broker_cfg.get("simulated_slippage_pips", 0.5),
        )

    elif broker_name == "mt5":
        try:
            from brokers.mt5_broker import MT5Broker
            return MT5Broker()
        except ImportError:
            raise RuntimeError(
                "MT5 broker selected but MetaTrader5 package is not installed.\n"
                "Install it with: pip install MetaTrader5\n"
                "Or switch to paper mode by setting active_broker: paper in config/broker.yaml"
            )

    else:
        raise ValueError(
            f"Unknown broker: '{broker_name}'. "
            f"Valid options: paper, mt5"
        )


class TradingAgent:
    """
    Top-level application class that owns and coordinates all system components.
    """

    def __init__(self) -> None:
        self._config:     AppConfig         = None
        self._db:         DatabaseManager   = None
        self._broker      = None
        self._event_bus:  EventBus          = None
        self._store:      CandleStore       = None
        self._validator:  DataValidator     = None
        self._engine:     MarketDataEngine  = None
        self._monitor:    MarketMonitorAgent = None
        self._notifier:   NotificationService = None
        self._running     = False
        self._log         = None

    async def initialise(self) -> None:
        """Set up all components. Call before run()."""

        # ── 1. Configuration ──────────────────────────────────────────
        self._config = load_config()

        # ── 2. Logging ────────────────────────────────────────────────
        setup_logging(
            log_level=self._config.log_level,
            log_to_file=self._config.log_to_file,
            log_dir=self._config.log_dir,
        )
        self._log = get_logger("main")
        self._log.info(
            "trading_agent_initialising",
            mode=self._config.mode,
            broker=self._config.active_broker,
            symbols=[s.name for s in self._config.symbols],
        )

        # ── 3. Safety check for live mode ────────────────────────────
        if self._config.mode == "live":
            self._log.warning(
                "LIVE_MODE_ACTIVE",
                msg="Real money at risk. Ensure all risk parameters are verified.",
            )

        # ── 4. Database ───────────────────────────────────────────────
        self._db = DatabaseManager(self._config.database_url)
        self._db.initialise()
        self._db.begin_trading_session(
            mode=self._config.mode,
            broker=self._config.active_broker,
        )

        # ── 5. Notifications ──────────────────────────────────────────
        self._notifier = NotificationService()

        # ── 6. Event bus ──────────────────────────────────────────────
        self._event_bus = EventBus()

        # ── 7. Broker ─────────────────────────────────────────────────
        self._broker = create_broker(self._config)
        await self._broker.connect()

        # ── 8. Core data components ───────────────────────────────────
        symbol_config_map = {s.name: s for s in self._config.symbols}

        self._store = CandleStore(
            max_candles=self._config.candle_history_count + 100  # buffer
        )

        self._validator = DataValidator(
            symbol_configs=symbol_config_map,
            max_price_deviation_pct=5.0,
        )

        self._engine = MarketDataEngine(
            broker=self._broker,
            candle_store=self._store,
            validator=self._validator,
            event_bus=self._event_bus,
            config=self._config,
        )

        # ── 9. Market monitor agent ───────────────────────────────────
        self._monitor = MarketMonitorAgent(
            event_bus=self._event_bus,
            broker=self._broker,
            config=self._config,
            notifications=self._notifier,
        )

        self._log.info("trading_agent_initialised")

    async def run(self) -> None:
        """Start all components and run until stopped."""
        self._running = True

        try:
            # Start monitor first (so it catches startup events)
            await self._monitor.start()

            # Start the data engine (begins polling)
            await self._engine.start()

            self._log.info(
                "trading_agent_running",
                mode=self._config.mode,
                press_ctrl_c="Press Ctrl+C to stop",
            )

            # Keep running until shutdown is requested
            while self._running:
                await asyncio.sleep(1)

                # Log candle store summary every 5 minutes
                if int(asyncio.get_event_loop().time()) % 300 == 0:
                    self._log.info(
                        "candle_store_status",
                        summary=self._store.summary()
                    )

        except asyncio.CancelledError:
            self._log.info("trading_agent_cancelled")
        except Exception as e:
            self._log.critical("trading_agent_fatal_error", error=str(e), exc_info=True)
        finally:
            await self._shutdown()

    def request_stop(self) -> None:
        """Request graceful shutdown."""
        self._log.info("shutdown_requested")
        self._running = False

    async def _shutdown(self) -> None:
        """Gracefully shut down all components in reverse order."""
        self._log.info("trading_agent_shutting_down")

        if self._engine:
            await self._engine.stop()

        if self._monitor:
            await self._monitor.stop()

        if self._broker:
            await self._broker.disconnect()

        if self._db:
            total = self._engine.total_candles_processed if self._engine else 0
            self._db.end_trading_session(
                reason="normal_shutdown",
                candles_processed=total,
            )
            self._db.close()

        self._log.info("trading_agent_shutdown_complete")


# ── Entrypoint ────────────────────────────────────────────────────────

async def main() -> None:
    agent = TradingAgent()
    await agent.initialise()

    # Handle Ctrl+C and SIGTERM gracefully
    loop = asyncio.get_event_loop()

    def _handle_signal():
        agent.request_stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_signal)
        except NotImplementedError:
            # Windows doesn't support add_signal_handler for all signals
            pass

    await agent.run()


if __name__ == "__main__":
    # Windows asyncio compatibility
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    asyncio.run(main())
