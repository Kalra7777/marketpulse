"""FastAPI read API over stored MarketPulse events.

Day 5: expose the SQLite event store over HTTP so the Day 6 dashboard
(and anything else) can read latest events and rolling statistics
without touching the database file directly.

Design notes:
- Read-only: every query opens the database with SQLite ``mode=ro``,
  like replay, so the API can never mutate captured data.
- A missing database is not an error: endpoints return empty results
  and ``/health`` reports ``db_exists: false``, so the API can start
  before the collector has captured anything.
- Prices are serialised as strings, preserving the Decimal precision
  stored in the database instead of round-tripping through float.

Run it with::

    marketpulse-api --db data/marketpulse.db --port 8000
    # or: uvicorn marketpulse.api:app
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse

from .dashboard import collect_dashboard, render_dashboard
from .stats import rolling_stats, summarize

DEFAULT_DB = "data/marketpulse.db"
MAX_LIMIT = 1000


def _connect_ro(db_path: Path) -> Optional[sqlite3.Connection]:
    """Open a read-only connection, or None if the database is absent."""
    if not db_path.exists():
        return None
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _decimal(value: Optional[Decimal]) -> Optional[str]:
    return str(value) if value is not None else None


def create_app(db_path: str | Path = DEFAULT_DB) -> FastAPI:
    """Build the FastAPI app serving events from ``db_path``."""
    path = Path(db_path)
    app = FastAPI(title="MarketPulse", version="0.1.0")

    def fetch_events(
        product_id: Optional[str],
        event_type: Optional[str],
        limit: int,
    ) -> list[dict]:
        conn = _connect_ro(path)
        if conn is None:
            return []
        clauses: list[str] = []
        params: list = []
        if product_id:
            clauses.append("product_id = ?")
            params.append(product_id)
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        sql = "SELECT raw_json FROM events"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY received_at DESC, id DESC LIMIT ?"
        params.append(limit)
        with closing(conn):
            rows = conn.execute(sql, params).fetchall()
        return [json.loads(row["raw_json"]) for row in rows]

    def fetch_prices(product_id: str, limit: int) -> list[Decimal]:
        """Latest ticker prices for a product, oldest first."""
        conn = _connect_ro(path)
        if conn is None:
            return []
        with closing(conn):
            rows = conn.execute(
                """
                SELECT price FROM events
                WHERE product_id = ? AND event_type = 'ticker'
                      AND price IS NOT NULL
                ORDER BY received_at DESC, id DESC
                LIMIT ?
                """,
                (product_id, limit),
            ).fetchall()
        prices: list[Decimal] = []
        for row in reversed(rows):
            try:
                prices.append(Decimal(row["price"]))
            except InvalidOperation:
                continue  # skip a corrupt price rather than fail the request
        return prices

    @app.get("/", response_class=HTMLResponse)
    def dashboard(window: int = Query(20, ge=2, le=MAX_LIMIT)) -> str:
        """Day 6 dashboard: same self-contained page the CLI renders."""
        return render_dashboard(collect_dashboard(path, window=window))

    @app.get("/health")
    def health() -> dict:
        conn = _connect_ro(path)
        total = 0
        if conn is not None:
            with closing(conn):
                total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        return {"status": "ok", "db_exists": path.exists(), "events": total}

    @app.get("/stats")
    def store_stats() -> dict:
        conn = _connect_ro(path)
        if conn is None:
            return {"total": 0, "by_type": {}, "by_product": {}}
        with closing(conn):
            total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            by_type = dict(
                conn.execute(
                    "SELECT event_type, COUNT(*) FROM events GROUP BY event_type"
                ).fetchall()
            )
            by_product = dict(
                conn.execute(
                    "SELECT product_id, COUNT(*) FROM events "
                    "WHERE product_id IS NOT NULL GROUP BY product_id"
                ).fetchall()
            )
        return {"total": total, "by_type": by_type, "by_product": by_product}

    @app.get("/events")
    def events(
        product_id: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = Query(100, ge=1, le=MAX_LIMIT),
    ) -> dict:
        return {
            "events": fetch_events(product_id, event_type, limit),
            "limit": limit,
        }

    @app.get("/products/{product_id}/latest")
    def latest(
        product_id: str,
        limit: int = Query(100, ge=1, le=MAX_LIMIT),
    ) -> dict:
        return {
            "product_id": product_id,
            "events": fetch_events(product_id, None, limit),
            "limit": limit,
        }

    @app.get("/products/{product_id}/stats")
    def product_stats(
        product_id: str,
        window: int = Query(20, ge=2, le=MAX_LIMIT),
        limit: int = Query(500, ge=1, le=MAX_LIMIT),
    ) -> dict:
        prices = fetch_prices(product_id, limit)
        summary = summarize(prices)
        rolling = rolling_stats(prices, window)
        return {
            "product_id": product_id,
            "window": window,
            "summary": {
                "count": summary.count,
                "first": _decimal(summary.first),
                "last": _decimal(summary.last),
                "mean": _decimal(summary.mean),
                "min": _decimal(summary.minimum),
                "max": _decimal(summary.maximum),
                "stdev": _decimal(summary.stdev),
                "change": _decimal(summary.change),
                "percent_change": _decimal(summary.percent_change),
            },
            "rolling": [
                {
                    "end_index": point.end_index,
                    "count": point.count,
                    "mean": _decimal(point.mean),
                    "min": _decimal(point.minimum),
                    "max": _decimal(point.maximum),
                }
                for point in rolling
            ],
        }

    return app


app = create_app(os.environ.get("MARKETPULSE_DB", DEFAULT_DB))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Serve the MarketPulse read API")
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    import uvicorn

    uvicorn.run(create_app(args.db), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
