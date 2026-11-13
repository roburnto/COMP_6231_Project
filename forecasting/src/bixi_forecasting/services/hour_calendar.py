"""Montreal calendar fields for a run of consecutive hours."""

from datetime import datetime

import numpy as np

from bixi_forecasting.services.montreal_time import SECONDS_PER_HOUR, ZONE


class HourCalendar:
    """Local weekday, hour, day of year and date for every hour in a range.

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
        self.hours = np.arange(start, end, SECONDS_PER_HOUR, dtype=np.int64)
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
            The index, or None if the hour is outside the range or not aligned.
        """
        offset = hour - int(self.hours[0])
        if offset % SECONDS_PER_HOUR:
            return None
        index = offset // SECONDS_PER_HOUR
        return index if 0 <= index < len(self.hours) else None
