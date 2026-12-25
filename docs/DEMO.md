# MarketPulse demo

Two ways to see MarketPulse end to end: Docker (one command, API +
dashboard) or a local checkout (collector, replay, benchmarks). Live
capture needs internet access to Coinbase; everything else works offline,
and the API/dashboard render an empty state before any capture.

## Docker

```sh
docker compose up --build
# open http://127.0.0.1:8000/        dashboard (empty state at first)
# curl http://127.0.0.1:8000/health  {"status": "ok", "db_exists": false, ...}
```

Capture five minutes of live BTC-USD/ETH-USD data into the same volume
the API reads, then refresh the dashboard:

```sh
docker compose --profile collect run --rm collector
curl "http://127.0.0.1:8000/products/BTC-USD/stats?window=20"
docker compose down        # add -v to also delete the captured data
```

Plain Docker works too:

```sh
docker build -t marketpulse .
docker run --rm -p 8000:8000 -v marketpulse-data:/data marketpulse
```

## Local checkout

```sh
python -m venv .venv
# Windows: .venv/Scripts/activate; Linux/macOS: source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m pytest -q

# 1. Capture 30 seconds of live data into SQLite
marketpulse --products BTC-USD ETH-USD --seconds 30 --db data/marketpulse.db

# 2. Serve the dashboard + read API
marketpulse-api --db data/marketpulse.db --port 8000
#    http://127.0.0.1:8000/  and  /health, /stats, /events

# 3. Or render the dashboard to a file, replay the capture at 10x,
#    and run the reproducible benchmarks
marketpulse-dashboard --db data/marketpulse.db --out dashboard.html
python -m marketpulse.replay --db data/marketpulse.db --speed 10 --product BTC-USD
marketpulse-benchmark --events 5000 --repeats 5
```

## What to look at

- Dashboard cards: latest price, percent change, rolling mean, min/max
  and a price sparkline per product, all from the stored events.
- `/products/{id}/stats`: Decimal rolling statistics with prices as
  strings, so precision survives the JSON round-trip.
- Replay order matches capture order exactly (`received_at`, then
  insertion id), at any speed multiplier.
- Benchmarks use seeded synthetic data in a temporary database, so
  numbers are comparable run to run and captured data is untouched.
