"""
SQLAlchemy ORM models for the trading agent database.

Tables:
  - candle_records       : Persisted OHLCV candle history
  - system_events        : Audit log for all significant system events
  - trading_sessions     : Tracks system up/down periods
  - trades               : Full trade lifecycle records (used from Phase 6+)
"""

import json
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# ── Candle History ────────────────────────────────────────────────────

class CandleRecord(Base):
    """
    Persisted OHLCV candle data.
    Provides backup storage for the in-memory candle store.
    """

    __tablename__ = "candle_records"
    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "timestamp", name="uq_candle"),
    )

    id          = Column(Integer, primary_key=True, autoincrement=True)
    symbol      = Column(String(20), nullable=False, index=True)
    timeframe   = Column(String(5),  nullable=False, index=True)
    timestamp   = Column(DateTime,   nullable=False, index=True)   # UTC open time
    open        = Column(Float,      nullable=False)
    high        = Column(Float,      nullable=False)
    low         = Column(Float,      nullable=False)
    close       = Column(Float,      nullable=False)
    volume      = Column(Float,      nullable=False, default=0.0)
    spread      = Column(Float,      nullable=True)                # In pips, if available
    created_at  = Column(DateTime,   default=datetime.utcnow, nullable=False)

    def __repr__(self) -> str:
        return (
            f"<Candle {self.symbol} {self.timeframe} "
            f"{self.timestamp:%Y-%m-%d %H:%M} "
            f"O={self.open} H={self.high} L={self.low} C={self.close}>"
        )


# ── System Events ─────────────────────────────────────────────────────

class SystemEventRecord(Base):
    """
    Audit log for all significant system events.
    Every circuit breaker trigger, feed error, connection issue,
    and important state change is recorded here.
    """

    __tablename__ = "system_events"

    id           = Column(Integer,  primary_key=True, autoincrement=True)
    timestamp    = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    event_type   = Column(String(50), nullable=False, index=True)
    severity     = Column(String(10), nullable=False, default="info")   # debug/info/warning/error/critical
    component    = Column(String(50), nullable=True)                    # Which module generated this
    symbol       = Column(String(20), nullable=True)
    timeframe    = Column(String(5),  nullable=True)
    message      = Column(Text,       nullable=False)
    data         = Column(Text,       nullable=True)   # JSON string for structured data

    def set_data(self, data: dict) -> None:
        self.data = json.dumps(data, default=str)

    def get_data(self) -> dict:
        if self.data:
            return json.loads(self.data)
        return {}

    def __repr__(self) -> str:
        return f"<SystemEvent [{self.severity.upper()}] {self.event_type}: {self.message[:60]}>"


# ── Trading Sessions ──────────────────────────────────────────────────

class TradingSessionRecord(Base):
    """
    Tracks periods when the trading system is running.
    Used for uptime monitoring and session-level analytics.
    """

    __tablename__ = "trading_sessions"

    id              = Column(Integer,  primary_key=True, autoincrement=True)
    start_time      = Column(DateTime, nullable=False, default=datetime.utcnow)
    end_time        = Column(DateTime, nullable=True)
    mode            = Column(String(20), nullable=False)   # paper | live | backtest
    broker          = Column(String(20), nullable=True)
    status          = Column(String(20), nullable=False, default="running")  # running | stopped | crashed
    stop_reason     = Column(Text, nullable=True)
    total_candles_processed = Column(Integer, default=0)

    def __repr__(self) -> str:
        return f"<TradingSession {self.mode} started={self.start_time} status={self.status}>"


# ── Trades ────────────────────────────────────────────────────────────

class TradeRecord(Base):
    """
    Full trade lifecycle record.
    Populated by the Trade Execution Engine (Phase 6).
    Defined here so the schema is ready when needed.
    """

    __tablename__ = "trades"

    id                  = Column(Integer, primary_key=True, autoincrement=True)
    ticket              = Column(Integer, nullable=True, index=True)   # Broker ticket/order ID
    symbol              = Column(String(20), nullable=False, index=True)
    direction           = Column(String(5),  nullable=False)           # buy | sell
    entry_price         = Column(Float,      nullable=False)
    stop_loss           = Column(Float,      nullable=False)
    take_profit         = Column(Float,      nullable=False)
    lot_size            = Column(Float,      nullable=False)
    risk_pct            = Column(Float,      nullable=True)
    risk_usd            = Column(Float,      nullable=True)
    rr_ratio            = Column(Float,      nullable=True)

    # Outcome
    close_price         = Column(Float,      nullable=True)
    close_time          = Column(DateTime,   nullable=True)
    pnl_usd             = Column(Float,      nullable=True)
    pnl_pips            = Column(Float,      nullable=True)
    outcome             = Column(String(10), nullable=True)   # win | loss | breakeven | running

    # Setup context
    setup_type          = Column(String(50), nullable=True)   # e.g. "ob_fvg_sweep"
    confluence_score    = Column(Float,      nullable=True)
    session             = Column(String(30), nullable=True)
    entry_timeframe     = Column(String(5),  nullable=True)
    htf_bias            = Column(String(10), nullable=True)   # bullish | bearish | neutral
    llm_reasoning       = Column(Text,       nullable=True)

    # Execution details
    opened_at           = Column(DateTime,   nullable=True)
    slippage_pips       = Column(Float,      nullable=True)
    is_paper_trade      = Column(Boolean,    default=False, nullable=False)

    created_at          = Column(DateTime,   default=datetime.utcnow, nullable=False)

    def __repr__(self) -> str:
        return (
            f"<Trade #{self.ticket} {self.symbol} {self.direction.upper()} "
            f"entry={self.entry_price} outcome={self.outcome}>"
        )
