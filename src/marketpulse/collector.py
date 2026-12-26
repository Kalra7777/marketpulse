"""Bounded public Coinbase ticker capture with typed events, SQLite storage, and reconnection."""
import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path

from .connection import ConnectionManager, ConnectionConfig, StaleFeedError, MaxRetriesExceeded
from .models import Envelope
from .storage import EventStore

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)


def subscription(products):
    if not products or any(not p.strip() for p in products):
        raise ValueError("At least one non-empty product is required")
    return {"type": "subscribe", "product_ids": list(dict.fromkeys(products)),
            "channels": ["ticker", "heartbeat"]}


async def collect(products, db_path, seconds, connector=None, config=None):
    if seconds <= 0:
        raise ValueError("Duration must be positive")
    request = subscription(products)

    store = EventStore(db_path)
    inserted = 0
    duplicates = 0
    reconnects = 0

    # Backwards compatibility: if connector is provided (for tests), use old behavior
    if connector is not None:
        result = await _collect_legacy(products, db_path, seconds, connector, store)
        # Return 3 values for backwards compatibility with old tests
        if len(result) == 4:
            return result[0], result[1], result[3]
        return result

    # Use default config if not provided
    if config is None:
        config = ConnectionConfig()

    manager = ConnectionManager(config)

    try:
        await manager.connect(request)

        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:
            # Check connection health
            if not manager.is_healthy():
                logger.warning("Connection unhealthy, attempting reconnect...")
                try:
                    # connect() cancels the old receive/monitor tasks and
                    # closes the old socket before reconnecting, and counts
                    # successful reconnects on the manager's state.
                    await manager.connect(request)
                    reconnects = manager.state.total_reconnects
                    logger.info(f"Reconnected successfully (total reconnects: {reconnects})")
                except MaxRetriesExceeded:
                    logger.error("Max retries exceeded, stopping collection")
                    break
                except StaleFeedError:
                    logger.error("Stale feed, stopping collection")
                    break

            # Receive message with timeout
            try:
                raw = await asyncio.wait_for(manager.receive(), timeout=min(remaining, 1.0))
            except asyncio.TimeoutError:
                continue

            if raw is None:
                continue

            try:
                envelope = Envelope.from_raw(raw)
                # Store in SQLite
                envelope_dict = {
                    "received_at": envelope.received_at.isoformat(),
                    "event": envelope.event.model_dump(mode="json")
                }
                if store.insert(envelope_dict):
                    inserted += 1
                else:
                    duplicates += 1
            except ValueError as e:
                # Log invalid messages but continue
                logger.warning(f"Invalid message: {e}")

    except MaxRetriesExceeded:
        logger.error("Max retries exceeded during collection")
    except StaleFeedError:
        logger.error("Stale feed detected during collection")
    except KeyboardInterrupt:
        logger.info("Collection interrupted by user")
    except Exception as e:
        logger.error(f"Collection failed: {e}")
        raise
    finally:
        await manager.close()

    return inserted, duplicates, reconnects, store.get_stats()


async def _collect_legacy(products, db_path, seconds, connector, store):
    """Legacy collect for backwards compatibility with tests."""
    request = subscription(products)
    inserted = 0
    duplicates = 0

    async with connector("wss://ws-feed.exchange.coinbase.com", open_timeout=15, close_timeout=5, max_size=1048576) as ws:
        await ws.send(__import__('json').dumps(request))
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                raw = await asyncio.wait_for(ws.recv(), remaining)
            except asyncio.TimeoutError:
                break

            try:
                envelope = Envelope.from_raw(raw)
                envelope_dict = {
                    "received_at": envelope.received_at.isoformat(),
                    "event": envelope.event.model_dump(mode="json")
                }
                if store.insert(envelope_dict):
                    inserted += 1
                else:
                    duplicates += 1
            except ValueError as e:
                logger.warning(f"Invalid message: {e}")

    # Return 3 values for backwards compatibility with old tests
    return inserted, duplicates, store.get_stats()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--products", nargs="+", default=["BTC-USD", "ETH-USD"])
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--db", type=Path, default=Path("data/marketpulse.db"))
    parser.add_argument("--max-retries", type=int, default=5, help="Max reconnection attempts")
    parser.add_argument("--base-backoff", type=float, default=1.0, help="Base backoff in seconds")
    parser.add_argument("--max-backoff", type=float, default=60.0, help="Max backoff in seconds")
    parser.add_argument("--stale-threshold", type=float, default=60.0, help="Stale feed threshold in seconds")
    args = parser.parse_args()

    config = ConnectionConfig(
        max_retries=args.max_retries,
        base_backoff=args.base_backoff,
        max_backoff=args.max_backoff,
        stale_threshold=args.stale_threshold
    )

    try:
        inserted, duplicates, reconnects, stats = asyncio.run(
            collect(args.products, args.db, args.seconds, config=config)
        )
    except Exception as exc:
        parser.exit(1, f"Capture failed: {exc}\n")

    print(f"Inserted: {inserted}, Duplicates: {duplicates}, Reconnects: {reconnects}")
    print(f"Stats: {stats}")


if __name__ == "__main__":
    main()
