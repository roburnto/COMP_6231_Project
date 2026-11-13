"""The training and test periods."""

from dataclasses import dataclass
from datetime import date

from bixi_forecasting.services.montreal_time import local_midnight


@dataclass(frozen=True)
class EvaluationSplit:
    """Hours used to train the model and hours held out to test it.

    Attributes:
        train_start: First training hour, in epoch seconds.
        test_start: First test hour, in epoch seconds. Training stops just before it.
        test_end: First hour after the test period, in epoch seconds.
    """

    train_start: int
    test_start: int
    test_end: int

    @classmethod
    def from_dates(cls, train_start: date, test_start: date, test_end: date) -> "EvaluationSplit":
        """Build a split from Montreal calendar dates.

        Args:
            train_start: First local date used for training.
            test_start: First local date held out for testing.
            test_end: First local date after the test period.

        Returns:
            The split.

        Raises:
            ValueError: If the dates are not in increasing order.
        """
        if not train_start < test_start < test_end:
            raise ValueError("the split dates must be in increasing order")
        return cls(
            local_midnight(train_start), local_midnight(test_start), local_midnight(test_end)
        )
