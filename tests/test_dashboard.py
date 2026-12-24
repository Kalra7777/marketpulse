"""Offline tests for the Day 6 dashboard.

Builds a small SQLite database with the columns the dashboard
reads and checks aggregation, HTML rendering and the API route;
no network involved.
"""

import json
import sqlite3
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from marketpulse.api import create_app
from marketpulse.dashboard import (
    collect_dashboard,
    render_dashboard,
    sparkline_points,
    write_dashboard,
)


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
def db_path(tmp_path):
    db = tmp_path / "marketpulse.db"
    make_db(
        db,
        [
            ("2026-12-23T09:00:00+00:00", "ticker", "BTC-USD", "100"),
            ("2026-12-23T09:00:01+00:00", "ticker", "BTC-USD", "110"),
            ("2026-12-23T09:00:02+00:00", "ticker", "BTC-USD", "90"),
            ("2026-12-23T09:00:03+00:00", "heartbeat", "BTC-USD", None),
            ("2026-12-23T09:00:04+00:00", "ticker", "ETH-USD", "10"),
        ],
    )
    return db


def test_collect_aggregates_per_product(db_path):
    data = collect_dashboard(db_path, window=2)
    assert data.db_exists is True
    assert data.total_events == 5
    assert data.by_type == {"ticker": 4, "heartbeat": 1}
    assert [card.product_id for card in data.products] == ["BTC-USD", "ETH-USD"]
    btc = data.products[0]
    assert btc.event_count == 4
    assert btc.ticker_count == 3
    assert btc.prices == (Decimal("100"), Decimal("110"), Decimal("90"))
    assert btc.summary.last == Decimal("90")
    assert btc.rolling_mean == Decimal("100")  # mean of last window (110, 90)
    assert btc.latest_received_at == "2026-12-23T09:00:03+00:00"


def test_collect_missing_database_is_empty_not_error(tmp_path):
    data = collect_dashboard(tmp_path / "nope.db")
    assert data.db_exists is False
    assert data.total_events == 0
    assert data.products == ()


def test_collect_rejects_invalid_window_and_limit(db_path):
    with pytest.raises(ValueError):
        collect_dashboard(db_path, window=0)
    with pytest.raises(ValueError):
        collect_dashboard(db_path, price_limit=0)


def test_render_shows_cards_and_no_external_assets(db_path):
    page = render_dashboard(collect_dashboard(db_path, window=2))
    assert "BTC-USD" in page
    assert "ETH-USD" in page
    assert "5 events stored" in page
    assert "<polyline" in page
    assert "-10.00%" in page  # BTC 100 -> 90
    assert "http://" not in page
    assert "https://" not in page


def test_render_empty_state(tmp_path):
    page = render_dashboard(collect_dashboard(tmp_path / "nope.db"))
    assert "No events captured yet" in page
    assert "0 events stored" in page


def test_render_escapes_product_id(tmp_path):
    db = tmp_path / "marketpulse.db"
    make_db(
        db,
        [("2026-12-23T09:00:00+00:00", "ticker", "<script>alert(1)</script>", "1")],
    )
    page = render_dashboard(collect_dashboard(db))
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_sparkline_points_shapes():
    assert sparkline_points([]) == ""
    single = sparkline_points([Decimal("5")])
    assert single == "120.0,24.0"  # centred
    flat = sparkline_points([Decimal("5"), Decimal("5")])
    assert flat == "4.0,24.0 236.0,24.0"
    rising = sparkline_points([Decimal("1"), Decimal("2")])
    # Higher price is higher on the page (smaller y).
    assert rising == "4.0,44.0 236.0,4.0"


def test_write_dashboard_creates_parent_dirs(db_path, tmp_path):
    out = write_dashboard(db_path, tmp_path / "site" / "dashboard.html", window=2)
    assert out.exists()
    assert "MarketPulse dashboard" in out.read_text(encoding="utf-8")


def test_api_serves_dashboard_at_root(db_path):
    client = TestClient(create_app(db_path))
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "BTC-USD" in response.text
    assert client.get("/", params={"window": 1}).status_code == 422
