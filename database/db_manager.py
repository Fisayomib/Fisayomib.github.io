"""
Database connection and session management.

Provides a single DatabaseManager that handles:
  - Engine creation (SQLite for dev, PostgreSQL for prod)
  - Table initialisation
  - Session factory for ORM operations
  - Helper methods for common queries
"""

import os
from contextlib import contextmanager
from datetime import datetime
from typing import Generator, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from database.models import (
    Base,
    CandleRecord,
    SystemEventRecord,
    TradingSessionRecord,
)
from utils.logger import get_logger

log = get_logger(__name__)


class DatabaseManager:
    """
    Central database manager.

    Usage:
        db = DatabaseManager()
        db.initialise()

        with db.session() as session:
            session.add(some_record)
            # auto-committed on exit, rolled back on exception
    """

    def __init__(self, database_url: Optional[str] = None) -> None:
        self._database_url = database_url or os.getenv(
            "DATABASE_URL", "sqlite:///data/trading_agent.db"
        )
        self._engine = None
        self._session_factory = None
        self._current_session_record: Optional[TradingSessionRecord] = None

    def initialise(self) -> None:
        """
        Create the database engine, create all tables, and verify connectivity.
        Call once at application startup.
        """
        # Ensure the data directory exists for SQLite
        if self._database_url.startswith("sqlite:///"):
            db_path = self._database_url.replace("sqlite:///", "")
            import os
            os.makedirs(os.path.dirname(db_path) if os.path.dirname(db_path) else ".", exist_ok=True)

        log.info("db_initialising", url=self._database_url.split("@")[-1])  # Hide credentials

        self._engine = create_engine(
            self._database_url,
            echo=False,                     # Set True to log all SQL queries
            pool_pre_ping=True,             # Verify connection before use
            connect_args={"check_same_thread": False} if "sqlite" in self._database_url else {},
        )

        # Create all tables that don't exist yet
        Base.metadata.create_all(self._engine)

        self._session_factory = sessionmaker(
            bind=self._engine,
            autocommit=False,
            autoflush=True,
        )

        # Verify connection
        with self._engine.connect() as conn:
            conn.execute(text("SELECT 1"))

        log.info("db_ready", url=self._database_url.split("@")[-1])

    @contextmanager
    def session(self) -> Generator[Session, None, None]:
        """
        Context manager providing a database session.
        Automatically commits on success, rolls back on exception.

        Usage:
            with db.session() as s:
                s.add(record)
        """
        if self._session_factory is None:
            raise RuntimeError("DatabaseManager not initialised. Call initialise() first.")

        session: Session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception as e:
            session.rollback()
            log.error("db_session_error", error=str(e))
            raise
        finally:
            session.close()

    # ── Trading Session Lifecycle ──────────────────────────────────────

    def begin_trading_session(self, mode: str, broker: str) -> TradingSessionRecord:
        """Record the start of a trading system session."""
        record = TradingSessionRecord(
            start_time=datetime.utcnow(),
            mode=mode,
            broker=broker,
            status="running",
        )
        with self.session() as s:
            s.add(record)
            s.flush()
            record_id = record.id

        self._current_session_record = record
        log.info("trading_session_started", mode=mode, broker=broker, session_id=record_id)
        return record

    def end_trading_session(
        self,
        reason: str = "normal_shutdown",
        candles_processed: int = 0,
    ) -> None:
        """Record the end of the current trading session."""
        if self._current_session_record is None:
            return

        with self.session() as s:
            record = s.get(TradingSessionRecord, self._current_session_record.id)
            if record:
                record.end_time = datetime.utcnow()
                record.status = "stopped"
                record.stop_reason = reason
                record.total_candles_processed = candles_processed

        log.info(
            "trading_session_ended",
            reason=reason,
            candles_processed=candles_processed,
        )

    # ── System Events ──────────────────────────────────────────────────

    def log_event(
        self,
        event_type: str,
        message: str,
        severity: str = "info",
        component: Optional[str] = None,
        symbol: Optional[str] = None,
        timeframe: Optional[str] = None,
        data: Optional[dict] = None,
    ) -> None:
        """
        Persist a system event to the database.

        Args:
            event_type: Short identifier, e.g. "circuit_breaker_triggered"
            message: Human-readable description.
            severity: "debug" | "info" | "warning" | "error" | "critical"
            component: Module name, e.g. "MarketDataEngine"
            symbol: Trading symbol if relevant.
            timeframe: Timeframe if relevant.
            data: Additional structured data (stored as JSON).
        """
        record = SystemEventRecord(
            timestamp=datetime.utcnow(),
            event_type=event_type,
            severity=severity,
            component=component,
            symbol=symbol,
            timeframe=timeframe,
            message=message,
        )
        if data:
            record.set_data(data)

        with self.session() as s:
            s.add(record)

    # ── Candle Persistence ─────────────────────────────────────────────

    def save_candles(self, candle_records: list[CandleRecord]) -> int:
        """
        Persist a batch of candle records, ignoring duplicates.

        Returns:
            Number of new candles inserted.
        """
        inserted = 0
        with self.session() as s:
            for record in candle_records:
                # Check for existing candle (based on unique constraint)
                existing = (
                    s.query(CandleRecord)
                    .filter_by(
                        symbol=record.symbol,
                        timeframe=record.timeframe,
                        timestamp=record.timestamp,
                    )
                    .first()
                )
                if not existing:
                    s.add(record)
                    inserted += 1
        return inserted

    def get_latest_candle_timestamp(self, symbol: str, timeframe: str) -> Optional[datetime]:
        """
        Get the timestamp of the most recent stored candle for a symbol/timeframe.
        Used to avoid re-fetching data we already have.
        """
        with self.session() as s:
            result = (
                s.query(CandleRecord.timestamp)
                .filter_by(symbol=symbol, timeframe=timeframe)
                .order_by(CandleRecord.timestamp.desc())
                .first()
            )
            return result[0] if result else None

    def get_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 500,
    ) -> list[CandleRecord]:
        """Retrieve the most recent N candles for a symbol/timeframe."""
        with self.session() as s:
            return (
                s.query(CandleRecord)
                .filter_by(symbol=symbol, timeframe=timeframe)
                .order_by(CandleRecord.timestamp.desc())
                .limit(limit)
                .all()[::-1]   # Return in chronological order
            )

    def close(self) -> None:
        """Close the database engine."""
        if self._engine:
            self._engine.dispose()
            log.info("db_closed")
