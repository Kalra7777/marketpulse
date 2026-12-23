"""Offline tests for the FastAPI read API (Day 5).

Builds a small SQLite database with the columns the API reads and
drives the app through FastAPI's TestClient; no network involved.
"""

import json
import sqlite3
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from marketpulse.api import create_app


def make_db(path, rows):
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            received_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            product_id TEXT,
            price TEXT,
            raw_json TEXT NOT NULL
        )
        """
    )
    for received_at, event_type, product_id, price in rows:
        raw = {
            "received_at": received_at,
            "event": {
                "type": event_type,
                "product_id": product_id,
                "price": price,
            },
        }
        conn.execute(
            "INSERT INTO events (received_at, event_type, product_id, price, raw_json)"
            " VALUES (?, ?, ?, ?, ?)",
            (received_at, event_type, product_id, price, json.dumps(raw)),
        )
    conn.commit()
    conn.close()


@pytest.fixture()
def client(tmp_path):
    db = tmp_path / "marketpulse.db"
    make_db(
        db,
        [
            ("2026-12-21T09:00:00+00:00", "ticker", "BTC-USD", "100"),
            ("2026-12-21T09:00:01+00:00", "ticker", "BTC-USD", "110"),
            ("2026-12-21T09:00:02+00:00", "ticker", "BTC-USD", "90"),
            ("2026-12-21T09:00:03+00:00", "heartbeat", "BTC-USD", None),
            ("2026-12-21T09:00:04+00:00", "ticker", "ETH-USD", "10"),
        ],
    )
    return TestClient(create_app(db))


def test_health_reports_event_count(client):
    body = client.get("/health").json()
    assert body == {"status": "ok", "db_exists": True, "events": 5}


def test_store_stats_grouped_counts(client):
    body = client.get("/stats").json()
    assert body["total"] == 5
    assert body["by_type"] == {"ticker": 4, "heartbeat": 1}
    assert body["by_product"] == {"BTC-USD": 4, "ETH-USD": 1}


def test_latest_returns_newest_first_for_product(client):
    body = client.get("/products/BTC-USD/latest", params={"limit": 2}).json()
    assert body["product_id"] == "BTC-USD"
    received = [event["received_at"] for event in body["events"]]
    assert received == [
        "2026-12-21T09:00:03+00:00",
        "2026-12-21T09:00:02+00:00",
    ]


def test_events_filter_by_type(client):
    body = client.get("/events", params={"event_type": "heartbeat"}).json()
    assert len(body["events"]) == 1
    assert body["events"][0]["event"]["type"] == "heartbeat"


def test_product_stats_summary_and_rolling(client):
    body = client.get(
        "/products/BTC-USD/stats", params={"window": 2}
    ).json()
    summary = body["summary"]
    assert summary["count"] == 3  # heartbeat excluded, ETH excluded
    assert Decimal(summary["first"]) == Decimal("100")
    assert Decimal(summary["last"]) == Decimal("90")
    assert Decimal(summary["mean"]) == Decimal("100")
    assert Decimal(summary["percent_change"]) == Decimal("-10")
    rolling = body["rolling"]
    assert [point["end_index"] for point in rolling] == [1, 2]
    assert Decimal(rolling[0]["mean"]) == Decimal("105")
    assert Decimal(rolling[1]["mean"]) == Decimal("100")


def test_product_stats_unknown_product_is_empty_not_error(client):
    body = client.get("/products/DOGE-USD/stats").json()
    assert body["summary"]["count"] == 0
    assert body["summary"]["mean"] is None
    assert body["rolling"] == []


def test_invalid_limit_and_window_rejected(client):
    assert client.get("/events", params={"limit": 0}).status_code == 422
    assert (
        client.get("/products/BTC-USD/stats", params={"window": 1}).status_code
        == 422
    )


def test_missing_database_returns_empty_results(tmp_path):
    missing = TestClient(create_app(tmp_path / "nope.db"))
    health = missing.get("/health").json()
    assert health == {"status": "ok", "db_exists": False, "events": 0}
    assert missing.get("/stats").json()["total"] == 0
    assert missing.get("/events").json()["events"] == []
    assert missing.get("/products/BTC-USD/stats").json()["summary"]["count"] == 0
