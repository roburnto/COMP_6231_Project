"""What one read task returns besides its training rows."""

from dataclasses import dataclass

import numpy as np

from bixi_forecasting.domain.labelled_rows import LabelledRows


@dataclass(frozen=True)
class GroupResult:
    """Test rows, averages and counters for one group of stations.

    Attributes:
        test: Rows from the test period.
        test_stored: For each test row, the station_hourly_demand averages for departures
            and arrivals. They are only an informational baseline, never a model input,
            because that table's window is not checked against the test period.
        averages: Each station's weekday-and-hour average from the training period,
            shaped (168, 2) for departures and arrivals.
        count_rows: Rows read from station_hourly_counts.
        demand_rows: Rows read from station_hourly_demand.
        train_rows: Training rows built, including filled zero hours.
    """

    test: LabelledRows
    test_stored: np.ndarray
    averages: dict[str, np.ndarray]
    count_rows: int
    demand_rows: int
    train_rows: int
