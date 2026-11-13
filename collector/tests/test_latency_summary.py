"""Tests for LatencySummary."""

from bixi_collector.domain.latency_summary import LatencySummary


def test_nearest_rank_percentiles() -> None:
    """For 1 to 100 ms, each percentile is the value of that rank."""
    summary = LatencySummary.of([float(v) for v in range(100, 0, -1)])

    assert (summary.p50_ms, summary.p95_ms, summary.p99_ms) == (50.0, 95.0, 99.0)
    assert summary.mean_ms == 50.5
    assert summary.count == 100


def test_small_samples_round_the_rank_up() -> None:
    """With 10 values, p95 and p99 both fall on the largest value."""
    summary = LatencySummary.of([float(v) for v in range(1, 11)])

    assert (summary.p50_ms, summary.p95_ms, summary.p99_ms) == (5.0, 10.0, 10.0)


def test_single_value() -> None:
    """Every percentile of one value is that value."""
    summary = LatencySummary.of([3.0])

    assert (summary.p50_ms, summary.p95_ms, summary.p99_ms) == (3.0, 3.0, 3.0)


def test_no_values() -> None:
    """With no successful requests there are no percentiles."""
    assert LatencySummary.of([]).to_dict() == {
        "count": 0,
        "mean_ms": None,
        "p50_ms": None,
        "p95_ms": None,
        "p99_ms": None,
    }


def test_to_dict_rounds_to_microseconds() -> None:
    """Reported latencies keep three decimal places."""
    assert LatencySummary.of([1.23456]).to_dict()["p50_ms"] == 1.235
