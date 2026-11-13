"""Interface for storing forecasts."""

from collections.abc import Sequence
from typing import Protocol

from bixi_forecasting.domain.forecast_row import ForecastRow


class ForecastWriter(Protocol):
    """Stores predicted demand so that rerunning overwrites the same rows."""

    def write(self, rows: Sequence[ForecastRow]) -> int:
        """Store forecast rows.

        Args:
            rows: The rows to store.

        Returns:
            The number of rows written.
        """
        ...
