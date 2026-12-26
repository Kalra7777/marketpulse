"""Reconnect task-leak regression tests (hardening backlog item 1).

A second ``connect()`` must cancel the previous receive/monitor tasks and
close the previous socket instead of leaving duplicate receivers feeding
the same queue, and ``total_reconnects`` must count successful
reconnections only.
"""
import asyncio

import pytest

from marketpulse.connection import (
    ConnectionConfig,
    ConnectionManager,
    MaxRetriesExceeded,
    get_connector,
    set_connector,
)

SUBSCRIPTION = {"type": "subscribe", "product_ids": ["BTC-USD"], "channels": ["ticker"]}


class FakeWebSocket:
    """Socket that yields its messages, then stays open until cancelled."""

    def __init__(self, messages=None, delay=0.0):
        self.messages = list(messages or [])
        self.delay = delay
        self.sent = None
        self.closed = False
        self._index = 0

    async def send(self, message):
        self.sent = message

    async def close(self):
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self._index < len(self.messages):
            message = self.messages[self._index]
            self._index += 1
            return message
        await asyncio.sleep(10)
        raise StopAsyncIteration


def make_manager(sockets, **config_kwargs):
    """Manager whose connector hands out ``sockets`` (or raises) in order."""
    queue = list(sockets)

    async def connector(*args, **kwargs):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    config_kwargs.setdefault("heartbeat_interval", 60.0)
    config_kwargs.setdefault("stale_threshold", 60.0)
    config_kwargs.setdefault("base_backoff", 0.01)
    config_kwargs.setdefault("max_backoff", 0.01)
    return ConnectionManager(ConnectionConfig(**config_kwargs)), connector


@pytest.fixture
def restore_connector():
    original = get_connector()
    yield
    set_connector(original)


@pytest.mark.asyncio
async def test_second_connect_cancels_previous_tasks(restore_connector):
    first = FakeWebSocket()
    second = FakeWebSocket(messages=["fresh"])
    manager, connector = make_manager([first, second])
    set_connector(connector)
    try:
        await manager.connect(SUBSCRIPTION)
        first_receive = manager._receive_task
        first_monitor = manager._monitor_task
        assert manager.state.total_reconnects == 0

        await manager.connect(SUBSCRIPTION)

        assert first_receive.done()
        assert first_monitor.done()
        assert first.closed is True
        assert manager._receive_task is not first_receive
        assert manager._monitor_task is not first_monitor
        assert not manager._receive_task.done()
        assert not manager._monitor_task.done()
        assert manager.state.connected is True
        assert manager.state.total_reconnects == 1
        assert manager.get_state().total_reconnects == 1
        assert await manager.receive() == "fresh"
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_total_reconnects_counts_successful_reconnects_only(restore_connector):
    # A failed attempt before the first success is a retry, not a reconnect.
    manager, connector = make_manager(
        [ConnectionError("boom"), FakeWebSocket(), FakeWebSocket(), FakeWebSocket()],
        max_retries=3,
    )
    set_connector(connector)
    try:
        await manager.connect(SUBSCRIPTION)
        assert manager.state.total_reconnects == 0

        await manager.connect(SUBSCRIPTION)
        assert manager.state.total_reconnects == 1

        await manager.connect(SUBSCRIPTION)
        assert manager.state.total_reconnects == 2
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_superseded_socket_never_queues_messages(restore_connector):
    stale = FakeWebSocket(messages=["stale"], delay=0.05)
    fresh = FakeWebSocket(messages=["fresh"])
    manager, connector = make_manager([stale, fresh])
    set_connector(connector)
    try:
        await manager.connect(SUBSCRIPTION)
        await manager.connect(SUBSCRIPTION)

        assert await manager.receive() == "fresh"
        # Give the superseded receiver time to (incorrectly) deliver.
        await asyncio.sleep(0.1)
        assert await manager.receive() is None
        assert manager.state.connected is True
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_failed_reconnect_stops_old_tasks(restore_connector):
    first = FakeWebSocket()
    manager, connector = make_manager(
        [first, ConnectionError("down"), ConnectionError("still down")],
        max_retries=1,
    )
    set_connector(connector)
    try:
        await manager.connect(SUBSCRIPTION)
        first_receive = manager._receive_task
        first_monitor = manager._monitor_task

        with pytest.raises(MaxRetriesExceeded):
            await manager.connect(SUBSCRIPTION)

        assert first_receive.done()
        assert first_monitor.done()
        assert first.closed is True
        assert manager._receive_task is None
        assert manager._monitor_task is None
        assert manager.state.connected is False
        # The reconnect never succeeded, so it is not counted.
        assert manager.state.total_reconnects == 0
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_close_after_reconnect_is_idempotent(restore_connector):
    first = FakeWebSocket()
    second = FakeWebSocket()
    manager, connector = make_manager([first, second])
    set_connector(connector)

    await manager.connect(SUBSCRIPTION)
    await manager.connect(SUBSCRIPTION)
    receive_task = manager._receive_task
    monitor_task = manager._monitor_task

    await manager.close()
    await manager.close()

    assert receive_task.done()
    assert monitor_task.done()
    assert second.closed is True
    assert manager.state.connected is False
    assert manager.state.total_reconnects == 1
