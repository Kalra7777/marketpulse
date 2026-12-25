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

## Day 4: deterministic replay

```sh
python -m marketpulse.replay --db data/marketpulse.db --speed 10 --product BTC-USD
python -m pytest -q
```

- Replays stored events in exact received order (`received_at`, then insertion id)
- Speed scaling: `1.0` real time, `10.0` ten times faster, `0` as fast as possible
- Product, event-type and time-range filters; sync and async iterators
- Read-only database access, so replay never mutates captured data

## Day 5: FastAPI endpoints & rolling statistics

```sh
python -m pip install -e ".[dev]"
marketpulse-api --db data/marketpulse.db --port 8000
# then: curl localhost:8000/health
#       curl "localhost:8000/products/BTC-USD/stats?window=20"
python -m pytest -q
```

- Read-only HTTP API over the SQLite store: `/health`, `/stats`, `/events`,
  `/products/{product_id}/latest`, `/products/{product_id}/stats`
- Rolling statistics in Decimal (mean/min/max windows, summary with stdev and
  percent change, VWAP); prices serialised as strings to keep precision
- A missing database returns empty results instead of an error, so the API
  can start before the collector has captured anything

## Day 6: dashboard & benchmarks

```sh
marketpulse-dashboard --db data/marketpulse.db --out dashboard.html
# or serve it: marketpulse-api --db data/marketpulse.db --port 8000
#              then open http://127.0.0.1:8000/
marketpulse-benchmark --events 5000 --repeats 5
marketpulse-benchmark --events 5000 --json > benchmarks.json
python -m pytest -q
```

- Self-contained HTML dashboard (no external assets): one card per
  product with latest price, percent change, mean, rolling mean,
  min/max and an inline SVG price sparkline; also served at `/` by
  the API. Read-only, and a missing database renders an empty state.
- Reproducible benchmarks over seeded synthetic data: batch insert,
  latest-events query, store stats and rolling statistics, reporting
  median/min timings and throughput; `--json` for machine-readable
  results. Benchmarks only ever write to a temporary database.


## Day 7: Docker, demo & architecture docs

```sh
docker compose up --build
# open http://127.0.0.1:8000/        dashboard (empty state at first)
# curl http://127.0.0.1:8000/health
docker compose --profile collect run --rm collector
# five minutes of live capture into the volume the API reads
python -m pytest -q
```

- `Dockerfile`: `python:3.12-slim`, runtime dependencies only, non-root
  user, database on a `/data` volume, `/health` health check; serves
  the API and dashboard on port 8000 and starts cleanly before any
  capture. `.dockerignore` keeps data, caches and `.venv` out of the
  image.
- `docker-compose.yml`: API service plus an opt-in `collect` profile
  that runs one bounded live capture into the shared volume.
- Docs: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (data flow,
  design choices, limitations) and [`docs/DEMO.md`](docs/DEMO.md)
  (Docker and local walkthroughs). Deployment files are covered by
  offline tests in `tests/test_deployment.py`.

## Scope and limitations

The collector supports typed event validation, SQLite deduplication, and configurable reconnection and stale-feed monitoring. It does not guarantee lossless capture or place orders. Live capture requires access to Coinbase from your network.

## Seven-day roadmap

1. Live collector, offline tests and CI.
2. Typed events, SQLite storage, deduplication.
3. Reconnection, stale-feed monitoring and failure tests.
4. Deterministic replay with speed control.
5. FastAPI endpoints and rolling statistics.
6. Dashboard and reproducible performance benchmarks.
7. Docker, end-to-end checks, demo and architecture documentation.
