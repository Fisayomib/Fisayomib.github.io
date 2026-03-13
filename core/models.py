"""
Shared domain model dataclasses used across all modules.

These are pure data containers — no business logic.
Immutable where possible (frozen=True) to prevent accidental mutation.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


# ── Enumerations ──────────────────────────────────────────────────────

class Timeframe(str, Enum):
    M1  = "M1"
    M5  = "M5"
    M15 = "M15"
    H1  = "H1"
    H4  = "H4"
    D1  = "D1"
    W1  = "W1"


class Direction(str, Enum):
    BUY  = "buy"
    SELL = "sell"


class MarketRegime(str, Enum):
    TRENDING_BULLISH  = "trending_bullish"
    TRENDING_BEARISH  = "trending_bearish"
    RANGING           = "ranging"
    HIGH_VOLATILITY   = "high_volatility"
    LOW_LIQUIDITY     = "low_liquidity"
    UNKNOWN           = "unknown"


class StructureType(str, Enum):
    BOS    = "bos"     # Break of Structure — continuation
    CHOCH  = "choch"   # Change of Character — potential reversal
    NONE   = "none"


class EventSeverity(str, Enum):
    DEBUG    = "debug"
    INFO     = "info"
    WARNING  = "warning"
    ERROR    = "error"
    CRITICAL = "critical"


class TradeOutcome(str, Enum):
    WIN       = "win"
    LOSS      = "loss"
    BREAKEVEN = "breakeven"
    RUNNING   = "running"


# ── Core Market Data ──────────────────────────────────────────────────

@dataclass(frozen=True)
class Candle:
    """
    A single OHLCV candle.
    Immutable — once created from broker data it should not change.
    """
    symbol:    str
    timeframe: str
    timestamp: datetime   # UTC open time of the candle
    open:      float
    high:      float
    low:       float
    close:     float
    volume:    float
    spread:    float = 0.0   # In pips, if provided by broker

    @property
    def is_bullish(self) -> bool:
        return self.close > self.open

    @property
    def is_bearish(self) -> bool:
        return self.close < self.open

    @property
    def is_doji(self) -> bool:
        return abs(self.close - self.open) < (self.total_range * 0.1)

    @property
    def body_size(self) -> float:
        """Absolute size of the candle body in price units."""
        return abs(self.close - self.open)

    @property
    def upper_wick(self) -> float:
        """Size of the upper wick in price units."""
        return self.high - max(self.open, self.close)

    @property
    def lower_wick(self) -> float:
        """Size of the lower wick in price units."""
        return min(self.open, self.close) - self.low

    @property
    def total_range(self) -> float:
        """High to low range in price units."""
        return self.high - self.low

    @property
    def body_pct(self) -> float:
        """Body size as a percentage of total range (0.0 - 1.0)."""
        if self.total_range == 0:
            return 0.0
        return self.body_size / self.total_range

    @property
    def mid_price(self) -> float:
        """Midpoint of the candle range."""
        return (self.high + self.low) / 2.0

    def __str__(self) -> str:
        direction = "▲" if self.is_bullish else "▼"
        return (
            f"{self.symbol} {self.timeframe} "
            f"{self.timestamp:%Y-%m-%d %H:%M} {direction} "
            f"O:{self.open:.5f} H:{self.high:.5f} L:{self.low:.5f} C:{self.close:.5f}"
        )


@dataclass(frozen=True)
class Tick:
    """Real-time bid/ask tick data."""
    symbol: str
    timestamp: datetime
    bid: float
    ask: float

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def spread(self) -> float:
        """Raw spread in price units."""
        return self.ask - self.bid


# ── Validation ────────────────────────────────────────────────────────

@dataclass
class ValidationResult:
    """Result of any validation check."""
    is_valid:  bool
    reason:    str = ""
    severity:  str = "info"    # maps to EventSeverity values
    data:      dict = field(default_factory=dict)

    @classmethod
    def ok(cls) -> "ValidationResult":
        return cls(is_valid=True)

    @classmethod
    def fail(cls, reason: str, severity: str = "warning", data: Optional[dict] = None) -> "ValidationResult":
        return cls(is_valid=False, reason=reason, severity=severity, data=data or {})


# ── Feed Health ───────────────────────────────────────────────────────

@dataclass
class FeedHealthStatus:
    """Represents the health of a symbol/timeframe data feed."""
    symbol:       str
    timeframe:    str
    is_healthy:   bool
    last_update:  Optional[datetime]
    reason:       str = ""
    spread_pips:  float = 0.0

    def __str__(self) -> str:
        status = "HEALTHY" if self.is_healthy else "UNHEALTHY"
        return f"Feed[{self.symbol}/{self.timeframe}] {status}: {self.reason}"


# ── Symbol Configuration ──────────────────────────────────────────────

@dataclass(frozen=True)
class SymbolConfig:
    """
    Static configuration for a trading instrument.
    Loaded from config/settings.yaml.
    """
    name:               str
    display_name:       str
    pip_size:           float    # e.g. 0.0001 for EURUSD
    pip_value_per_lot:  float    # USD per pip per standard lot
    min_lot:            float
    max_lot:            float
    lot_step:           float
    avg_spread_pips:    float
    max_spread_pips:    float

    def price_to_pips(self, price_distance: float) -> float:
        return price_distance / self.pip_size

    def pips_to_price(self, pips: float) -> float:
        return pips * self.pip_size


# ── Application Configuration ─────────────────────────────────────────

@dataclass
class RiskConfig:
    risk_per_trade_pct:         float = 1.0
    min_risk_per_trade_pct:     float = 0.5
    max_risk_per_trade_pct:     float = 2.0
    min_risk_reward_ratio:      float = 2.0
    target_risk_reward_ratio:   float = 3.0
    max_daily_loss_pct:         float = 3.0
    max_account_drawdown_pct:   float = 8.0
    drawdown_warning_pct:       float = 5.0
    max_simultaneous_trades:    int   = 3
    max_trades_per_symbol:      int   = 1
    max_spread_multiplier:      float = 2.5
    max_correlation_threshold:  float = 0.80


@dataclass
class AppConfig:
    """
    Aggregated application configuration.
    Populated by the ConfigLoader from YAML files + environment variables.
    """
    mode:                   str                        # paper | live | backtest
    symbols:                list[SymbolConfig]
    timeframes:             list[str]
    candle_history_count:   int
    poll_intervals:         dict[str, int]
    risk:                   RiskConfig
    active_broker:          str
    database_url:           str
    log_level:              str
    log_to_file:            bool
    log_dir:                str

    def get_symbol_config(self, symbol: str) -> Optional[SymbolConfig]:
        """Look up symbol configuration by name."""
        for s in self.symbols:
            if s.name == symbol:
                return s
        return None
