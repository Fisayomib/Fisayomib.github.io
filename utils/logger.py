"""
Structured logging setup using structlog.

Usage:
    from utils.logger import get_logger
    log = get_logger(__name__)
    log.info("candle_received", symbol="EURUSD", timeframe="M15", close=1.0875)
    log.error("broker_error", error="Connection refused", symbol="EURUSD")
"""

import logging
import os
import sys
from datetime import datetime
from pathlib import Path

import structlog
from structlog.types import EventDict, WrappedLogger


def _add_log_level(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Add the log level as a field."""
    event_dict["level"] = method_name.upper()
    return event_dict


def _add_timestamp(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Add ISO timestamp."""
    event_dict["timestamp"] = datetime.utcnow().isoformat() + "Z"
    return event_dict


def setup_logging(
    log_level: str = "INFO",
    log_to_file: bool = True,
    log_dir: str = "logs",
) -> None:
    """
    Configure structlog for the entire application.
    Call once at application startup in main.py.
    """
    log_level_num = getattr(logging, log_level.upper(), logging.INFO)

    # ── Shared processors (applied to all log entries) ────────────────
    shared_processors = [
        _add_timestamp,
        _add_log_level,
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.processors.StackInfoRenderer(),
    ]

    # ── Console renderer: pretty in development, JSON in production ───
    is_dev = log_level.upper() == "DEBUG"
    if is_dev:
        console_renderer = structlog.dev.ConsoleRenderer(colors=True)
    else:
        console_renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=shared_processors + [
            structlog.processors.format_exc_info,
            console_renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level_num),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # ── File logging (always JSON, regardless of env) ─────────────────
    if log_to_file:
        log_path = Path(log_dir)
        log_path.mkdir(parents=True, exist_ok=True)

        today = datetime.utcnow().strftime("%Y-%m-%d")
        log_file = log_path / f"trading_agent_{today}.log"

        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(log_level_num)

        # Standard library logging for file output
        stdlib_logger = logging.getLogger()
        stdlib_logger.setLevel(log_level_num)
        stdlib_logger.addHandler(file_handler)


def get_logger(name: str) -> structlog.BoundLogger:
    """
    Get a named logger instance.

    Args:
        name: Usually __name__ of the calling module.

    Returns:
        A structlog BoundLogger instance.
    """
    return structlog.get_logger(name)
