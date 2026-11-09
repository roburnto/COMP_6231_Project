"""Operations on per-station hourly counts.

Counts are held as station ID, then hour start in epoch seconds, then
[departures, arrivals].
"""

import zlib
from collections.abc import Iterable

HourlyCounts = dict[str, dict[int, list[int]]]


def add_count(
    counts: HourlyCounts,
    station_id: str,
    hour: int,
    departures: int,
    arrivals: int,
) -> None:
    """Add to one station's count for one hour.

    Args:
        counts: The counts to update.
        station_id: The station.
        hour: Hour start in epoch seconds.
        departures: Departures to add.
        arrivals: Arrivals to add.
    """
    cell = counts.setdefault(station_id, {}).setdefault(hour, [0, 0])
    cell[0] += departures
    cell[1] += arrivals


def partition_of(station_id: str, partitions: int) -> int:
    """Choose a reducer for a station, the same in every process.

    Args:
        station_id: The station.
        partitions: Number of reducers.

    Returns:
        The reducer index.
    """
    # Python's built-in hash differs between processes, so it cannot route work across workers.
    return zlib.crc32(station_id.encode("utf-8")) % partitions


def split_by_partition(counts: HourlyCounts, partitions: int) -> list[HourlyCounts]:
    """Split counts into one group per reducer.

    Args:
        counts: The counts to split.
        partitions: Number of reducers.

    Returns:
        One group of counts per reducer.
    """
    groups: list[HourlyCounts] = [{} for _ in range(partitions)]
    for station_id, hours in counts.items():
        groups[partition_of(station_id, partitions)][station_id] = hours
    return groups


def merge_counts(partials: Iterable[HourlyCounts]) -> HourlyCounts:
    """Add partial counts together.

    Args:
        partials: The counts from each map task.

    Returns:
        The combined counts.
    """
    merged: HourlyCounts = {}
    for partial in partials:
        for station_id, hours in partial.items():
            for hour, (departures, arrivals) in hours.items():
                add_count(merged, station_id, hour, departures, arrivals)
    return merged
