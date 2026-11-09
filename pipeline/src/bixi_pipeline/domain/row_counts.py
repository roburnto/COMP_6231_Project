"""Counters that account for every input row."""

from dataclasses import dataclass, fields


@dataclass
class RowCounts:
    """Tallies from cleaning trip rows.

    Attributes:
        rows: Rows read from the CSV.
        malformed: Rows with the wrong shape or an unreadable start time.
        both_matched: Rows with both stations matched.
        start_only: Rows with only the start station matched.
        end_only: Rows with only the end station matched.
        neither_matched: Rows with no station matched.
        excluded_from_counts: Rows whose duration keeps them out of hourly counts.
        endpoints: Trip ends with a station name.
        endpoints_matched: Trip ends matched to a current station.
        trip_rows: Rows written to station_trips_by_day.
    """

    rows: int = 0
    malformed: int = 0
    both_matched: int = 0
    start_only: int = 0
    end_only: int = 0
    neither_matched: int = 0
    excluded_from_counts: int = 0
    endpoints: int = 0
    endpoints_matched: int = 0
    trip_rows: int = 0

    @property
    def accounted(self) -> int:
        """Return how many rows fall into exactly one outcome."""
        return (
            self.malformed
            + self.both_matched
            + self.start_only
            + self.end_only
            + self.neither_matched
        )

    def add(self, other: "RowCounts") -> None:
        """Add another set of counters to this one.

        Args:
            other: The counters to add.
        """
        for field in fields(self):
            setattr(self, field.name, getattr(self, field.name) + getattr(other, field.name))
