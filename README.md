# MarketPulse

A Python market data service built over seven days: live collection, failure detection, persistent storage and deterministic replay.

## Day 1: live capture

```sh
python -m venv .venv
# Windows: .venv/Scripts/activate; Linux/macOS: source .venv/bin/activate
python -m pip install -e ".[dev]"
marketpulse --products BTC-USD ETH-USD --seconds 30
python -m pytest -q
```

The collector connects to Coinbase Exchange's public WebSocket, subscribes to ticker and heartbeat channels, and appends timestamped raw events to `data/events.jsonl`. No API key is required. Data is excluded from Git.

Source: https://docs.cdp.coinbase.com/exchange/websocket-feed/overview

Capture is bounded and preserves completed records if interrupted. Prices remain decimal strings; receive timestamps are UTC. Tests use a fake socket and do not require internet. Live capture requires access to Coinbase from your network.

## Day 2: typed events & SQLite storage

```sh
marketpulse --products BTC-USD ETH-USD --seconds 30 --db data/marketpulse.db
python -m pytest -q
```

- Pydantic models for validated events: `TickerEvent`, `HeartbeatEvent`, `SubscriptionEvent`, `ErrorEvent`
- SQLite storage with indexes for fast queries
- Deduplication on stable keys: `(event_type, product_id, trade_id, sequence)`
- Collector now returns `(inserted, duplicates, stats)` instead of just count

## Day 3: reconnection & stale-feed monitoring

```sh
marketpulse --products BTC-USD ETH-USD --seconds 30 --db data/marketpulse.db \
    --max-retries 5 --base-backoff 1 --max-backoff 60 --stale-threshold 60
python -m pytest -q
```

- `ConnectionManager` class with exponential backoff reconnection
- Stale feed detection with configurable threshold
- Health monitoring with heartbeat interval
- New CLI args: `--max-retries`, `--base-backoff`, `--max-backoff`, `--stale-threshold`

## Scope and limitations

Day 1 records raw messages, including subscription acknowledgements. It does not yet reconnect, validate ticker fields, deduplicate events, or guarantee lossless capture. A successful connection alone does not prove valid market data was received. This is an educational data infrastructure project, with no order placement.

## Seven-day roadmap

1. Live collector, offline tests and CI.
2. Typed events, SQLite storage, deduplication.
3. Reconnection, stale-feed monitoring and failure tests.
4. Deterministic replay with speed control.
5. FastAPI endpoints and rolling statistics.
6. Dashboard and reproducible performance benchmarks.
7. Docker, end-to-end checks, demo and architecture documentation.
