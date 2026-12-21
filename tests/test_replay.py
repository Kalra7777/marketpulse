"""Offline tests for deterministic replay (Day 4). No internet required."""

import asyncio
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

from marketpulse.replay import ReplayConfig, load_events, main, planned_delays, replay, replay_async

SCHEMA = """
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    event_type TEXT NOT NULL,
    product_id TEXT,
    sequence INTEGER,
    trade_id INTEGER,
    raw_json TEXT NOT NULL
);
"""

BASE = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)


def envelope(offset_seconds, product="BTC-USD", event_type="ticker", trade_id=1):
    received = BASE + timedelta(seconds=offset_seconds)
    return {
        "received_at": received.isoformat(),
        "event": {"type": event_type, "product_id": product, "trade_id": trade_id},
    }


class ReplayTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "marketpulse.db"
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(SCHEMA)
        self.addCleanup(self.tmp.cleanup)

    def insert(self, env):
        event = env["event"]
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "INSERT INTO events (received_at, event_type, product_id, trade_id, raw_json)"
                " VALUES (?, ?, ?, ?, ?)",
                (env["received_at"], event["type"], event.get("product_id"),
                 event.get("trade_id"), json.dumps(env)),
            )

    def seed(self):
        # Inserted out of order on purpose: replay order must come from
        # received_at (then id), not insertion order alone.
        self.insert(envelope(4, trade_id=3))
        self.insert(envelope(0, trade_id=1))
        self.insert(envelope(2, product="ETH-USD", trade_id=2))
        self.insert(envelope(2, event_type="heartbeat", trade_id=None))


class TestLoadEvents(ReplayTestCase):
    def test_deterministic_order(self):
        self.seed()
        events = load_events(ReplayConfig(db_path=self.db))
        self.assertEqual([e["event"]["trade_id"] for e in events], [1, 2, None, 3])

    def test_product_and_type_filters(self):
        self.seed()
        btc = load_events(ReplayConfig(db_path=self.db, product_id="BTC-USD"))
        self.assertEqual(len(btc), 3)
        ticks = load_events(ReplayConfig(db_path=self.db, event_type="ticker"))
        self.assertEqual(len(ticks), 3)

    def test_time_range_and_limit(self):
        self.seed()
        window = load_events(ReplayConfig(
            db_path=self.db, start=BASE + timedelta(seconds=2),
            end=BASE + timedelta(seconds=2)))
        self.assertEqual(len(window), 2)
        limited = load_events(ReplayConfig(db_path=self.db, limit=2))
        self.assertEqual(len(limited), 2)


class TestDelays(ReplayTestCase):
    def test_speed_scaling_and_cap(self):
        events = [envelope(0), envelope(2), envelope(12)]
        self.assertEqual(planned_delays(events, speed=1.0, max_delay=5.0), [0.0, 2.0, 5.0])
        self.assertEqual(planned_delays(events, speed=10.0, max_delay=5.0), [0.0, 0.2, 1.0])

    def test_speed_zero_never_sleeps(self):
        events = [envelope(0), envelope(100)]
        self.assertEqual(planned_delays(events, speed=0, max_delay=5.0), [0.0, 0.0])

    def test_invalid_config_rejected(self):
        with self.assertRaises(ValueError):
            ReplayConfig(db_path=self.db, speed=-1)
        with self.assertRaises(ValueError):
            ReplayConfig(db_path=self.db, limit=0)


class TestReplay(ReplayTestCase):
    def test_replay_sleeps_scaled_gaps(self):
        self.seed()
        slept = []
        events = list(replay(ReplayConfig(db_path=self.db, speed=2.0),
                             sleep=slept.append))
        self.assertEqual(len(events), 4)
        self.assertEqual(slept, [1.0, 1.0])  # 2s gaps at 2x; same-instant gap is 0

    def test_replay_async(self):
        self.seed()
        slept = []

        async def fake_sleep(delay):
            slept.append(delay)

        async def collect():
            return [e async for e in replay_async(
                ReplayConfig(db_path=self.db, speed=0), sleep=fake_sleep)]

        events = asyncio.run(collect())
        self.assertEqual(len(events), 4)
        self.assertEqual(slept, [])

    def test_cli_prints_jsonl_and_summary(self):
        self.seed()
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main(["--db", str(self.db), "--speed", "0", "--product", "BTC-USD"])
        self.assertEqual(rc, 0)
        lines = out.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 4)  # 3 events + summary
        self.assertEqual(json.loads(lines[0])["event"]["trade_id"], 1)
        self.assertIn("Replayed 3 events", lines[-1])


if __name__ == "__main__":
    unittest.main()
