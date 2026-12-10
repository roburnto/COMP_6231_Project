"""Montreal calendar fields for a set of hours."""

from collections.abc import Sequence
from datetime import datetime

import numpy as np

from bixi_forecasting.services.montreal_time import SECONDS_PER_HOUR, ZONE


class HourCalendar:
    """Local weekday, hour, day of year and date for every hour in a range or set of hours.

    Attributes:
        hours: Hour starts in epoch seconds.
        weekdays: Local weekday, Monday as 0.
        local_hours: Local hour of day.
        days_of_year: Local day of the year, from 1.
        years: Local calendar year.
        day_numbers: Local date as a proleptic Gregorian ordinal.
        slots: Weekday and hour combined as weekday * 24 + hour.
    """

    def __init__(self, start: int, end: int) -> None:
        """Work out the local fields once for the whole range.

        Args:
            start: First hour included, in epoch seconds.
            end: First hour excluded, in epoch seconds.

        Raises:
            ValueError: If the range is empty or not aligned to hours.
        """
        if start % SECONDS_PER_HOUR or end % SECONDS_PER_HOUR or end <= start:
            raise ValueError("the range must be a non-empty run of whole hours")
        self._fill(np.arange(start, end, SECONDS_PER_HOUR, dtype=np.int64))

    @classmethod
    def of_hours(cls, hours: Sequence[int]) -> "HourCalendar":
        """Build a calendar of chosen hours, which need not be consecutive.

        Args:
            hours: Hour starts in epoch seconds, in any order and possibly repeated.

        Returns:
            The calendar of the distinct hours, in time order.

        Raises:
            ValueError: If there are no hours, or one is not aligned to an hour.
        """
        unique = np.unique(np.asarray(hours, dtype=np.int64))
        if not len(unique) or (unique % SECONDS_PER_HOUR).any():
            raise ValueError("the hours must be a non-empty set of whole hours")
        calendar = cls.__new__(cls)
        calendar._fill(unique)
        return calendar

    def _fill(self, hours: np.ndarray) -> None:
        """Work out the local fields of sorted hour starts.

        Args:
            hours: Distinct hour starts in epoch seconds, in time order.
        """
        self.hours = hours
        span = int(hours[-1] - hours[0]) // SECONDS_PER_HOUR + 1
        # Consecutive hours find a position by arithmetic, which training does millions of times.
        self._consecutive = span == len(hours)
        local = [datetime.fromtimestamp(int(hour), ZONE) for hour in self.hours]
        self.weekdays = np.array([moment.weekday() for moment in local], dtype=np.int16)
        self.local_hours = np.array([moment.hour for moment in local], dtype=np.int16)
        self.days_of_year = np.array(
            [moment.timetuple().tm_yday for moment in local], dtype=np.int16
        )
        self.years = np.array([moment.year for moment in local], dtype=np.int32)
        self.day_numbers = np.array([moment.toordinal() for moment in local], dtype=np.int32)
        self.slots = self.weekdays.astype(np.int32) * 24 + self.local_hours

    def __len__(self) -> int:
        """Count the hours in the range.

        Returns:
            The number of hours.
        """
        return len(self.hours)

    def position(self, hour: int) -> int | None:
        """Find an hour's position in the range.

        Args:
            hour: Hour start in epoch seconds.

        Returns:
            The index, or None if the hour is not in the calendar.
        """
        if self._consecutive:
            offset = hour - int(self.hours[0])
            if offset % SECONDS_PER_HOUR:
                return None
            index = offset // SECONDS_PER_HOUR
            return index if 0 <= index < len(self.hours) else None
        index = int(np.searchsorted(self.hours, hour))
        found = index < len(self.hours) and int(self.hours[index]) == hour
        return index if found else None
