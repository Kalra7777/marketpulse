"""Deterministic replay of stored MarketPulse events.

Day 4: read events back from SQLite in the exact order they were received
(received_at, then insertion id as tie-breaker) and re-emit them with the
original inter-event timing scaled by a speed multiplier.

- speed = 1.0  -> real time
- speed = 10.0 -> ten times faster than real time
- speed = 0    -> as fast as possible (no sleeping)

The first event is always emitted immediately. Delays are derived only from
the stored received_at timestamps, so replaying the same database at the
same speed always produces the same sequence with the same relative timing:
that is what makes it deterministic and testable offline.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator, Callable, Iterator, Optional


@dataclass(frozen=True)
class ReplayConfig:
    db_path: Path
    speed: float = 1.0
    product_id: Optional[str] = None
    event_type: Optional[str] = None
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    limit: Optional[int] = None
    max_delay: float = 5.0  # cap any single gap, seconds (after scaling)

    def __post_init__(self) -> None:
        if self.speed < 0:
            raise ValueError("speed must be >= 0 (0 means as fast as possible)")
        if self.limit is not None and self.limit <= 0:
            raise ValueError("limit must be positive")
        if self.max_delay < 0:
            raise ValueError("max_delay must be >= 0")
        if self.start and self.end and self.end < self.start:
            raise ValueError("end must not be before start")


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def load_events(config: ReplayConfig) -> list[dict]:
    """Load matching envelopes in deterministic replay order."""
    clauses: list[str] = []
    params: list = []
    if config.product_id:
        clauses.append("product_id = ?")
        params.append(config.product_id)
    if config.event_type:
        clauses.append("event_type = ?")
        params.append(config.event_type)
    if config.start:
        clauses.append("received_at >= ?")
        params.append(config.start.isoformat())
    if config.end:
        clauses.append("received_at <= ?")
        params.append(config.end.isoformat())

    sql = "SELECT received_at, raw_json FROM events"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY received_at ASC, id ASC"
    if config.limit:
        sql += " LIMIT ?"
        params.append(config.limit)

    # Read-only connection: replay must never mutate the captured data.
    uri = f"{Path(config.db_path).resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [json.loads(raw) for _received_at, raw in rows]


def planned_delays(events: list[dict], speed: float, max_delay: float) -> list[float]:
    """Delay before each event, derived purely from received_at timestamps."""
    if not events or speed == 0:
        return [0.0] * len(events)
    delays = [0.0]
    previous = _parse_ts(events[0]["received_at"])
    for event in events[1:]:
        current = _parse_ts(event["received_at"])
        gap = max(0.0, (current - previous).total_seconds())
        delays.append(min(gap / speed, max_delay))
        previous = current
    return delays


def replay(
    config: ReplayConfig,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[dict]:
    """Yield stored envelopes in order, sleeping scaled gaps between them."""
    events = load_events(config)
    for delay, event in zip(planned_delays(events, config.speed, config.max_delay), events):
        if delay > 0:
            sleep(delay)
        yield event


async def replay_async(
    config: ReplayConfig,
    sleep: Callable[[float], object] = asyncio.sleep,
) -> AsyncIterator[dict]:
    """Async version of replay(), for later FastAPI/dashboard use."""
    events = load_events(config)
    for delay, event in zip(planned_delays(events, config.speed, config.max_delay), events):
        if delay > 0:
            await sleep(delay)  # type: ignore[operator]
        yield event


def _parse_cli_ts(value: str) -> datetime:
    try:
        return _parse_ts(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid ISO timestamp: {value}") from exc


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/marketpulse.db"))
    parser.add_argument("--speed", type=float, default=1.0,
                        help="replay speed multiplier; 0 = as fast as possible")
    parser.add_argument("--product", dest="product_id", default=None)
    parser.add_argument("--event-type", default=None)
    parser.add_argument("--from", dest="start", type=_parse_cli_ts, default=None)
    parser.add_argument("--to", dest="end", type=_parse_cli_ts, default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--max-delay", type=float, default=5.0,
                        help="cap any single scaled gap, in seconds")
    args = parser.parse_args(argv)

    config = ReplayConfig(
        db_path=args.db,
        speed=args.speed,
        product_id=args.product_id,
        event_type=args.event_type,
        start=args.start,
        end=args.end,
        limit=args.limit,
        max_delay=args.max_delay,
    )
    count = 0
    started = time.monotonic()
    for event in replay(config):
        print(json.dumps(event))
        count += 1
    elapsed = time.monotonic() - started
    print(f"Replayed {count} events at {args.speed}x in {elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
