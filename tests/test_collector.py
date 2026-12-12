"""Tests for collector with storage."""
import asyncio
import json
import pytest
from marketpulse.collector import collect, subscription
from marketpulse.storage import EventStore


def test_subscription_deduplicates():
    assert subscription(["BTC-USD", "BTC-USD"])["product_ids"] == ["BTC-USD"]


def test_invalid_duration(tmp_path):
    with pytest.raises(ValueError):
        asyncio.run(collect(["BTC-USD"], tmp_path / "x.db", 0))


def test_collector_with_fake_socket(tmp_path):
    class Socket:
        sent = None
        delivered = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, message):
            self.sent = json.loads(message)

        async def recv(self):
            if not self.delivered:
                self.delivered = True
                return '{"type":"ticker","trade_id":1,"price":"12.34","size":"0.1","bid":"12.33","ask":"12.35","volume":"100","open_24h":"10","low_24h":"9","high_24h":"13","low_52w":"5","high_52w":"15","price_change_24h":"2","price_percent_change_24h":"20","product_id":"BTC-USD","sequence":1,"time":"2024-01-15T10:30:00.123456Z"}'
            await asyncio.sleep(10)

    socket = Socket()
    db_path = tmp_path / "test.db"
    result = asyncio.run(collect(["BTC-USD"], db_path, 0.05, lambda *a, **k: socket))

    # Handle both old (3 values) and new (4 values) API
    if len(result) == 4:
        inserted, duplicates, _, stats = result
    else:
        inserted, duplicates, stats = result

    assert inserted == 1
    assert duplicates == 0
    assert stats["total"] == 1
    assert stats["by_type"]["ticker"] == 1
    assert socket.sent["channels"] == ["ticker", "heartbeat"]


def test_collector_duplicate_handling(tmp_path):
    class Socket:
        count = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, message):
            pass

        async def recv(self):
            self.count += 1
            if self.count == 1:
                return '{"type":"ticker","trade_id":1,"price":"12.34","size":"0.1","bid":"12.33","ask":"12.35","volume":"100","open_24h":"10","low_24h":"9","high_24h":"13","low_52w":"5","high_52w":"15","price_change_24h":"2","price_percent_change_24h":"20","product_id":"BTC-USD","sequence":1,"time":"2024-01-15T10:30:00.123456Z"}'
            elif self.count == 2:
                return '{"type":"ticker","trade_id":1,"price":"12.34","size":"0.1","bid":"12.33","ask":"12.35","volume":"100","open_24h":"10","low_24h":"9","high_24h":"13","low_52w":"5","high_52w":"15","price_change_24h":"2","price_percent_change_24h":"20","product_id":"BTC-USD","sequence":1,"time":"2024-01-15T10:30:00.123456Z"}'
            await asyncio.sleep(10)

    socket = Socket()
    db_path = tmp_path / "test.db"
    result = asyncio.run(collect(["BTC-USD"], db_path, 0.05, lambda *a, **k: socket))

    # Handle both old (3 values) and new (4 values) API
    if len(result) == 4:
        inserted, duplicates, _, stats = result
    else:
        inserted, duplicates, stats = result

    assert inserted == 1
    assert duplicates == 1
    assert stats["total"] == 1


def test_storage_persistence_across_runs(tmp_path):
    """Verify data persists across collector runs."""
    def make_socket(deliver_count=1):
        count = 0
        class Socket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def send(self, message):
                pass

            async def recv(self):
                nonlocal count
                count += 1
                if count <= deliver_count:
                    return '{"type":"ticker","trade_id":1,"price":"12.34","size":"0.1","bid":"12.33","ask":"12.35","volume":"100","open_24h":"10","low_24h":"9","high_24h":"13","low_52w":"5","high_52w":"15","price_change_24h":"2","price_percent_change_24h":"20","product_id":"BTC-USD","sequence":1,"time":"2024-01-15T10:30:00.123456Z"}'
                await asyncio.sleep(10)
        return Socket()

    db_path = tmp_path / "test.db"

    # First run - deliver 1 message
    socket1 = make_socket(deliver_count=1)
    result1 = asyncio.run(collect(["BTC-USD"], db_path, 0.05, lambda *a, **k: socket1))
    if len(result1) == 4:
        inserted1, duplicates1, _, stats1 = result1
    else:
        inserted1, duplicates1, stats1 = result1
    assert inserted1 == 1
    assert duplicates1 == 0

    # Second run - deliver same message again
    socket2 = make_socket(deliver_count=1)
    result2 = asyncio.run(collect(["BTC-USD"], db_path, 0.05, lambda *a, **k: socket2))
    if len(result2) == 4:
        inserted2, duplicates2, _, stats2 = result2
    else:
        inserted2, duplicates2, stats2 = result2
    assert inserted2 == 0
    assert duplicates2 == 1

    # Total should still be 1
    assert stats2["total"] == 1