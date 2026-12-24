"""Self-contained HTML dashboard over stored MarketPulse events.

Day 6: render the SQLite event store as a single HTML page with one
card per product (latest price, rolling summary, price sparkline).
The page has no external assets, so it works opened straight from
disk, and the Day 5 API serves the same page at ``/``.

Design notes:
- Read-only, like the API and replay: the database is opened with
  SQLite ``mode=ro`` and a missing database renders an empty state
  instead of raising, so the dashboard works before first capture.
- Prices stay as Decimal and are formatted as strings; only the
  sparkline geometry converts to float, for pixel coordinates.
- Every value taken from the database is HTML-escaped before it is
  interpolated, so a hostile product id cannot inject markup.

Render it with::

    marketpulse-dashboard --db data/marketpulse.db --out dashboard.html
"""

from __future__ import annotations

import argparse
import html
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional, Sequence

from .stats import PriceSummary, rolling_stats, summarize

DEFAULT_DB = "data/marketpulse.db"
DEFAULT_OUT = "dashboard.html"


@dataclass(frozen=True)
class ProductCard:
    """Everything one dashboard card shows for a single product."""

    product_id: str
    event_count: int
    ticker_count: int
    latest_received_at: Optional[str]
    prices: tuple[Decimal, ...]  # latest ticker prices, oldest first
    summary: PriceSummary
    rolling_mean: Optional[Decimal]  # mean of the last full window


@dataclass(frozen=True)
class DashboardData:
    """Aggregated store state behind one dashboard render."""

    db_exists: bool
    total_events: int
    by_type: dict[str, int]
    products: tuple[ProductCard, ...]
    window: int


def _connect_ro(db_path: Path) -> Optional[sqlite3.Connection]:
    """Open a read-only connection, or None if the database is absent."""
    if not db_path.exists():
        return None
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def collect_dashboard(
    db_path: str | Path = DEFAULT_DB,
    window: int = 20,
    price_limit: int = 100,
) -> DashboardData:
    """Aggregate per-product cards from the store at ``db_path``.

    ``window`` is the rolling-mean window shown on each card and
    ``price_limit`` caps how many recent ticker prices per product
    feed the summary and sparkline.
    """
    if window < 1:
        raise ValueError("window must be positive")
    if price_limit < 1:
        raise ValueError("price_limit must be positive")
    path = Path(db_path)
    conn = _connect_ro(path)
    if conn is None:
        return DashboardData(
            db_exists=False, total_events=0, by_type={}, products=(), window=window
        )
    with closing(conn):
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        by_type = dict(
            conn.execute(
                "SELECT event_type, COUNT(*) FROM events GROUP BY event_type"
            ).fetchall()
        )
        product_rows = conn.execute(
            """
            SELECT product_id,
                   COUNT(*) AS event_count,
                   SUM(event_type = 'ticker') AS ticker_count,
                   MAX(received_at) AS latest_received_at
            FROM events
            WHERE product_id IS NOT NULL
            GROUP BY product_id
            ORDER BY product_id
            """
        ).fetchall()
        cards: list[ProductCard] = []
        for row in product_rows:
            price_rows = conn.execute(
                """
                SELECT price FROM events
                WHERE product_id = ? AND event_type = 'ticker'
                      AND price IS NOT NULL
                ORDER BY received_at DESC, id DESC
                LIMIT ?
                """,
                (row["product_id"], price_limit),
            ).fetchall()
            prices: list[Decimal] = []
            for price_row in reversed(price_rows):
                try:
                    prices.append(Decimal(price_row["price"]))
                except InvalidOperation:
                    continue  # skip a corrupt price rather than fail the page
            rolling = rolling_stats(prices, window)
            cards.append(
                ProductCard(
                    product_id=row["product_id"],
                    event_count=row["event_count"],
                    ticker_count=row["ticker_count"] or 0,
                    latest_received_at=row["latest_received_at"],
                    prices=tuple(prices),
                    summary=summarize(prices),
                    rolling_mean=rolling[-1].mean if rolling else None,
                )
            )
    return DashboardData(
        db_exists=True,
        total_events=total,
        by_type=by_type,
        products=tuple(cards),
        window=window,
    )


def sparkline_points(
    prices: Sequence[Decimal],
    width: int = 240,
    height: int = 48,
    padding: int = 4,
) -> str:
    """SVG polyline points for ``prices``, oldest first, left to right.

    Returns an empty string for no prices. A flat series (including a
    single price) renders as a horizontal line through the middle.
    """
    if not prices:
        return ""
    values = [float(price) for price in prices]
    low, high = min(values), max(values)
    span = high - low
    inner_width = width - 2 * padding
    inner_height = height - 2 * padding
    points: list[str] = []
    for index, value in enumerate(values):
        if len(values) == 1:
            x = width / 2
        else:
            x = padding + inner_width * index / (len(values) - 1)
        if span == 0:
            y = height / 2
        else:
            y = padding + inner_height * (1 - (value - low) / span)
        points.append(f"{x:.1f},{y:.1f}")
    return " ".join(points)


def _fmt(value: Optional[Decimal]) -> str:
    return "—" if value is None else html.escape(str(value))


def _fmt_percent(value: Optional[Decimal]) -> str:
    if value is None:
        return "—"
    sign = "+" if value > 0 else ""
    return html.escape(f"{sign}{value:.2f}%")


def _render_card(card: ProductCard, window: int) -> str:
    points = sparkline_points(card.prices)
    sparkline = (
        f'<svg viewBox="0 0 240 48" role="img" '
        f'aria-label="price sparkline for {html.escape(card.product_id, quote=True)}">'
        f'<polyline points="{points}" fill="none" stroke="currentColor" '
        f'stroke-width="2"/></svg>'
        if points
        else "<p>No ticker prices yet.</p>"
    )
    summary = card.summary
    return f"""<section class="card">
<h2>{html.escape(card.product_id)}</h2>
{sparkline}
<dl>
<dt>Latest price</dt><dd>{_fmt(summary.last)}</dd>
<dt>Change</dt><dd>{_fmt_percent(summary.percent_change)}</dd>
<dt>Mean</dt><dd>{_fmt(summary.mean)}</dd>
<dt>Rolling mean ({window})</dt><dd>{_fmt(card.rolling_mean)}</dd>
<dt>Min / Max</dt><dd>{_fmt(summary.minimum)} / {_fmt(summary.maximum)}</dd>
<dt>Events</dt><dd>{card.event_count} ({card.ticker_count} ticker)</dd>
<dt>Last received</dt><dd>{html.escape(card.latest_received_at or "—")}</dd>
</dl>
</section>"""


def render_dashboard(data: DashboardData) -> str:
    """Render ``data`` as one self-contained HTML page (no external assets)."""
    if data.products:
        cards = "\n".join(_render_card(card, data.window) for card in data.products)
    else:
        cards = (
            "<p>No events captured yet. Run the collector first, "
            "then reload this page.</p>"
        )
    by_type = ", ".join(
        f"{html.escape(event_type)}: {count}"
        for event_type, count in sorted(data.by_type.items())
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MarketPulse dashboard</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 2rem; }}
.cards {{ display: flex; flex-wrap: wrap; gap: 1rem; }}
.card {{ border: 1px solid #8884; border-radius: 8px; padding: 1rem;
         min-width: 260px; color: inherit; }}
.card svg {{ width: 240px; height: 48px; }}
dl {{ display: grid; grid-template-columns: auto auto; gap: 0.25rem 1rem; }}
dt {{ font-weight: 600; }} dd {{ margin: 0; text-align: right; }}
</style>
</head>
<body>
<h1>MarketPulse dashboard</h1>
<p>{data.total_events} events stored{f" ({by_type})" if by_type else ""}.</p>
<div class="cards">
{cards}
</div>
</body>
</html>
"""


def write_dashboard(
    db_path: str | Path = DEFAULT_DB,
    out_path: str | Path = DEFAULT_OUT,
    window: int = 20,
    price_limit: int = 100,
) -> Path:
    """Collect and render the dashboard, writing it to ``out_path``."""
    data = collect_dashboard(db_path, window=window, price_limit=price_limit)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_dashboard(data), encoding="utf-8")
    return out


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Render the MarketPulse dashboard")
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--window", type=int, default=20)
    parser.add_argument("--price-limit", type=int, default=100)
    args = parser.parse_args(argv)
    if args.window < 1 or args.price_limit < 1:
        parser.error("--window and --price-limit must be positive")
    out = write_dashboard(
        args.db, args.out, window=args.window, price_limit=args.price_limit
    )
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
