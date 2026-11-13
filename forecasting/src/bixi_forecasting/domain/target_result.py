"""The outcome of training and testing one target."""

from dataclasses import dataclass
from typing import Any

from bixi_forecasting.domain.accuracy import Accuracy

LIGHTGBM = "lightgbm"
BASELINE = "weekday_hour_average"


@dataclass(frozen=True)
class TargetResult:
    """Test accuracy and training cost for departures or arrivals.

    Attributes:
        target: "departures" or "arrivals".
        lightgbm: Accuracy of the shared LightGBM model on the test period.
        baseline: Accuracy of the station's weekday-and-hour average from the training period.
        stored_baseline: Accuracy of the average read from station_hourly_demand. It is
            informational only, because that table's window is set by the pipeline and is
            not checked against the test period.
        training_seconds: Wall-clock time of distributed training, including restarts.
        attempts: Times the worker group started, so more than one means a restart.
        boost_rounds: Trees in the final model.
    """

    target: str
    lightgbm: Accuracy
    baseline: Accuracy
    stored_baseline: Accuracy
    training_seconds: float
    attempts: int
    boost_rounds: int

    @property
    def winner(self) -> str:
        """Choose the model with the lower mean absolute error.

        Returns:
            LIGHTGBM, or BASELINE when the average does better.
        """
        return LIGHTGBM if self.lightgbm.mae <= self.baseline.mae else BASELINE

    def to_dict(self) -> dict[str, Any]:
        """Convert to JSON-compatible values.

        Returns:
            The result, with the winner used for forecasts.
        """
        return {
            LIGHTGBM: self.lightgbm.to_dict(),
            BASELINE: self.baseline.to_dict(),
            "stored_demand_average_informational": {
                **self.stored_baseline.to_dict(),
                "note": "station_hourly_demand window not verified against the test period",
            },
            "winner": self.winner,
            "training_seconds": round(self.training_seconds, 1),
            "attempts": self.attempts,
            "boost_rounds": self.boost_rounds,
        }
