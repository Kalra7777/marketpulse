"""WebSocket connection management with reconnection and health monitoring."""
import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Callable, Optional
from websockets.asyncio.client import connect as ws_connect, ClientConnection
from websockets.exceptions import WebSocketException
from typing import Callable, Awaitable

logger = logging.getLogger(__name__)

# Default connector - can be overridden for testing
_connect_func: Callable[..., Awaitable[ClientConnection]] = ws_connect


def set_connector(func: Callable[..., Awaitable[ClientConnection]]) -> None:
    """Set custom connector for testing."""
    global _connect_func
    _connect_func = func


def get_connector() -> Callable[..., Awaitable[ClientConnection]]:
    """Get current connector function."""
    return _connect_func


@dataclass
class ConnectionConfig:
    url: str = "wss://ws-feed.exchange.coinbase.com"
    open_timeout: float = 15.0
    close_timeout: float = 5.0
    max_size: int = 1048576
    max_retries: int = 5
    base_backoff: float = 1.0
    max_backoff: float = 60.0
    backoff_multiplier: float = 2.0
    heartbeat_interval: float = 30.0
    stale_threshold: float = 60.0


@dataclass
class ConnectionState:
    connected: bool = False
    last_message_time: float = 0.0
    connection_time: float = 0.0
    retry_count: int = 0
    total_reconnects: int = 0
    last_error: Optional[str] = None


class StaleFeedError(Exception):
    """Raised when no messages received within stale_threshold."""
    pass


class MaxRetriesExceeded(Exception):
    """Raised when max reconnection attempts exceeded."""
    pass


class ConnectionManager:
    """Manages WebSocket connection with automatic reconnection."""

    def __init__(self, config: Optional[ConnectionConfig] = None):
        self.config = config or ConnectionConfig()
        self.state = ConnectionState()
        self._ws: Optional[ClientConnection] = None
        self._receive_task: Optional[asyncio.Task] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._message_queue: asyncio.Queue = asyncio.Queue()
        self._shutdown = asyncio.Event()
        self._connected_event = asyncio.Event()
        # Incremented whenever a connection is superseded, so loops from an
        # old socket can tell they are stale and must not touch shared state.
        self._generation = 0
        self._has_connected = False

    async def connect(self, subscription_message: dict) -> None:
        """Establish connection and send subscription.

        Safe to call again to reconnect: any previous receive/monitor
        tasks are cancelled and the previous socket is closed first, so
        exactly one receiver and one monitor are ever live. A successful
        call after the first increments ``state.total_reconnects``.
        """
        if self._shutdown.is_set():
            return
        await self._stop_connection_tasks()
        await self._connect_with_retry(subscription_message)

    async def _stop_connection_tasks(self) -> None:
        """Cancel the current receive/monitor tasks and close the socket.

        Bumping the generation first means a superseded loop that wakes
        up before cancellation lands cannot queue messages or flip the
        shared connection state for its replacement.
        """
        self._generation += 1
        current = asyncio.current_task()
        tasks = [
            task
            for task in (self._receive_task, self._monitor_task)
            if task is not None and task is not current and not task.done()
        ]
        self._receive_task = None
        self._monitor_task = None
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._ws is not None:
            ws, self._ws = self._ws, None
            try:
                await asyncio.wait_for(ws.close(), timeout=self.config.close_timeout)
            except Exception:
                pass
        self.state.connected = False
        self._connected_event.clear()

    async def _connect_with_retry(self, subscription_message: dict) -> None:
        last_exception = None
        connector = get_connector()
        for attempt in range(self.config.max_retries + 1):
            if self._shutdown.is_set():
                return

            try:
                self._ws = await connector(
                    self.config.url,
                    open_timeout=self.config.open_timeout,
                    close_timeout=self.config.close_timeout,
                    max_size=self.config.max_size
                )
                await self._ws.send(__import__('json').dumps(subscription_message))
                if self._has_connected:
                    self.state.total_reconnects += 1
                self._has_connected = True
                self.state.connected = True
                self.state.connection_time = time.monotonic()
                self.state.last_message_time = 0.0
                self.state.retry_count = 0
                self.state.last_error = None
                self._connected_event.set()
                logger.info("WebSocket connected successfully")

                # Start message receiver and health monitor, bound to this
                # socket/generation so a later reconnect supersedes them.
                generation = self._generation
                self._receive_task = asyncio.create_task(
                    self._receive_loop(self._ws, generation)
                )
                self._monitor_task = asyncio.create_task(
                    self._health_monitor(self._ws, generation)
                )
                return

            except Exception as e:
                if self._ws is not None:
                    ws, self._ws = self._ws, None
                    try:
                        await asyncio.wait_for(
                            ws.close(), timeout=self.config.close_timeout
                        )
                    except Exception:
                        pass
                last_exception = e
                self.state.retry_count = attempt + 1
                self.state.last_error = str(e)
                self.state.connected = False
                self._connected_event.clear()

                if attempt < self.config.max_retries:
                    backoff = min(
                        self.config.base_backoff * (self.config.backoff_multiplier ** attempt),
                        self.config.max_backoff
                    )
                    logger.warning(f"Connection failed (attempt {attempt + 1}/{self.config.max_retries}): {e}. Retrying in {backoff:.1f}s...")
                    await asyncio.sleep(backoff)
                else:
                    logger.error(f"Max retries ({self.config.max_retries}) exceeded")

        raise MaxRetriesExceeded(f"Failed to connect after {self.config.max_retries} retries") from last_exception

    async def _receive_loop(self, ws, generation: int) -> None:
        """Continuously receive messages from one WebSocket generation."""
        try:
            async for message in ws:
                if self._shutdown.is_set() or generation != self._generation:
                    break
                self.state.last_message_time = time.monotonic()
                await self._message_queue.put(message)
        except WebSocketException as e:
            if generation == self._generation:
                logger.warning(f"WebSocket receive error: {e}")
                self.state.connected = False
                self._connected_event.clear()
        except Exception as e:
            if generation == self._generation:
                logger.error(f"Unexpected receive error: {e}")
                self.state.connected = False
                self._connected_event.clear()

    async def _health_monitor(self, ws, generation: int) -> None:
        """Monitor one connection generation and detect stale feeds."""
        while not self._shutdown.is_set() and generation == self._generation:
            await asyncio.sleep(self.config.heartbeat_interval)

            if self._shutdown.is_set() or generation != self._generation:
                break

            if self.state.connected:
                now = time.monotonic()
                # Check if stale based on last message OR connection time if no messages yet
                if self.state.last_message_time > 0:
                    elapsed = now - self.state.last_message_time
                else:
                    elapsed = now - self.state.connection_time

                if elapsed > self.config.stale_threshold:
                    logger.error(f"Stale feed detected: no messages for {elapsed:.1f}s")
                    # Mark as unhealthy, will trigger reconnection in collect()
                    self.state.connected = False
                    self._connected_event.clear()
                    # Close this generation's socket to stop its receive loop
                    try:
                        await ws.close()
                    except Exception:
                        pass

    async def receive(self) -> Optional[str]:
        """Receive next message from queue."""
        try:
            return await asyncio.wait_for(self._message_queue.get(), timeout=0.1)
        except asyncio.TimeoutError:
            return None

    async def wait_connected(self, timeout: Optional[float] = None) -> bool:
        """Wait until connected or timeout."""
        try:
            await asyncio.wait_for(self._connected_event.wait(), timeout)
            return self.state.connected
        except asyncio.TimeoutError:
            return False

    def is_healthy(self) -> bool:
        """Check if connection is healthy."""
        if not self.state.connected:
            return False
        if self.state.last_message_time == 0:
            return True  # Just connected, no messages yet
        elapsed = time.monotonic() - self.state.last_message_time
        return elapsed < self.config.stale_threshold

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()
        return False

    def get_state(self) -> ConnectionState:
        """Get current connection state."""
        return ConnectionState(
            connected=self.state.connected,
            last_message_time=self.state.last_message_time,
            retry_count=self.state.retry_count,
            total_reconnects=self.state.total_reconnects,
            last_error=self.state.last_error
        )

    async def close(self) -> None:
        """Gracefully close connection. Safe to call more than once."""
        self._shutdown.set()
        await self._stop_connection_tasks()
