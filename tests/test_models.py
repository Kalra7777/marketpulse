"""Tests for Pydantic event models."""
import json
import pytest
from datetime import datetime, timezone
from marketpulse.models import (
    Envelope, TickerEvent, HeartbeatEvent, SubscriptionEvent,
    ErrorEvent, MessageType, ProductId
)


def test_ticker_event_parsing():
    raw = {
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
    event = TickerEvent(**raw)
    assert event.type == MessageType.TICKER
    assert event.trade_id == 12345
    assert str(event.price) == "50000.00"
    assert event.product_id == ProductId.BTC_USD


def test_heartbeat_event_parsing():
    raw = {
        "type": "heartbeat",
        "last_trade_id": 12345,
        "product_id": "BTC-USD",
        "sequence": 100,
        "time": "2024-01-15T10:30:00.123456Z"
    }
    event = HeartbeatEvent(**raw)
    assert event.type == MessageType.HEARTBEAT
    assert event.last_trade_id == 12345
    assert event.product_id == ProductId.BTC_USD


def test_subscription_event_parsing():
    raw = {
        "type": "subscriptions",
        "channels": [
            {"name": "ticker", "product_ids": ["BTC-USD", "ETH-USD"]},
            {"name": "heartbeat", "product_ids": ["BTC-USD", "ETH-USD"]}
        ]
    }
    event = SubscriptionEvent(**raw)
    assert event.type == MessageType.SUBSCRIPTIONS
    assert len(event.channels) == 2


def test_error_event_parsing():
    raw = {
        "type": "error",
        "message": "Invalid product",
        "reason": "unknown_product"
    }
    event = ErrorEvent(**raw)
    assert event.type == MessageType.ERROR
    assert event.message == "Invalid product"
    assert event.reason == "unknown_product"


def test_envelope_from_raw_ticker():
    raw = json.dumps({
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
    })
    envelope = Envelope.from_raw(raw)
    assert envelope.event.type == MessageType.TICKER
    assert envelope.received_at.tzinfo == timezone.utc


def test_envelope_from_raw_heartbeat():
    raw = json.dumps({
        "type": "heartbeat",
        "last_trade_id": 12345,
        "product_id": "BTC-USD",
        "sequence": 100,
        "time": "2024-01-15T10:30:00.123456Z"
    })
    envelope = Envelope.from_raw(raw)
    assert envelope.event.type == MessageType.HEARTBEAT


def test_envelope_from_raw_error():
    raw = json.dumps({"type": "error", "message": "test error"})
    with pytest.raises(ValueError, match="Exchange rejected request"):
        Envelope.from_raw(raw)


def test_envelope_to_jsonl():
    raw = json.dumps({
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
    })
    envelope = Envelope.from_raw(raw)
    jsonl = envelope.to_jsonl()
    parsed = json.loads(jsonl)
    assert parsed["event"]["type"] == "ticker"
    assert "received_at" in parsed


def test_unknown_event_type():
    raw = json.dumps({"type": "unknown", "foo": "bar"})
    envelope = Envelope.from_raw(raw)
    assert envelope.event.type == MessageType.UNKNOWN
    assert envelope.event.model_dump()["type"] == "unknown"