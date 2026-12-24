"""Reproducible performance benchmarks for MarketPulse.

Day 6: measure the hot paths (batch insert, latest-events query,
store stats, rolling statistics) against deterministic synthetic
data, so numbers are comparable between runs and machines. The
input data is seeded, never live, and every benchmark writes only
to a temporary database that is deleted afterwards.

Run it with::

    marketpulse-benchmark --events 5000 --repeats 5
    marketpulse-benchmark --events 5000 --json > benchmarks.json

Timings use ``time.perf_counter`` and report the median of the
repeats (plus the minimum), which is steadier than a single run on
a busy machine. Throughput is units of work per second at the
median: events for insert/rolling, queries for the read paths.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Callable, Optional, Sequence

from .stats import rolling_stats, summarize
from .storage import EventStore

DEFAULT_PRODUCTS = ("BTC-USD", "ETH-USD")
_BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)
_BASE_PRICES = {"BTC-USD": Decimal("90000"), "ETH-USD": Decimal("3000")}


@dataclass(frozen=True)
class BenchmarkResult:
    """Median/min timing for one benchmark over ``repeats`` runs."""

    name: str
    units_per_run: int  # events or queries processed in one run
    repeats: int
    median_seconds: float
    min_seconds: float

    @property
    def throughput_per_second(self) -> float:
        """Units per second at the median run time."""
        if self.median_seconds <= 0:
            return float("inf")
        return self.units_per_run / self.median_seconds


def synthetic_envelopes(
    count: int,
    seed: int = 42,
    products: Sequence[str] = DEFAULT_PRODUCTS,
) -> list[dict]:
    """Deterministic ticker envelopes in the collector's stored shape.

    The same ``count``/``seed``/``products`` always produce the same
    envelopes, with unique trade ids so inserts never dedupe away.
    """
    if count < 1:
        raise ValueError("count must be positive")
    if not products:
        raise ValueError("at least one product is required")
    rng = random.Random(seed)
    prices = {
        product: _BASE_PRICES.get(product, Decimal("100")) for product in products
    }
    envelopes: list[dict] = []
    for index in range(count):
        product = products[index % len(products)]
        # Random walk in whole cents, kept in Decimal end to end.
        step = Decimal(rng.randint(-500, 500)) / Decimal(100)
        prices[product] = max(Decimal("0.01"), prices[product] + step)
        received_at = _BASE_TIME + timedelta(seconds=index)
        envelopes.append(
            {
                "received_at": received_at.isoformat(),
                "event": {
                    "type": "ticker",
                    "product_id": product,
                    "sequence": index,
                    "trade_id": index,
                    "price": str(prices[product]),
                    "size": str(Decimal(rng.randint(1, 1000)) / Decimal(1000)),
                },
            }
        )
    return envelopes


def _time_repeats(fn: Callable[[], None], repeats: int) -> list[float]:
    durations: list[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        durations.append(time.perf_counter() - start)
    return durations


def _result(
    name: str, units_per_run: int, durations: list[float]
) -> BenchmarkResult:
    return BenchmarkResult(
        name=name,
        units_per_run=units_per_run,
        repeats=len(durations),
        median_seconds=statistics.median(durations),
        min_seconds=min(durations),
    )


def run_benchmarks(
    event_count: int = 1000,
    repeats: int = 3,
    seed: int = 42,
) -> list[BenchmarkResult]:
    """Benchmark insert, read queries and rolling stats on synthetic data.

    Each insert repeat uses a fresh temporary database so dedupe
    never turns later repeats into no-ops; the read benchmarks run
    against one pre-populated store.
    """
    if repeats < 1:
        raise ValueError("repeats must be positive")
    envelopes = synthetic_envelopes(event_count, seed=seed)
    prices = [Decimal(env["event"]["price"]) for env in envelopes]
    results: list[BenchmarkResult] = []

    with tempfile.TemporaryDirectory(prefix="marketpulse-bench-") as tmp:
        tmp_path = Path(tmp)

        def insert_once() -> None:
            # A unique file per repeat: reusing one would dedupe.
            db = tmp_path / f"insert-{time.perf_counter_ns()}.db"
            inserted, _ = EventStore(db).insert_batch(envelopes)
            if inserted != event_count:
                raise RuntimeError(
                    f"expected {event_count} inserts, got {inserted}"
                )

        results.append(
            _result("insert_batch", event_count, _time_repeats(insert_once, repeats))
        )

        store = EventStore(tmp_path / "read.db")
        store.insert_batch(envelopes)
        product = DEFAULT_PRODUCTS[0]

        results.append(
            _result(
                "get_latest",
                1,
                _time_repeats(lambda: store.get_latest(product, limit=100), repeats),
            )
        )
        results.append(
            _result("get_stats", 1, _time_repeats(store.get_stats, repeats))
        )

    def stats_once() -> None:
        rolling_stats(prices, window=20)
        summarize(prices)

    results.append(
        _result("rolling_stats", event_count, _time_repeats(stats_once, repeats))
    )
    return results


def format_results(results: Sequence[BenchmarkResult]) -> str:
    """Human-readable table, one benchmark per line."""
    lines = [
        f"{'benchmark':<16} {'units':>8} {'median_ms':>10} "
        f"{'min_ms':>10} {'units/s':>12}"
    ]
    for result in results:
        lines.append(
            f"{result.name:<16} {result.units_per_run:>8} "
            f"{result.median_seconds * 1000:>10.2f} "
            f"{result.min_seconds * 1000:>10.2f} "
            f"{result.throughput_per_second:>12.1f}"
        )
    return "\n".join(lines)


def results_to_json(results: Sequence[BenchmarkResult]) -> str:
    """Machine-readable results, including derived throughput."""
    payload = [
        {**asdict(result), "throughput_per_second": result.throughput_per_second}
        for result in results
    ]
    return json.dumps(payload, indent=2)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run MarketPulse benchmarks")
    parser.add_argument("--events", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of a table"
    )
    parser.add_argument("--output", help="also write the JSON results to this path")
    args = parser.parse_args(argv)
    if args.events < 1 or args.repeats < 1:
        parser.error("--events and --repeats must be positive")
    results = run_benchmarks(
        event_count=args.events, repeats=args.repeats, seed=args.seed
    )
    print(results_to_json(results) if args.json else format_results(results))
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(results_to_json(results) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
