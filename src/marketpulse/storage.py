"""SQLite storage for MarketPulse events."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional
import json


SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    event_type TEXT NOT NULL,
    product_id TEXT,
    sequence INTEGER,
    trade_id INTEGER,
    price TEXT,
    size TEXT,
    bid TEXT,
    ask TEXT,
    volume TEXT,
    open_24h TEXT,
    low_24h TEXT,
    high_24h TEXT,
    low_52w TEXT,
    high_52w TEXT,
    price_change_24h TEXT,
    price_percent_change_24h TEXT,
    last_trade_id INTEGER,
    raw_json TEXT NOT NULL,
    -- Unique constraint for deduplication: trade_id for tickers, (product_id, sequence) for heartbeats
    UNIQUE(event_type, product_id, trade_id, sequence)
);

CREATE INDEX IF NOT EXISTS idx_events_received_at ON events(received_at);
CREATE INDEX IF NOT EXISTS idx_events_product_id ON events(product_id);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type);
CREATE INDEX IF NOT EXISTS idx_events_sequence ON events(sequence);
"""


class EventStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def insert(self, envelope: dict) -> bool:
        """Insert an event envelope. Returns True if inserted, False if duplicate."""
        received_at = envelope.get("received_at")
        event = envelope.get("event", {})
        event_type = event.get("type")
        product_id = event.get("product_id")
        sequence = event.get("sequence")
        trade_id = event.get("trade_id")

        with self._conn() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO events (
                        received_at, event_type, product_id, sequence, trade_id,
                        price, size, bid, ask, volume, open_24h, low_24h, high_24h,
                        low_52w, high_52w, price_change_24h, price_percent_change_24h,
                        last_trade_id, raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        received_at,
                        event_type,
                        product_id,
                        sequence,
                        trade_id,
                        str(event.get("price")) if event.get("price") else None,
                        str(event.get("size")) if event.get("size") else None,
                        str(event.get("bid")) if event.get("bid") else None,
                        str(event.get("ask")) if event.get("ask") else None,
                        str(event.get("volume")) if event.get("volume") else None,
                        str(event.get("open_24h")) if event.get("open_24h") else None,
                        str(event.get("low_24h")) if event.get("low_24h") else None,
                        str(event.get("high_24h")) if event.get("high_24h") else None,
                        str(event.get("low_52w")) if event.get("low_52w") else None,
                        str(event.get("high_52w")) if event.get("high_52w") else None,
                        str(event.get("price_change_24h")) if event.get("price_change_24h") else None,
                        str(event.get("price_percent_change_24h")) if event.get("price_percent_change_24h") else None,
                        event.get("last_trade_id"),
                        json.dumps(envelope)
                    )
                )
                return True
            except sqlite3.IntegrityError:
                return False

    def insert_batch(self, envelopes: list[dict]) -> tuple[int, int]:
        """Insert multiple envelopes. Returns (inserted_count, duplicate_count)."""
        inserted = 0
        duplicates = 0
        for envelope in envelopes:
            if self.insert(envelope):
                inserted += 1
            else:
                duplicates += 1
        return inserted, duplicates

    def get_latest(self, product_id: str, limit: int = 100) -> list[dict]:
        with self._conn() as conn:
            cursor = conn.execute(
                "SELECT raw_json FROM events WHERE product_id = ? ORDER BY received_at DESC LIMIT ?",
                (product_id, limit)
            )
            return [json.loads(row["raw_json"]) for row in cursor.fetchall()]

    def get_by_time_range(
        self,
        start: datetime,
        end: datetime,
        product_id: Optional[str] = None
    ) -> list[dict]:
        with self._conn() as conn:
            if product_id:
                cursor = conn.execute(
                    "SELECT raw_json FROM events WHERE received_at BETWEEN ? AND ? AND product_id = ? ORDER BY received_at",
                    (start.isoformat(), end.isoformat(), product_id)
                )
            else:
                cursor = conn.execute(
                    "SELECT raw_json FROM events WHERE received_at BETWEEN ? AND ? ORDER BY received_at",
                    (start.isoformat(), end.isoformat())
                )
            return [json.loads(row["raw_json"]) for row in cursor.fetchall()]

    def count(self) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def get_stats(self) -> dict:
        with self._conn() as conn:
            total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            by_type = dict(conn.execute(
                "SELECT event_type, COUNT(*) FROM events GROUP BY event_type"
            ).fetchall())
            by_product = dict(conn.execute(
                "SELECT product_id, COUNT(*) FROM events WHERE product_id IS NOT NULL GROUP BY product_id"
            ).fetchall())
            return {
                "total": total,
                "by_type": by_type,
                "by_product": by_product
            }