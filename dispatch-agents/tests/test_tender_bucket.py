"""Tests for the tender buckets."""

from datetime import UTC, date, datetime

from bixi_dispatch_agents.domain.tender_bucket import bucket_of, recent_buckets


def test_bucket_is_the_ten_minute_slot_of_the_montreal_day() -> None:
    """20:41 UTC is 15:41 in Montreal in November, which is bucket 94."""
    assert bucket_of(datetime(2026, 11, 13, 20, 41, tzinfo=UTC)) == (date(2026, 11, 13), 94)


def test_recent_buckets_cover_the_ttl_across_midnight() -> None:
    """Just after midnight, the previous day's last bucket still holds live tenders."""
    just_after_midnight = datetime(2026, 11, 14, 5, 3, tzinfo=UTC)

    assert recent_buckets(just_after_midnight, 600) == [
        (date(2026, 11, 13), 143),
        (date(2026, 11, 14), 0),
    ]


def test_a_longer_ttl_reads_more_buckets() -> None:
    """A 25-minute TTL reaches back three buckets, plus the current one."""
    now = datetime(2026, 11, 13, 20, 41, tzinfo=UTC)

    assert recent_buckets(now, 1500) == [
        (date(2026, 11, 13), 91),
        (date(2026, 11, 13), 92),
        (date(2026, 11, 13), 93),
        (date(2026, 11, 13), 94),
    ]
