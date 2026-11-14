"""Tests for saving and resuming models, using a small local LightGBM fit."""

from types import SimpleNamespace

import lightgbm as lgb
import numpy as np
import pytest

from bixi_forecasting.jobs.checkpoint_callback import CheckpointCallback
from bixi_forecasting.jobs.checkpoint_store import CheckpointStore
from bixi_forecasting.services.feature_building import FEATURE_NAMES, STATION_FEATURE
from bixi_forecasting.services.model_params import training_params


def _dataset() -> lgb.Dataset:
    """Build a small dataset where demand depends on the station and the hour."""
    generator = np.random.default_rng(0)
    rows = 4_000
    features = np.zeros((rows, len(FEATURE_NAMES)), dtype=np.float32)
    features[:, 0] = generator.integers(0, 5, rows)
    features[:, 2] = generator.integers(0, 24, rows)
    labels = generator.poisson(1 + features[:, 0] + (features[:, 2] == 8) * 5)
    return lgb.Dataset(
        features,
        label=labels,
        feature_name=list(FEATURE_NAMES),
        categorical_feature=[STATION_FEATURE],
        params={"min_data_in_bin": 1},
    )


def test_store_keeps_the_model_with_the_most_rounds() -> None:
    """A late, older checkpoint never replaces a newer one."""
    store = CheckpointStore()
    store.save("departures", "new", 40)
    store.save("departures", "old", 20)
    store.record_attempt("departures")

    assert store.latest("departures") == ("new", 40)
    assert store.latest("arrivals") is None
    assert store.attempts("departures") == 1


def test_callback_rejects_a_zero_interval() -> None:
    """A zero interval would never checkpoint."""
    with pytest.raises(ValueError):
        CheckpointCallback(lambda model, rounds: None, 0)


def test_callback_saves_every_interval_but_not_the_last_round() -> None:
    """With 10 rounds and an interval of 4, checkpoints hold 4 and 8 rounds."""
    saved: list[int] = []
    callback = CheckpointCallback(lambda model, rounds: saved.append(rounds), 4)
    model = SimpleNamespace(model_to_string=lambda: "model")
    for iteration in range(10):
        callback(SimpleNamespace(iteration=iteration, end_iteration=10, model=model))

    assert saved == [4, 8]


def test_resuming_from_a_checkpoint_reaches_the_full_round_count() -> None:
    """A run stopped after a checkpoint continues to the same number of trees."""
    store = CheckpointStore()
    params = training_params(1)
    callback = CheckpointCallback(lambda model, rounds: store.save("t", model, rounds), 5)
    full = lgb.train(params, _dataset(), num_boost_round=12, callbacks=[callback])
    text, done = store.latest("t")
    resumed = lgb.train(
        params,
        _dataset(),
        num_boost_round=12 - done,
        init_model=lgb.Booster(model_str=text),
    )
    probe = np.zeros((2, len(FEATURE_NAMES)), dtype=np.float32)
    probe[1, 0] = 4
    probe[1, 2] = 8

    assert done == 10
    assert resumed.current_iteration() == full.current_iteration() == 12
    assert (resumed.predict(probe) > 0).all()
    assert resumed.predict(probe)[1] > resumed.predict(probe)[0]
