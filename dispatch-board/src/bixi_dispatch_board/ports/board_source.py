"""Interface for reading what the board shows."""

from datetime import datetime
from typing import Protocol

from bixi_dispatch_board.domain.board_reading import BoardReading


class BoardSource(Protocol):
    """Reads stations, their latest state and their forecasts."""

    def read(self, consistency: str, forecast_hour: datetime) -> BoardReading:
        """Read every row the board needs at one consistency level.

        Args:
            consistency: "QUORUM" or "ONE".
            forecast_hour: UTC start of the forecast hour to read.

        Returns:
            The rows read.

        Raises:
            BoardReadError: If any read failed.
        """
        ...
