"""Offline tests for the Day 6 benchmarks.

Uses tiny event counts so the suite stays fast; the synthetic data
is seeded, so generation is checked for exact reproducibility.
"""

import json

import pytest

from marketpulse.benchmarks import (
    format_results,
    main,
    results_to_json,
    run_benchmarks,
    synthetic_envelopes,
)


def test_synthetic_envelopes_are_deterministic():
    first = synthetic_envelopes(10, seed=7)
    second = synthetic_envelopes(10, seed=7)
    assert first == second
    assert synthetic_envelopes(10, seed=8) != first


def test_synthetic_envelopes_shape_and_unique_trades():
    envelopes = synthetic_envelopes(6)
    assert [env["event"]["product_id"] for env in envelopes] == [
        "BTC-USD",
        "ETH-USD",
    ] * 3
    trade_ids = [env["event"]["trade_id"] for env in envelopes]
    assert len(set(trade_ids)) == 6
    assert all(env["event"]["type"] == "ticker" for env in envelopes)
    assert all(float(env["event"]["price"]) > 0 for env in envelopes)


def test_synthetic_envelopes_rejects_bad_inputs():
    with pytest.raises(ValueError):
        synthetic_envelopes(0)
    with pytest.raises(ValueError):
        synthetic_envelopes(1, products=())


def test_run_benchmarks_reports_all_paths():
    results = run_benchmarks(event_count=30, repeats=2, seed=1)
    assert [result.name for result in results] == [
        "insert_batch",
        "get_latest",
        "get_stats",
        "rolling_stats",
    ]
    for result in results:
        assert result.repeats == 2
        assert result.median_seconds >= result.min_seconds > 0
        assert result.throughput_per_second > 0
    by_name = {result.name: result for result in results}
    assert by_name["insert_batch"].units_per_run == 30
    assert by_name["rolling_stats"].units_per_run == 30
    assert by_name["get_latest"].units_per_run == 1


def test_run_benchmarks_rejects_bad_repeats():
    with pytest.raises(ValueError):
        run_benchmarks(event_count=1, repeats=0)


def test_format_and_json_results():
    results = run_benchmarks(event_count=10, repeats=1, seed=3)
    table = format_results(results)
    assert "insert_batch" in table
    assert "units/s" in table
    payload = json.loads(results_to_json(results))
    assert payload[0]["name"] == "insert_batch"
    assert payload[0]["throughput_per_second"] > 0


def test_main_json_output(capsys):
    assert main(["--events", "10", "--repeats", "1", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload) == 4
