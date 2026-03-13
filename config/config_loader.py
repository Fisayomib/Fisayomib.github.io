"""
Configuration loader.

Reads YAML files from the config/ directory and environment variables,
then produces a validated AppConfig object used throughout the application.

Usage:
    from config.config_loader import load_config
    config = load_config()
"""

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from core.models import AppConfig, RiskConfig, SymbolConfig
from utils.logger import get_logger

log = get_logger(__name__)

# Directory where this file lives
CONFIG_DIR = Path(__file__).parent


def _load_yaml(filename: str) -> dict[str, Any]:
    """Load and parse a YAML file from the config directory."""
    path = CONFIG_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_config(env_file: str = ".env") -> AppConfig:
    """
    Load full application configuration from YAML files and environment variables.

    Environment variables override YAML values where both exist.

    Args:
        env_file: Path to the .env file (relative to cwd).

    Returns:
        Fully populated AppConfig instance.
    """
    # Load environment variables
    load_dotenv(env_file, override=False)

    settings = _load_yaml("settings.yaml")
    risk_raw  = _load_yaml("risk.yaml")
    broker    = _load_yaml("broker.yaml")

    # ── Mode ──────────────────────────────────────────────────────────
    mode = os.getenv("TRADING_MODE", settings.get("mode", "paper"))

    # ── Symbols ───────────────────────────────────────────────────────
    symbols = [
        SymbolConfig(
            name=s["name"],
            display_name=s.get("display_name", s["name"]),
            pip_size=s["pip_size"],
            pip_value_per_lot=s["pip_value_per_lot"],
            min_lot=s["min_lot"],
            max_lot=s["max_lot"],
            lot_step=s["lot_step"],
            avg_spread_pips=s["avg_spread_pips"],
            max_spread_pips=s["max_spread_pips"],
        )
        for s in settings.get("symbols", [])
    ]

    # ── Risk ──────────────────────────────────────────────────────────
    risk = RiskConfig(
        risk_per_trade_pct=risk_raw.get("risk_per_trade_pct", 1.0),
        min_risk_per_trade_pct=risk_raw.get("min_risk_per_trade_pct", 0.5),
        max_risk_per_trade_pct=risk_raw.get("max_risk_per_trade_pct", 2.0),
        min_risk_reward_ratio=risk_raw.get("min_risk_reward_ratio", 2.0),
        target_risk_reward_ratio=risk_raw.get("target_risk_reward_ratio", 3.0),
        max_daily_loss_pct=risk_raw.get("max_daily_loss_pct", 3.0),
        max_account_drawdown_pct=risk_raw.get("max_account_drawdown_pct", 8.0),
        drawdown_warning_pct=risk_raw.get("drawdown_warning_pct", 5.0),
        max_simultaneous_trades=risk_raw.get("max_simultaneous_trades", 3),
        max_trades_per_symbol=risk_raw.get("max_trades_per_symbol", 1),
        max_spread_multiplier=risk_raw.get("max_spread_multiplier", 2.5),
        max_correlation_threshold=risk_raw.get("max_correlation_threshold", 0.80),
    )

    # ── Database ──────────────────────────────────────────────────────
    database_url = os.getenv("DATABASE_URL", "sqlite:///data/trading_agent.db")

    # ── Logging ───────────────────────────────────────────────────────
    log_level   = os.getenv("LOG_LEVEL", "INFO")
    log_to_file = os.getenv("LOG_TO_FILE", "true").lower() == "true"
    log_dir     = os.getenv("LOG_DIR", "logs")

    config = AppConfig(
        mode=mode,
        symbols=symbols,
        timeframes=settings.get("timeframes", ["M1", "M5", "M15", "H1", "H4"]),
        candle_history_count=settings.get("candle_history_count", 500),
        poll_intervals=settings.get("poll_intervals", {
            "M1": 10, "M5": 30, "M15": 60, "H1": 300, "H4": 900,
        }),
        risk=risk,
        active_broker=broker.get("active_broker", "paper"),
        database_url=database_url,
        log_level=log_level,
        log_to_file=log_to_file,
        log_dir=log_dir,
    )

    log.info(
        "config_loaded",
        mode=config.mode,
        broker=config.active_broker,
        symbols=[s.name for s in config.symbols],
        timeframes=config.timeframes,
    )
    return config
