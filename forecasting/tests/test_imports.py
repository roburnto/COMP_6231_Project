"""Tests that the Ray jobs import against the installed Ray Train and LightGBM."""

import importlib

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "bixi_forecasting.__main__",
        "bixi_forecasting.jobs.training_run",
        "bixi_forecasting.jobs.train_loop",
        "bixi_forecasting.jobs.remote_tasks",
    ],
)
def test_module_imports(module: str) -> None:
    """The driver and worker code load without a running cluster."""
    importlib.import_module(module)
