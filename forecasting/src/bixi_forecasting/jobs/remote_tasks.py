"""Ray tasks that run on the workers."""

from collections.abc import Sequence

import ray

from bixi_forecasting.adapters.cassandra_history_reader import CassandraHistoryReader
from bixi_forecasting.adapters.cassandra_session import open_session
from bixi_forecasting.domain.cassandra_config import CassandraConfig
from bixi_forecasting.domain.evaluation_split import EvaluationSplit
from bixi_forecasting.domain.group_result import GroupResult
from bixi_forecasting.domain.labelled_rows import LabelledRows
from bixi_forecasting.ports.history_source import HistorySource
from bixi_forecasting.services.group_processing import process_group
from bixi_forecasting.services.hour_calendar import HourCalendar

_RETRIES = 5


# A lost result is rebuilt by rerunning this task, so training data survives a lost worker.
@ray.remote(max_retries=_RETRIES, retry_exceptions=True, scheduling_strategy="SPREAD")
def read_group(
    stations: Sequence[tuple[str, int]],
    config: CassandraConfig,
    split: EvaluationSplit,
    parts: int,
) -> tuple[GroupResult | LabelledRows, ...]:
    """Read one group of stations and build its rows on a worker.

    Args:
        stations: Station IDs with their category numbers.
        config: How to connect to Cassandra.
        split: The training and test periods.
        parts: Number of training workers.

    Returns:
        The group's result, followed by one part of its training rows per worker.
    """
    station_ids = [station_id for station_id, _ in stations]
    with open_session(config) as session:
        source: HistorySource = CassandraHistoryReader(session, config.concurrency)
        counts = source.hourly_counts(station_ids, split.train_start, split.test_end)
        demand = source.stored_demand(station_ids)
    calendar = HourCalendar(split.train_start, split.test_end)
    pieces, result = process_group(stations, counts, demand, calendar, split, parts)
    return (result, *pieces)
