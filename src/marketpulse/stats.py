"""Rolling statistics over stored ticker prices.

Day 5: pure, offline-testable statistics used by the FastAPI layer.
(Edit verified from phone, 2026-12-21.)
Prices stay as Decimal end to end so no precision is lost to float
conversion; callers serialise them as strings.

All functions take prices in chronological order (oldest first), which
is the order replay and the API return them in.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional, Sequence


@dataclass(frozen=True)
class RollingWindow:
    """Statistics for one full rolling window ending at ``end_index``."""

    end_index: int  # index into the input series, inclusive
    count: int
    mean: Decimal
    minimum: Decimal
    maximum: Decimal


@dataclass(frozen=True)
class PriceSummary:
    """Summary statistics for a whole price series.

    Every field except ``count`` is None for an empty series, and
    ``percent_change`` is None when the first price is zero.
    """

    count: int
    first: Optional[Decimal]
    last: Optional[Decimal]
    mean: Optional[Decimal]
    minimum: Optional[Decimal]
    maximum: Optional[Decimal]
    stdev: Optional[Decimal]  # population standard deviation
    change: Optional[Decimal]
    percent_change: Optional[Decimal]


def rolling_stats(prices: Sequence[Decimal], window: int) -> list[RollingWindow]:
    """Mean/min/max for every full window of ``window`` consecutive prices.

    Returns an empty list when the series is shorter than the window:
    partial windows are not reported, so every result is comparable.
    """
    if window <= 0:
        raise ValueError("window must be positive")
    results: list[RollingWindow] = []
    for end in range(window - 1, len(prices)):
        chunk = prices[end - window + 1 : end + 1]
        results.append(
            RollingWindow(
                end_index=end,
                count=window,
                mean=sum(chunk) / window,
                minimum=min(chunk),
                maximum=max(chunk),
            )
        )
    return results


def summarize(prices: Sequence[Decimal]) -> PriceSummary:
    """Summary statistics for a chronological price series."""
    if not prices:
        return PriceSummary(
            count=0,
            first=None,
            last=None,
            mean=None,
            minimum=None,
            maximum=None,
            stdev=None,
            change=None,
            percent_change=None,
        )
    count = len(prices)
    mean = sum(prices) / count
    variance = sum((price - mean) ** 2 for price in prices) / count
    change = prices[-1] - prices[0]
    percent_change = (change / prices[0] * 100) if prices[0] != 0 else None
    return PriceSummary(
        count=count,
        first=prices[0],
        last=prices[-1],
        mean=mean,
        minimum=min(prices),
        maximum=max(prices),
        stdev=variance.sqrt(),
        change=change,
        percent_change=percent_change,
    )


def vwap(prices: Sequence[Decimal], sizes: Sequence[Decimal]) -> Optional[Decimal]:
    """Volume-weighted average price, or None when total size is zero."""
    if len(prices) != len(sizes):
        raise ValueError("prices and sizes must have the same length")
    total_size = sum(sizes)
    if total_size == 0:
        return None
    weighted = sum(price * size for price, size in zip(prices, sizes))
    return weighted / total_size
