"""Tests for connection manager."""
import asyncio
import pytest
import pytest_asyncio
from marketpulse.connection import (
    ConnectionManager, ConnectionConfig, ConnectionState,
    StaleFeedError, MaxRetriesExceeded, set_connector, get_connector
)


class FakeWebSocket:
    """Fake WebSocket for testing."""
    def __init__(self, messages=None, should_fail=False):
        self.messages = messages or []
        self.should_fail = should_fail
        self.sent = None
        self.closed = False
        self._iter_index = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def send(self, message):
        self.sent = message

    async def close(self):
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._iter_index < len(self.messages):
            msg = self.messages[self._iter_index]
            self._iter_index += 1
            return msg
        if self.should_fail:
            from websockets.exceptions import WebSocketException
            raise WebSocketException("Simulated failure")
        await asyncio.sleep(10)
        raise StopAsyncIteration


def test_connection_config_defaults():
    config = ConnectionConfig()
    assert config.max_retries == 5
    assert config.base_backoff == 1.0
    assert config.max_backoff == 60.0
    assert config.stale_threshold == 60.0


def test_connection_state():
    state = ConnectionState()
    assert state.connected is False
    assert state.retry_count == 0
    assert state.total_reconnects == 0


@pytest.mark.asyncio
async def test_successful_connection():
    """Test successful connection and message receipt."""
    messages = [
        '{"type":"ticker","trade_id":1,"price":"100","size":"0.1","bid":"99","ask":"101","volume":"1000","open_24h":"90","low_24h":"80","high_24h":"110","low_52w":"50","high_52w":"150","price_change_24h":"10","price_percent_change_24h":"10","product_id":"BTC-USD","sequence":1,"time":"2024-01-15T10:30:00.123456Z"}'
    ]

    original_connector = get_connector()

    async def mock_connect(*args, **kwargs):
        return FakeWebSocket(messages=messages.copy())

    set_connector(mock_connect)

    try:
        config = ConnectionConfig(max_retries=0)
        manager = ConnectionManager(config)

        await manager.connect({"type": "subscribe", "product_ids": ["BTC-USD"], "channels": ["ticker"]})
        assert manager.state.connected is True

        msg = await manager.receive()
        assert msg is not None
        assert '"type":"ticker"' in msg
    finally:
        set_connector(original_connector)
        await manager.close()


@pytest.mark.asyncio
async def test_reconnection_on_failure():
    """Test reconnection with exponential backoff."""
    attempt = 0
    messages = [
        '{"type":"ticker","trade_id":1,"price":"100","size":"0.1","bid":"99","ask":"101","volume":"1000","open_24h":"90","low_24h":"80","high_24h":"110","low_52w":"50","high_52w":"150","price_change_24h":"10","price_percent_change_24h":"10","product_id":"BTC-USD","sequence":1,"time":"2024-01-15T10:30:00.123456Z"}'
    ]

    async def flaky_connector(*args, **kwargs):
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            # First attempt: raise connection error
            raise ConnectionError("Simulated connection failure")
        return FakeWebSocket(messages=messages.copy())

    original_connector = get_connector()
    set_connector(flaky_connector)

    try:
        config = ConnectionConfig(max_retries=3, base_backoff=0.01, max_backoff=0.1)
        manager = ConnectionManager(config)

        await manager.connect({"type": "subscribe", "product_ids": ["BTC-USD"], "channels": ["ticker"]})
        assert manager.state.connected is True
        assert manager.state.retry_count == 0  # Reset after success

        msg = await manager.receive()
        assert msg is not None
    finally:
        set_connector(original_connector)
        await manager.close()


@pytest.mark.asyncio
async def test_max_retries_exceeded():
    """Test MaxRetriesExceeded after all retries fail."""

    async def failing_connector(*args, **kwargs):
        raise ConnectionError("Simulated connection failure")

    original_connector = get_connector()
    set_connector(failing_connector)

    try:
        config = ConnectionConfig(max_retries=2, base_backoff=0.01, max_backoff=0.1)
        manager = ConnectionManager(config)

        with pytest.raises(MaxRetriesExceeded):
            await manager.connect({"type": "subscribe", "product_ids": ["BTC-USD"], "channels": ["ticker"]})
        assert manager.state.retry_count == 3  # initial + 2 retries
    finally:
        set_connector(original_connector)


@pytest.mark.asyncio
async def test_stale_feed_detection():
    """Test stale feed detection."""

    async def mock_connect(*args, **kwargs):
        return FakeWebSocket(messages=[])

    original_connector = get_connector()
    set_connector(mock_connect)

    try:
        config = ConnectionConfig(stale_threshold=0.1, heartbeat_interval=0.05)
        manager = ConnectionManager(config)

        await manager.connect({"type": "subscribe", "product_ids": ["BTC-USD"], "channels": ["ticker"]})
        assert manager.state.connected is True

        # Wait for stale detection
        await asyncio.sleep(0.3)

        # Connection should be marked as unhealthy (connected = False)
        assert not manager.state.connected
    finally:
        set_connector(original_connector)
        await manager.close()


@pytest.mark.asyncio
async def test_get_state():
    """Test getting connection state."""
    config = ConnectionConfig()
    manager = ConnectionManager(config)

    state = manager.get_state()
    assert isinstance(state, ConnectionState)
    assert state.connected is False
    assert state.retry_count == 0


@pytest.mark.asyncio
async def test_close():
    """Test graceful close."""
    config = ConnectionConfig()
    manager = ConnectionManager(config)

    # Should not raise
    await manager.close()
    assert manager.state.connected is False


@pytest.mark.asyncio
async def test_is_healthy():
    """Test is_healthy returns False when not connected."""
    config = ConnectionConfig()
    manager = ConnectionManager(config)
    assert manager.is_healthy() is False