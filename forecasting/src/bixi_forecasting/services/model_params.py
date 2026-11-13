"""LightGBM settings shared by distributed training and local tests."""

from typing import Any

from bixi_forecasting.services.feature_building import FEATURE_NAMES, STATION_FEATURE

# Enough bins for every station, so no station shares a category bin with another.
_STATION_BINS = 4_096
_DEFAULT_BINS = 255


def training_params(num_threads: int, seed: int = 6231) -> dict[str, Any]:
    """Build the parameters of the shared demand model.

    Args:
        num_threads: Threads each worker uses, matching its reserved CPUs.
        seed: Seed for repeatable training.

    Returns:
        Parameters for lightgbm.train, without the distributed network settings.
    """
    bins = [_DEFAULT_BINS] * len(FEATURE_NAMES)
    bins[STATION_FEATURE] = _STATION_BINS
    return {
        # Hourly trip counts are non-negative counts, which a Poisson loss models directly.
        "objective": "poisson",
        "metric": ["l1", "l2"],
        "learning_rate": 0.1,
        "num_leaves": 63,
        "min_data_in_leaf": 200,
        "max_bin_by_feature": bins,
        "max_cat_threshold": 64,
        "num_threads": num_threads,
        "seed": seed,
        "deterministic": True,
        "verbosity": -1,
    }
