"""The time buckets that partition the contract-net tenders."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

MONTREAL = ZoneInfo("America/Montreal")
BUCKET_MINUTES = 10


def bucket_of(at: datetime) -> tuple[date, int]:
    """Find the partition a tender posted at a given time belongs to.

    Tenders are partitioned by Montreal day and 10-minute bucket of that day. A read then only
    scans a few minutes of expired calls and bids, rather than a whole day's tombstones,
    which made reads of one partition per day fail.

    Args:
        at: When the call was posted, in any time zone.

    Returns:
        The Montreal day and the bucket number, from 0 to 143.
    """
    local = at.astimezone(MONTREAL)
    return local.date(), (local.hour * 60 + local.minute) // BUCKET_MINUTES


def recent_buckets(now: datetime, ttl_seconds: int) -> list[tuple[date, int]]:
    """List the partitions that can still hold live tenders, oldest first.

    A tender lives at most its TTL after it is posted, so the buckets from that long ago up to
    now hold every live tender, across midnight too.

    Args:
        now: The current time.
        ttl_seconds: Lifetime of calls, bids and awards.

    Returns:
        Each bucket from now minus the TTL to now, without repeats.
    """
    buckets: list[tuple[date, int]] = []
    at = now - timedelta(seconds=ttl_seconds)
    while at <= now:
        bucket = bucket_of(at)
        if bucket not in buckets:
            buckets.append(bucket)
        at += timedelta(minutes=BUCKET_MINUTES)
    if bucket_of(now) not in buckets:
        buckets.append(bucket_of(now))
    return buckets
