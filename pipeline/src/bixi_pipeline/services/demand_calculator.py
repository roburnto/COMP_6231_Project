"""Average demand per weekday and hour."""

from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from zoneinfo import ZoneInfo

from bixi_pipeline.domain.demand_row import DemandRow

_SECONDS_PER_HOUR = 3_600


class DemandCalculator:
    """Averages a station's hourly counts over a fixed window."""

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
