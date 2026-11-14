"""Forecast error measures."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Accuracy:
    """Error of one set of predictions.

    Attributes:
        mae: Mean absolute error, in trips per station-hour.
        rmse: Root mean squared error, in trips per station-hour.
    """

    mae: float
    rmse: float

    @classmethod
    def between(cls, actual: np.ndarray, predicted: np.ndarray) -> "Accuracy":
        """Measure predictions against what happened.

        Args:
            actual: Observed values.
            predicted: Predicted values, in the same order.

        Returns:
            The errors.

        Raises:
            ValueError: If there are no values or the lengths differ.
        """
        if len(actual) == 0 or len(actual) != len(predicted):
            raise ValueError("accuracy needs equal, non-empty sets of values")
        errors = np.asarray(predicted, dtype=np.float64) - np.asarray(actual, dtype=np.float64)
        return cls(float(np.mean(np.abs(errors))), float(np.sqrt(np.mean(errors**2))))

    def to_dict(self) -> dict[str, float]:
        """Convert to JSON-compatible values.

        Returns:
            The rounded errors.
        """
        return {"mae": round(self.mae, 4), "rmse": round(self.rmse, 4)}
