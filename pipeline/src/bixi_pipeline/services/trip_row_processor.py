"""Cleaning trip rows into events, counts and tallies."""

import csv
from datetime import UTC, date, datetime
from uuid import NAMESPACE_DNS, uuid5
from zoneinfo import ZoneInfo

from bixi_pipeline.domain.row_counts import RowCounts
from bixi_pipeline.domain.trip_event import TripEvent
from bixi_pipeline.services.arrondissement_counts import ArrondissementCounts, add_arrondissement
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.hourly_counts import HourlyCounts, add_count
from bixi_pipeline.services.pair_flows import PairFlows, add_flow
from bixi_pipeline.services.station_matcher import StationMatcher

EXPECTED_HEADER = [
    "STARTSTATIONNAME",
    "STARTSTATIONARRONDISSEMENT",
    "STARTSTATIONLATITUDE",
    "STARTSTATIONLONGITUDE",
    "ENDSTATIONNAME",
    "ENDSTATIONARRONDISSEMENT",
    "ENDSTATIONLATITUDE",
    "ENDSTATIONLONGITUDE",
    "STARTTIMEMS",
    "ENDTIMEMS",
]

_START_NAME, _START_ARRONDISSEMENT, _START_LAT, _START_LON = 0, 1, 2, 3
_END_NAME, _END_ARRONDISSEMENT, _END_LAT, _END_LON = 4, 5, 6, 7
_START_MS, _END_MS = 8, 9

_MIN_COUNTED_MS = 60_000
_MAX_COUNTED_MS = 86_400_000
_MS_PER_HOUR = 3_600_000
_SECONDS_PER_HOUR = 3_600

_LOCAL_TIMEZONE = ZoneInfo("America/Montreal")
_TRIP_NAMESPACE = uuid5(NAMESPACE_DNS, "comp6231-bixi-trips")


class TripRowProcessor:
    """Turns raw CSV lines into trip events, hourly counts, flows and row tallies."""

    def __init__(
        self, matcher: StationMatcher, calculator: DemandCalculator, build_events: bool
    ) -> None:
        """Initialize the processor.

        Args:
            matcher: Matches trip endpoints to stations.
            calculator: Gives the local weekday and hour of each counted flow.
            build_events: Whether to build individual trip events.
        """
        self._matcher = matcher
        self._calculator = calculator
        self._build_events = build_events
        self._events: list[TripEvent] = []
        self._local_days: dict[int, date] = {}
        self.counts = RowCounts()
        self.hourly: HourlyCounts = {}
        self.flows: PairFlows = {}
        self.arrondissements: ArrondissementCounts = {}

    def process(self, line: str) -> None:
        """Clean one CSV line.

        Args:
            line: The line, without its line ending.
        """
        self.counts.rows += 1
        try:
            fields = next(csv.reader([line]))
            start_ms = int(fields[_START_MS]) if len(fields) == len(EXPECTED_HEADER) else None
        except (csv.Error, ValueError, StopIteration):
            start_ms = None
        if start_ms is None:
            self.counts.malformed += 1
            return

        end_ms = self._optional_int(fields[_END_MS])
        start_id = self._match(fields[_START_NAME], fields[_START_LAT], fields[_START_LON])
        end_id = self._match(fields[_END_NAME], fields[_END_LAT], fields[_END_LON])
        self._tally_outcome(start_id, end_id)
        if start_id is not None:
            add_arrondissement(self.arrondissements, start_id, fields[_START_ARRONDISSEMENT])
        if end_id is not None:
            add_arrondissement(self.arrondissements, end_id, fields[_END_ARRONDISSEMENT])
        self._count_hours(start_id, end_id, start_ms, end_ms)
        if self._build_events:
            self._add_events(line, start_id, end_id, start_ms, end_ms)

    @property
    def pending_events(self) -> int:
        """Return how many events are waiting to be written."""
        return len(self._events)

    def drain_events(self) -> list[TripEvent]:
        """Remove and return the events built so far.

        Returns:
            The events waiting to be written.
        """
        events, self._events = self._events, []
        return events

    @staticmethod
    def _optional_int(text: str) -> int | None:
        """Parse an integer that may be missing.

        Args:
            text: The field text.

        Returns:
            The value, or None if it is not an integer.
        """
        try:
            return int(text)
        except ValueError:
            return None

    def _match(self, name: str, latitude: str, longitude: str) -> str | None:
        """Match one endpoint and update the endpoint tallies.

        Args:
            name: Station name from the CSV.
            latitude: Latitude text from the CSV.
            longitude: Longitude text from the CSV.

        Returns:
            The station ID, or None if nothing matches.
        """
        if not name.strip():
            return None
        self.counts.endpoints += 1
        station_id = self._matcher.match(name, latitude, longitude)
        if station_id is not None:
            self.counts.endpoints_matched += 1
        return station_id

    def _tally_outcome(self, start_id: str | None, end_id: str | None) -> None:
        """Record which single outcome a row has.

        Args:
            start_id: The matched start station, if any.
            end_id: The matched end station, if any.
        """
        if start_id is not None and end_id is not None:
            self.counts.both_matched += 1
        elif start_id is not None:
            self.counts.start_only += 1
        elif end_id is not None:
            self.counts.end_only += 1
        else:
            self.counts.neither_matched += 1

    def _count_hours(
        self,
        start_id: str | None,
        end_id: str | None,
        start_ms: int,
        end_ms: int | None,
    ) -> None:
        """Add a trip to the hourly counts and flows unless its duration is implausible.

        Flows only count trips with both ends matched that start inside the
        calculator's window, so they use the same trips as average departures.

        Args:
            start_id: The matched start station, if any.
            end_id: The matched end station, if any.
            start_ms: Start time in epoch milliseconds.
            end_ms: End time in epoch milliseconds, if known.
        """
        if end_ms is not None and not _MIN_COUNTED_MS <= end_ms - start_ms <= _MAX_COUNTED_MS:
            self.counts.excluded_from_counts += 1
            return
        if start_id is not None:
            add_count(self.hourly, start_id, self._hour_start(start_ms), 1, 0)
        if end_id is not None and end_ms is not None:
            add_count(self.hourly, end_id, self._hour_start(end_ms), 0, 1)
        if start_id is not None and end_id is not None:
            slot = self._calculator.slot_of(self._hour_start(start_ms))
            if slot is not None:
                add_flow(self.flows, start_id, end_id, slot)

    @staticmethod
    def _hour_start(epoch_ms: int) -> int:
        """Round a time down to the start of its hour.

        Args:
            epoch_ms: Time in epoch milliseconds.

        Returns:
            The hour's start in epoch seconds.
        """
        return epoch_ms // _MS_PER_HOUR * _SECONDS_PER_HOUR

    def _local_day(self, epoch_ms: int) -> date:
        """Find the Montreal date for a time.

        Args:
            epoch_ms: Time in epoch milliseconds.

        Returns:
            The local date.
        """
        # Montreal's offset is a whole number of hours, so one hour always has one local date.
        hour = self._hour_start(epoch_ms)
        if hour not in self._local_days:
            self._local_days[hour] = datetime.fromtimestamp(hour, _LOCAL_TIMEZONE).date()
        return self._local_days[hour]

    def _add_events(
        self,
        line: str,
        start_id: str | None,
        end_id: str | None,
        start_ms: int,
        end_ms: int | None,
    ) -> None:
        """Build the departure and arrival events for a trip.

        Args:
            line: The raw CSV line, which determines the trip ID.
            start_id: The matched start station, if any.
            end_id: The matched end station, if any.
            start_ms: Start time in epoch milliseconds.
            end_ms: End time in epoch milliseconds, if known.
        """
        trip_id = uuid5(_TRIP_NAMESPACE, line)
        duration = None if end_ms is None else (end_ms - start_ms) // 1000
        if start_id is not None:
            self._events.append(
                TripEvent(
                    station_id=start_id,
                    day=self._local_day(start_ms),
                    event_time=datetime.fromtimestamp(start_ms / 1000, UTC),
                    trip_id=trip_id,
                    direction="departure",
                    other_station_id=end_id,
                    duration_sec=duration,
                )
            )
        if end_id is not None and end_ms is not None:
            self._events.append(
                TripEvent(
                    station_id=end_id,
                    day=self._local_day(end_ms),
                    event_time=datetime.fromtimestamp(end_ms / 1000, UTC),
                    trip_id=trip_id,
                    direction="arrival",
                    other_station_id=start_id,
                    duration_sec=duration,
                )
            )
