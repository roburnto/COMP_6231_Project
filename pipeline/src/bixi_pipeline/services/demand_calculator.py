"""Average demand per weekday and hour."""

from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from zoneinfo import ZoneInfo

from bixi_pipeline.domain.demand_row import DemandRow
from bixi_pipeline.domain.flow_row import FlowRow

_SECONDS_PER_HOUR = 3_600
_HOURS_PER_DAY = 24


class DemandCalculator:
    """Averages a station's hourly counts and pair flows over a fixed window."""

    def __init__(self, start_hour: int, end_hour: int, timezone: str) -> None:
        """Work out how often each local weekday and hour occurs in the window.

        Args:
            start_hour: First hour included, in epoch seconds.
            end_hour: First hour excluded, in epoch seconds.
            timezone: Name of the local time zone.
        """
        zone = ZoneInfo(timezone)
        self._slots: dict[int, tuple[int, int]] = {}
        for hour in range(start_hour, end_hour, _SECONDS_PER_HOUR):
            local = datetime.fromtimestamp(hour, zone)
            self._slots[hour] = (local.weekday(), local.hour)
        self._occurrences = Counter(self._slots.values())
        self._slot_numbers = {
            hour: weekday * _HOURS_PER_DAY + local_hour
            for hour, (weekday, local_hour) in self._slots.items()
        }

    def slot_of(self, hour: int) -> int | None:
        """Find the local weekday and hour of an hour in the window.

        Args:
            hour: Hour start in epoch seconds.

        Returns:
            Weekday * 24 + local hour, or None if the hour is outside the window.
        """
        return self._slot_numbers.get(hour)

    def averages(self, counts: Mapping[int, list[int]]) -> list[DemandRow]:
        """Average one station's counts.

        Args:
            counts: Departures and arrivals, keyed by hour start in epoch seconds.

        Returns:
            One row per weekday and hour. Hours with no trips count as zero.
        """
        departures: Counter[tuple[int, int]] = Counter()
        arrivals: Counter[tuple[int, int]] = Counter()
        for hour, (departed, arrived) in counts.items():
            slot = self._slots.get(hour)
            if slot is not None:
                departures[slot] += departed
                arrivals[slot] += arrived
        return [
            DemandRow(
                weekday=slot[0],
                hour=slot[1],
                avg_departures=departures[slot] / occurrences,
                avg_arrivals=arrivals[slot] / occurrences,
            )
            for slot, occurrences in sorted(self._occurrences.items())
        ]

    def flow_averages(self, destinations: Mapping[str, Mapping[int, int]]) -> list[FlowRow]:
        """Average one origin's trips to each destination.

        The denominator is the same as in averages, so an origin's flows add up
        to its average departures for trips that ended at a matched station.

        Args:
            destinations: Trip counts per destination, then per slot from slot_of.

        Returns:
            One row per destination and slot with trips. Pairs with no trips are omitted.
        """
        rows = []
        for destination_id, slots in sorted(destinations.items()):
            for slot, trips in sorted(slots.items()):
                weekday, hour = divmod(slot, _HOURS_PER_DAY)
                occurrences = self._occurrences[(weekday, hour)]
                rows.append(FlowRow(weekday, hour, destination_id, trips / occurrences))
        return rows
