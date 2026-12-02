"""The training function that every Ray Train worker runs."""

from typing import Any

import lightgbm as lgb
import numpy as np
import ray
import ray.train
from ray.train.lightgbm import get_network_params

from bixi_forecasting.domain.labelled_rows import LabelledRows
from bixi_forecasting.jobs.checkpoint_callback import CheckpointCallback
from bixi_forecasting.jobs.progress_callback import ProgressCallback
from bixi_forecasting.services.feature_building import FEATURE_NAMES, STATION_FEATURE
from bixi_forecasting.services.model_params import training_params
from bixi_forecasting.services.network_ports import pin_listen_ports


def train_per_worker(config: dict[str, Any]) -> None:
    """Train this worker's share of one shared model.

    Each worker builds a dataset from its own part of the training rows, and
    LightGBM's data-parallel learner combines the workers' histograms over the
    network, so every worker grows the same trees. Rank 0 sends checkpoints to the
    checkpoint store, and reports its rounds there every few rounds for the demo
    console. After a restart, every worker resumes from the latest checkpoint.

    Args:
        config: The target name and column, the per-rank lists of row references,
            the checkpoint store, the total rounds, the checkpoint and progress
            intervals and the threads per worker.
    """
    context = ray.train.get_context()
    rank = context.get_world_rank()
    target = config["target"]
    store = config["store"]
    rows = LabelledRows.concat(ray.get(list(config["shards"][rank])))
    dataset = lgb.Dataset(
        rows.features,
        label=np.ascontiguousarray(rows.labels[:, config["target_index"]]),
        feature_name=list(FEATURE_NAMES),
        categorical_feature=[STATION_FEATURE],
        free_raw_data=True,
    )
    if rank == 0:
        ray.get(store.record_attempt.remote(target))
    latest = ray.get(store.latest.remote(target))
    init_model = None
    done = 0
    if latest is not None:
        text, done = latest
        init_model = lgb.Booster(model_str=text)
    if rank == 0:
        # Fire and forget, so a slow actor never holds training up.
        store.report_rounds.remote(target, done)
    if done >= config["rounds"]:
        return
    network = get_network_params()
    if config["listen_port"]:
        slot = ray.get(store.port_slot.remote(str(network["machines"])))
        network = pin_listen_ports(
            network, rank, config["listen_port"], config["listen_ports"], slot
        )
    params = {
        **training_params(config["threads"]),
        "tree_learner": "data",
        "pre_partition": True,
        **network,
    }
    callbacks = []
    if rank == 0:
        callbacks.append(
            CheckpointCallback(
                lambda model, rounds: ray.get(store.save.remote(target, model, rounds)),
                config["checkpoint_every"],
            )
        )
        callbacks.append(
            ProgressCallback(
                lambda rounds: store.report_rounds.remote(target, rounds),
                config["progress_every"],
            )
        )
    booster = lgb.train(
        params,
        dataset,
        num_boost_round=config["rounds"] - done,
        init_model=init_model,
        callbacks=callbacks,
    )
    if rank == 0:
        ray.get(store.save.remote(target, booster.model_to_string(), config["rounds"]))
