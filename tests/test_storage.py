"""Tests for SQLite storage."""
import pytest
from datetime import datetime, timezone
from marketpulse.storage import EventStore


def test_storage_init(tmp_path):
    db = tmp_path / "test.db"
    store = EventStore(db)
    assert store.count() == 0


def test_storage_insert_and_deduplicate(tmp_path):
    db = tmp_path / "test.db"
    store = EventStore(db)

    envelope = {
        "received_at": "2024-01-15T10:30:00.123456+00:00",
        "event": {
            "type": "ticker",
            "trade_id": 12345,
            "price": "50000.00",
            "size": "0.1",
            "bid": "49999.00",
            "ask": "50001.00",
            "volume": "1234.56",
            "open_24h": "48000.00",
            "low_24h": "47000.00",
            "high_24h": "51000.00",
            "low_52w": "30000.00",
            "high_52w": "60000.00",
            "price_change_24h": "2000.00",
            "price_percent_change_24h": "4.16",
            "product_id": "BTC-USD",
            "sequence": 100,
            "time": "2024-01-15T10:30:00.123456Z"
        }
    }

    # First insert should succeed
    assert store.insert(envelope) is True
    assert store.count() == 1

    # Duplicate should fail
    assert store.insert(envelope) is False
    assert store.count() == 1


def test_storage_batch_insert(tmp_path):
    db = tmp_path / "test.db"
    store = EventStore(db)

    envelopes = []
    for i in range(5):
        envelopes.append({
            "received_at": f"2024-01-15T10:30:0{i}.123456+00:00",
            "event": {
                "type": "ticker",
                "trade_id": 12345 + i,
                "price": "50000.00",
                "size": "0.1",
                "bid": "49999.00",
                "ask": "50001.00",
                "volume": "1234.56",
                "open_24h": "48000.00",
                "low_24h": "47000.00",
                "high_24h": "51000.00",
                "low_52w": "30000.00",
                "high_52w": "60000.00",
                "price_change_24h": "2000.00",
                "price_percent_change_24h": "4.16",
                "product_id": "BTC-USD",
                "sequence": 100 + i,
                "time": "2024-01-15T10:30:00.123456Z"
            }
        })

    inserted, duplicates = store.insert_batch(envelopes)
    assert inserted == 5
    assert duplicates == 0
    assert store.count() == 5

    # Insert again - all should be duplicates
    inserted, duplicates = store.insert_batch(envelopes)
    assert inserted == 0
    assert duplicates == 5


def test_storage_get_latest(tmp_path):
    db = tmp_path / "test.db"
    store = EventStore(db)

    for i in range(10):
        store.insert({
            "received_at": f"2024-01-15T10:30:0{i}.123456+00:00",
            "event": {
                "type": "ticker",
                "trade_id": 12345 + i,
                "price": "50000.00",
                "size": "0.1",
                "bid": "49999.00",
                "ask": "50001.00",
                "volume": "1234.56",
                "open_24h": "48000.00",
                "low_24h": "47000.00",
                "high_24h": "51000.00",
                "low_52w": "30000.00",
                "high_52w": "60000.00",
                "price_change_24h": "2000.00",
                "price_percent_change_24h": "4.16",
                "product_id": "BTC-USD",
                "sequence": 100 + i,
                "time": "2024-01-15T10:30:00.123456Z"
            }
        })

    latest = store.get_latest("BTC-USD", limit=3)
    assert len(latest) == 3
    # Should be in descending order (newest first)
    assert latest[0]["event"]["sequence"] == 109


def test_storage_get_stats(tmp_path):
    db = tmp_path / "test.db"
    store = EventStore(db)

    # Insert ticker events
    for i in range(3):
        store.insert({
            "received_at": f"2024-01-15T10:30:0{i}.123456+00:00",
            "event": {
                "type": "ticker",
                "trade_id": 12345 + i,
                "price": "50000.00",
                "size": "0.1",
                "bid": "49999.00",
                "ask": "50001.00",
                "volume": "1234.56",
                "open_24h": "48000.00",
                "low_24h": "47000.00",
                "high_24h": "51000.00",
                "low_52w": "30000.00",
                "high_52w": "60000.00",
                "price_change_24h": "2000.00",
                "price_percent_change_24h": "4.16",
                "product_id": "BTC-USD",
                "sequence": 100 + i,
                "time": "2024-01-15T10:30:00.123456Z"
            }
        })

    # Insert heartbeat events
    for i in range(2):
        store.insert({
            "received_at": f"2024-01-15T10:31:0{i}.123456+00:00",
            "event": {
                "type": "heartbeat",
                "last_trade_id": 12345,
                "product_id": "BTC-USD",
                "sequence": 200 + i,
                "time": "2024-01-15T10:31:00.123456Z"
            }
        })

    stats = store.get_stats()
    assert stats["total"] == 5
    assert stats["by_type"]["ticker"] == 3
    assert stats["by_type"]["heartbeat"] == 2
    assert stats["by_product"]["BTC-USD"] == 5


def test_storage_get_by_time_range(tmp_path):
    db = tmp_path / "test.db"
    store = EventStore(db)

    base = datetime(2024, 1, 15, 10, 30, 0, tzinfo=timezone.utc)

    for i in range(5):
        store.insert({
            "received_at": (base.replace(second=i)).isoformat(),
            "event": {
                "type": "ticker",
                "trade_id": 12345 + i,
                "price": "50000.00",
                "size": "0.1",
                "bid": "49999.00",
                "ask": "50001.00",
                "volume": "1234.56",
                "open_24h": "48000.00",
                "low_24h": "47000.00",
                "high_24h": "51000.00",
                "low_52w": "30000.00",
                "high_52w": "60000.00",
                "price_change_24h": "2000.00",
                "price_percent_change_24h": "4.16",
                "product_id": "BTC-USD",
                "sequence": 100 + i,
                "time": "2024-01-15T10:30:00.123456Z"
            }
        })

    start = base.replace(second=1)
    end = base.replace(second=3)
    results = store.get_by_time_range(start, end)
    assert len(results) == 3
    assert all(start.isoformat() <= r["received_at"] <= end.isoformat() for r in results)


def test_storage_product_filter(tmp_path):
    db = tmp_path / "test.db"
    store = EventStore(db)

    store.insert({
        "received_at": "2024-01-15T10:30:00.123456+00:00",
        "event": {
            "type": "ticker",
            "trade_id": 12345,
            "price": "50000.00",
            "size": "0.1",
            "bid": "49999.00",
            "ask": "50001.00",
            "volume": "1234.56",
            "open_24h": "48000.00",
            "low_24h": "47000.00",
            "high_24h": "51000.00",
            "low_52w": "30000.00",
            "high_52w": "60000.00",
            "price_change_24h": "2000.00",
            "price_percent_change_24h": "4.16",
            "product_id": "BTC-USD",
            "sequence": 100,
            "time": "2024-01-15T10:30:00.123456Z"
        }
    })

    store.insert({
        "received_at": "2024-01-15T10:30:01.123456+00:00",
        "event": {
            "type": "ticker",
            "trade_id": 12346,
            "price": "3000.00",
            "size": "1.0",
            "bid": "2999.00",
            "ask": "3001.00",
            "volume": "500.00",
            "open_24h": "2800.00",
            "low_24h": "2700.00",
            "high_24h": "3100.00",
            "low_52w": "2000.00",
            "high_52w": "4000.00",
            "price_change_24h": "200.00",
            "price_percent_change_24h": "7.14",
            "product_id": "ETH-USD",
            "sequence": 101,
            "time": "2024-01-15T10:30:01.123456Z"
        }
    })

    btc_events = store.get_latest("BTC-USD")
    assert len(btc_events) == 1
    assert btc_events[0]["event"]["product_id"] == "BTC-USD"

    eth_events = store.get_latest("ETH-USD")
    assert len(eth_events) == 1
    assert eth_events[0]["event"]["product_id"] == "ETH-USD"