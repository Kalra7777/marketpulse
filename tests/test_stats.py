"""Offline tests for rolling statistics (Day 5)."""

from decimal import Decimal

import pytest

from marketpulse.stats import rolling_stats, summarize, vwap

D = Decimal


def test_rolling_stats_full_windows_only():
    prices = [D("10"), D("20"), D("30"), D("40")]
    result = rolling_stats(prices, window=3)
    assert [point.end_index for point in result] == [2, 3]
    assert result[0].mean == D("20")
    assert result[0].minimum == D("10")
    assert result[0].maximum == D("30")
    assert result[1].mean == D("30")
    assert all(point.count == 3 for point in result)


def test_rolling_stats_series_shorter_than_window_is_empty():
    assert rolling_stats([D("1"), D("2")], window=5) == []
    assert rolling_stats([], window=5) == []


def test_rolling_stats_rejects_non_positive_window():
    with pytest.raises(ValueError):
        rolling_stats([D("1")], window=0)


def test_summarize_basic_series():
    summary = summarize([D("100"), D("110"), D("90")])
    assert summary.count == 3
    assert summary.first == D("100")
    assert summary.last == D("90")
    assert summary.mean == D("100")
    assert summary.minimum == D("90")
    assert summary.maximum == D("110")
    assert summary.change == D("-10")
    assert summary.percent_change == D("-10")
    # population stdev of 100, 110, 90 is sqrt(200/3)
    assert summary.stdev == (D(200) / D(3)).sqrt()


def test_summarize_empty_series():
    summary = summarize([])
    assert summary.count == 0
    assert summary.mean is None
    assert summary.percent_change is None


def test_summarize_single_price_has_zero_stdev():
    summary = summarize([D("42.5")])
    assert summary.count == 1
    assert summary.stdev == D("0")
    assert summary.change == D("0")
    assert summary.percent_change == D("0")


def test_vwap_weights_by_size():
    result = vwap([D("100"), D("110")], [D("3"), D("1")])
    assert result == D("102.5")


def test_vwap_zero_size_and_length_mismatch():
    assert vwap([D("100")], [D("0")]) is None
    with pytest.raises(ValueError):
        vwap([D("100")], [D("1"), D("2")])
