"""Tests for MAE, RMSE and choosing the winning model."""

import numpy as np
import pytest

from bixi_forecasting.domain.accuracy import Accuracy
from bixi_forecasting.domain.target_result import BASELINE, LIGHTGBM, TargetResult


def test_mae_and_rmse_match_hand_calculation() -> None:
    """Errors of 1, -1, 2 and 0 give an MAE of 1 and an RMSE of the square root of 1.5."""
    accuracy = Accuracy.between(np.array([1, 2, 0, 4]), np.array([2, 1, 2, 4]))

    assert accuracy.mae == pytest.approx(1.0)
    assert accuracy.rmse == pytest.approx(1.5**0.5)


@pytest.mark.parametrize(("actual", "predicted"), [([], []), ([1, 2], [1])])
def test_accuracy_rejects_empty_or_mismatched_values(actual: list, predicted: list) -> None:
    """Metrics never silently cover the wrong rows."""
    with pytest.raises(ValueError):
        Accuracy.between(np.array(actual), np.array(predicted))


def _result(model_mae: float, baseline_mae: float) -> TargetResult:
    """Build a result with the given errors."""
    return TargetResult(
        target="departures",
        lightgbm=Accuracy(model_mae, 1.0),
        baseline=Accuracy(baseline_mae, 1.0),
        stored_baseline=Accuracy(9.0, 9.0),
        training_seconds=12.34,
        attempts=2,
        boost_rounds=200,
    )


def test_lower_mae_wins() -> None:
    """The model with the lower MAE is used for forecasts."""
    assert _result(0.5, 0.6).winner == LIGHTGBM
    assert _result(0.7, 0.6).winner == BASELINE


def test_result_dict_names_the_winner() -> None:
    """The report states both errors, the winner and whether training restarted."""
    summary = _result(0.5, 0.6).to_dict()

    assert summary["winner"] == LIGHTGBM
    assert summary[BASELINE] == {"mae": 0.6, "rmse": 1.0}
    assert summary["attempts"] == 2
    assert summary["training_seconds"] == 12.3
