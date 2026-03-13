"""
Unit tests for the EventBus.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import asyncio

import pytest
import pytest_asyncio

from core.data.event_bus import EventBus, EventTopic


@pytest.mark.asyncio
class TestEventBusSubscribePublish:
    async def test_single_subscriber_receives_event(self):
        bus = EventBus()
        received = []

        async def handler(data):
            received.append(data)

        bus.subscribe(EventTopic.CANDLE_CLOSED, handler)
        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {"symbol": "EURUSD"})

        assert len(received) == 1
        assert received[0]["symbol"] == "EURUSD"

    async def test_multiple_subscribers_all_receive(self):
        bus = EventBus()
        calls = []

        async def handler_a(data): calls.append("A")
        async def handler_b(data): calls.append("B")

        bus.subscribe(EventTopic.CANDLE_CLOSED, handler_a)
        bus.subscribe(EventTopic.CANDLE_CLOSED, handler_b)
        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {})

        assert "A" in calls
        assert "B" in calls

    async def test_different_topics_isolated(self):
        bus = EventBus()
        received_closed = []
        received_invalid = []

        async def on_closed(data): received_closed.append(data)
        async def on_invalid(data): received_invalid.append(data)

        bus.subscribe(EventTopic.CANDLE_CLOSED, on_closed)
        bus.subscribe(EventTopic.CANDLE_INVALID, on_invalid)

        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {"x": 1})
        assert len(received_closed) == 1
        assert len(received_invalid) == 0

    async def test_no_subscribers_does_not_error(self):
        bus = EventBus()
        # Should not raise
        count = await bus.publish_and_wait(EventTopic.SYSTEM_ERROR, {"error": "test"})
        assert count == 0

    async def test_handler_exception_does_not_crash_bus(self):
        bus = EventBus()
        good_received = []

        async def bad_handler(data):
            raise ValueError("Intentional test error")

        async def good_handler(data):
            good_received.append(data)

        bus.subscribe(EventTopic.CANDLE_CLOSED, bad_handler)
        bus.subscribe(EventTopic.CANDLE_CLOSED, good_handler)

        # Should not raise — bad handler exception is caught internally
        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {"test": True})

        # Good handler should still have been called
        assert len(good_received) == 1

    async def test_unsubscribe(self):
        bus = EventBus()
        received = []

        async def handler(data): received.append(data)

        bus.subscribe(EventTopic.CANDLE_CLOSED, handler)
        bus.unsubscribe(EventTopic.CANDLE_CLOSED, handler)
        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {})

        assert len(received) == 0

    async def test_topic_string_and_enum_equivalent(self):
        bus = EventBus()
        received = []

        async def handler(data): received.append(data)

        bus.subscribe("candle.closed", handler)   # String form
        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {})  # Enum form
        assert len(received) == 1

    async def test_stats_track_publish_count(self):
        bus = EventBus()
        async def handler(data): pass

        bus.subscribe(EventTopic.CANDLE_CLOSED, handler)

        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {})
        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {})
        await bus.publish_and_wait(EventTopic.CANDLE_CLOSED, {})

        stats = bus.stats
        assert stats["publish_counts"]["candle.closed"] == 3
