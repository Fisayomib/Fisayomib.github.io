"""
Unit tests for CandleStore.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from datetime import datetime, timezone, timedelta

import pytest

from core.data.candle_store import CandleStore
from core.models import Candle
from tests.fixtures.sample_candles import make_candle, make_candle_sequence


class TestCandleStoreBasic:
    """Basic CRUD operations."""

    def test_store_starts_empty(self):
        store = CandleStore()
        assert store.count("EURUSD", "M15") == 0
        assert store.get_last_candle("EURUSD", "M15") is None

    def test_add_single_candle(self):
        store = CandleStore()
        candle = make_candle()
        store.add_candle("EURUSD", "M15", candle)
        assert store.count("EURUSD", "M15") == 1

    def test_get_last_candle_returns_newest(self):
        store = CandleStore()
        candles = make_candle_sequence(count=5)
        store.store_candles("EURUSD", "M15", candles)
        last = store.get_last_candle("EURUSD", "M15")
        assert last == candles[-1]

    def test_duplicate_timestamp_not_added(self):
        store = CandleStore()
        candle = make_candle()
        store.add_candle("EURUSD", "M15", candle)
        result = store.add_candle("EURUSD", "M15", candle)   # same timestamp
        assert result is False
        assert store.count("EURUSD", "M15") == 1

    def test_different_symbols_are_independent(self):
        store = CandleStore()
        store.add_candle("EURUSD", "M15", make_candle(symbol="EURUSD"))
        store.add_candle("GBPUSD", "M15", make_candle(symbol="GBPUSD"))
        assert store.count("EURUSD", "M15") == 1
        assert store.count("GBPUSD", "M15") == 1

    def test_different_timeframes_are_independent(self):
        store = CandleStore()
        store.add_candle("EURUSD", "M15", make_candle(timeframe="M15"))
        store.add_candle("EURUSD", "H1",  make_candle(timeframe="H1"))
        assert store.count("EURUSD", "M15") == 1
        assert store.count("EURUSD", "H1") == 1


class TestCandleStoreBulkLoad:
    """Bulk loading via store_candles."""

    def test_bulk_load_returns_count_added(self):
        store = CandleStore()
        candles = make_candle_sequence(count=10)
        added = store.store_candles("EURUSD", "M15", candles)
        assert added == 10

    def test_bulk_load_skips_duplicates(self):
        store = CandleStore()
        candles = make_candle_sequence(count=5)
        store.store_candles("EURUSD", "M15", candles)
        # Load same candles again
        added = store.store_candles("EURUSD", "M15", candles)
        assert added == 0
        assert store.count("EURUSD", "M15") == 5

    def test_bulk_load_sorts_chronologically(self):
        store = CandleStore()
        candles = make_candle_sequence(count=5)
        # Shuffle and reload
        shuffled = [candles[4], candles[0], candles[2], candles[1], candles[3]]
        store.store_candles("EURUSD", "M15", shuffled)
        retrieved = store.get_last_n_candles("EURUSD", "M15", 5)
        timestamps = [c.timestamp for c in retrieved]
        assert timestamps == sorted(timestamps)


class TestCandleStoreRetrieval:
    """Retrieval operations."""

    def test_get_last_n_candles(self):
        store = CandleStore()
        candles = make_candle_sequence(count=20)
        store.store_candles("EURUSD", "M15", candles)
        last5 = store.get_last_n_candles("EURUSD", "M15", 5)
        assert len(last5) == 5
        assert last5[-1] == candles[-1]

    def test_get_last_n_returns_all_if_fewer_available(self):
        store = CandleStore()
        candles = make_candle_sequence(count=3)
        store.store_candles("EURUSD", "M15", candles)
        result = store.get_last_n_candles("EURUSD", "M15", 10)
        assert len(result) == 3

    def test_has_sufficient_data_true(self):
        store = CandleStore()
        store.store_candles("EURUSD", "M15", make_candle_sequence(count=50))
        assert store.has_sufficient_data("EURUSD", "M15", 50) is True

    def test_has_sufficient_data_false(self):
        store = CandleStore()
        store.store_candles("EURUSD", "M15", make_candle_sequence(count=10))
        assert store.has_sufficient_data("EURUSD", "M15", 50) is False


class TestCandleStoreDataFrame:
    """DataFrame conversion."""

    def test_to_dataframe_basic(self):
        store = CandleStore()
        candles = make_candle_sequence(count=10)
        store.store_candles("EURUSD", "M15", candles)
        df = store.to_dataframe("EURUSD", "M15")
        assert len(df) == 10
        assert list(df.columns) == ["open", "high", "low", "close", "volume", "spread"]

    def test_to_dataframe_empty(self):
        store = CandleStore()
        df = store.to_dataframe("EURUSD", "M15")
        assert len(df) == 0

    def test_to_dataframe_n_limit(self):
        store = CandleStore()
        store.store_candles("EURUSD", "M15", make_candle_sequence(count=100))
        df = store.to_dataframe("EURUSD", "M15", n=20)
        assert len(df) == 20


class TestCandleStoreMaxLen:
    """Memory bounds enforcement."""

    def test_max_candles_respected(self):
        store = CandleStore(max_candles=10)
        candles = make_candle_sequence(count=20)
        store.store_candles("EURUSD", "M15", candles)
        assert store.count("EURUSD", "M15") == 10

    def test_oldest_candles_evicted(self):
        store = CandleStore(max_candles=5)
        candles = make_candle_sequence(count=10)
        store.store_candles("EURUSD", "M15", candles)
        # Should have the 5 most recent
        retrieved = store.get_last_n_candles("EURUSD", "M15", 5)
        assert retrieved[-1] == candles[-1]
        assert retrieved[0] == candles[5]
