# MarketPulse architecture

MarketPulse is a small, single-process Python service that captures live
crypto market events, stores them durably, and serves them back through
replay, a read API and a dashboard. Everything is offline-testable: the
only network dependency is the live Coinbase WebSocket feed, and tests
replace it with a fake socket.

## Data flow

```text
Coinbase WebSocket (ticker + heartbeat, no API key)
        |
        v
ConnectionManager          reconnection with exponential backoff,
(connection.py)            stale-feed detection, health monitoring
        |
        v
Collector                  bounded capture, graceful interruption,
(collector.py)             typed validation of every event
        |
        v
Pydantic models            TickerEvent, HeartbeatEvent,
(models.py)                SubscriptionEvent, ErrorEvent
        |
        v
SQLite store               deduplication on
(storage.py)               (event_type, product_id, trade_id, sequence)
        |
        +--> Replay        deterministic re-emission in received order
        |    (replay.py)   with speed scaling and filters, read-only
        |
        +--> Rolling stats Decimal mean/min/max windows, summary,
        |    (stats.py)    VWAP; prices stay strings end to end
        |
        +--> FastAPI       /health, /stats, /events,
        |    (api.py)      /products/{id}/latest, /products/{id}/stats
        |
        +--> Dashboard     self-contained HTML, per-product cards
             (dashboard.py) and SVG sparklines, served at / by the API
```

Benchmarks (`benchmarks.py`) sit outside this flow: they generate seeded
synthetic events into a temporary database and time insert, latest-query,
store-stats and rolling-stats paths, so results are reproducible and never
touch captured data.

## Design choices

- **Prices are `Decimal`, serialised as strings.** Floats would silently
  lose price precision; the API and stats layer keep decimal strings so a
  price round-trips exactly.
- **SQLite, one file.** The dataset is append-mostly and single-writer;
  a file database keeps deployment to one volume (see the Docker setup)
  with indexes for the latest-events and per-product queries.
- **Readers never mutate.** Replay, the API and the dashboard open the
  database read-only, and a missing database is an empty result rather
  than an error, so every reader can start before the first capture.
- **Bounded capture.** The collector runs for a fixed number of seconds
  and preserves completed records if interrupted, which makes live runs
  safe to schedule and easy to reason about.
- **Failure is a first-class path.** Reconnection uses exponential
  backoff with configurable retries, and stale-feed detection flags a
  connection that is open but no longer delivering heartbeats.

## Deployment

The `Dockerfile` builds a `python:3.12-slim` image that runs the API (and
dashboard) as a non-root user, stores the database on a `/data` volume,
and health-checks `/health`. `docker-compose.yml` wires that volume up
and adds an optional `collect` profile that runs one bounded live capture
into the same volume the API reads. See `docs/DEMO.md` for the walkthrough.

## Limitations

- Capture is best-effort: a disconnect can drop events, and the store
  deduplicates what does arrive rather than guaranteeing completeness.
- One writer at a time; the collector and benchmarks must not write to
  the same database concurrently.
- Live capture needs network access to Coinbase from wherever it runs.
- No order placement, authentication or multi-tenancy: this is a market
  data capture and analysis tool, not a trading system.
