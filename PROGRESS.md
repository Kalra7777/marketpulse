# Progress

Day 1 (2026-12-10): live collector, seven passing offline tests, CI configured. Live smoke test captured 33 messages in five seconds.

Day 2 (2026-12-10): typed Pydantic models (TickerEvent, HeartbeatEvent, SubscriptionEvent, ErrorEvent), SQLite storage with deduplication on (event_type, product_id, trade_id, sequence), 21 passing tests. Collector now stores validated events with duplicate detection.

Day 3 (2026-12-12): ConnectionManager with exponential backoff reconnection, stale feed detection, health monitoring. 30 passing tests total. New CLI args: --max-retries, --base-backoff, --max-backoff, --stale-threshold.

Day 4 (2026-12-21): deterministic replay of stored events in received order with speed scaling, product/type/time filters and sync/async iterators. 39 passing tests total.

Day 5 (2026-12-22): FastAPI read API over the SQLite store (/health, /stats, /events, /products/{id}/latest, /products/{id}/stats) with Decimal rolling statistics (mean/min/max windows, summary, VWAP). Read-only database access; prices serialised as strings. 55 passing tests total.

Day 6 (2026-12-24): self-contained HTML dashboard (per-product cards with latest price, change, rolling mean and SVG sparkline; served at `/` by the API and renderable to a file) and reproducible benchmarks over seeded synthetic data (insert, latest query, store stats, rolling stats; median/min timings, JSON output). 71 passing tests total.

Day 7 (2026-12-25): Docker deployment (slim non-root image, /data volume, /health health check, compose stack with opt-in collector profile), architecture and demo documentation, and offline deployment tests. Seven-day roadmap complete. 79 passing tests total.

Hardening 1 (2026-12-26): reconnect no longer leaks tasks — a second connect cancels the previous receive/monitor tasks, closes the old socket, and generation-guards stale loops so they cannot queue messages or flip shared state; `total_reconnects` counts successful reconnects only. 84 passing tests total.

Next: hardening backlog item 2, one item per day.

