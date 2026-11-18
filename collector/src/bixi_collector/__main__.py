"""Composition roots for the collector, the snapshot replay and the consistency benchmark."""

import json
import logging
import os
import signal
import threading
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bixi_common.adapters.jsonl_request_log import JsonlRequestLog
from bixi_common.ports.request_log import RequestLog

from bixi_collector.adapters.background_sink import BackgroundSink
from bixi_collector.adapters.data_hash_change_detector import DataHashChangeDetector
from bixi_collector.adapters.fan_out_sink import FanOutSink
from bixi_collector.adapters.gzip_jsonl_history import GzipJsonlHistory
from bixi_collector.adapters.gzip_jsonl_sink import GzipJsonlSink
from bixi_collector.adapters.http_feed_fetcher import HttpFeedFetcher
from bixi_collector.adapters.summary_request_log import SummaryRequestLog
from bixi_collector.benchmark_settings import BenchmarkSettings
from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.domain.poll_timing import PollTiming
from bixi_collector.domain.replay_report import ReplayReport
from bixi_collector.ports.change_detector import ChangeDetector
from bixi_collector.ports.feed_fetch_error import FeedFetchError
from bixi_collector.ports.feed_fetcher import FeedFetcher
from bixi_collector.ports.snapshot_history import SnapshotHistory
from bixi_collector.ports.snapshot_sink import SnapshotSink
from bixi_collector.replay_settings import ReplaySettings
from bixi_collector.services.backoff import backoff_seconds
from bixi_collector.services.feed_discovery import discover_feeds
from bixi_collector.services.feed_poller import FeedPoller
from bixi_collector.services.snapshot_replay import SnapshotReplay
from bixi_collector.settings import Settings
from bixi_collector.writer_settings import WriterSettings

# The driver is imported only when Cassandra is used, so the plain collector never loads it.
if TYPE_CHECKING:
    from bixi_common.adapters.cassandra_connection import CassandraConnection

logger = logging.getLogger("bixi_collector")

# Snapshots waiting for Cassandra. Older ones are dropped first, since newer ones supersede them.
_LIVE_QUEUE_CAPACITY = 8
_LIVE_CLOSE_SECONDS = 10
# The live writer logs one summary line per window instead of one line per request.
_LIVE_SUMMARY_SECONDS = 60


def _configure_logging(level: str) -> None:
    """Set up log output for any of the commands.

    Args:
        level: Name of the logging level.
    """
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def _require_writer_settings() -> WriterSettings:
    """Load the Cassandra settings that replay and benchmark need.

    Returns:
        The settings.

    Raises:
        SystemExit: If CASSANDRA_CONTACT_POINTS is not set.
    """
    writer = WriterSettings.from_env(os.environ)
    if writer is None:
        raise SystemExit("CASSANDRA_CONTACT_POINTS must be set")
    return writer


def _live_writer_settings(env: Mapping[str, str]) -> WriterSettings | None:
    """Load the collector's optional Cassandra settings without ever stopping recording.

    Args:
        env: Environment variables to read from.

    Returns:
        The settings, or None if Cassandra is not configured or a setting is invalid.
    """
    try:
        return WriterSettings.from_env(env)
    # A bad Cassandra setting must not stop the raw recording, so it only disables the writer.
    except ValueError as error:
        logger.error("Cassandra writer disabled, invalid setting: %s", error)
        return None


def _write_report(results_dir: Path, experiment: str, started_at: datetime, report: Any) -> Path:
    """Write a run report as one JSON file named after its start time.

    Args:
        results_dir: Directory for the report.
        experiment: Name of the experiment.
        started_at: UTC start time of the run.
        report: JSON-compatible report.

    Returns:
        The path written.
    """
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"{experiment}-{started_at.strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return path


def _discover_until_available(
    fetcher: FeedFetcher,
    settings: Settings,
    stop: threading.Event,
) -> list[FeedDescriptor]:
    """Retry feed discovery until it succeeds or the collector stops.

    Args:
        fetcher: Fetcher used to retrieve the manifest.
        settings: Manifest location and retry delays.
        stop: Event that ends the retries when set.

    Returns:
        The discovered feeds, or an empty list if stopped first.
    """
    failures = 0
    while not stop.is_set():
        try:
            return discover_feeds(fetcher, settings.manifest_url, settings.language)
        except FeedFetchError as error:
            failures += 1
            delay = backoff_seconds(
                failures,
                settings.backoff_base_seconds,
                settings.backoff_max_seconds,
            )
            logger.warning("Manifest unavailable (%s), retrying in %ds", error, delay)
            stop.wait(delay)
    return []


def _resume_from_history(
    feeds: list[FeedDescriptor],
    history: SnapshotHistory,
    detector: ChangeDetector,
) -> None:
    """Load the last stored snapshot of each feed into the change detector.

    Args:
        feeds: The feeds being collected.
        history: Source of previously stored snapshots.
        detector: Change detector to prepare.
    """
    # An unchanged feed must not be stored again just because the collector restarted.
    for feed in feeds:
        snapshot = history.latest(feed.name)
        if snapshot is not None:
            detector.mark_stored(snapshot)
            logger.info("%s: resuming after %s", feed.name, snapshot.fetched_at.isoformat())


def _live_cassandra_sink(
    writer: WriterSettings, connection: "CassandraConnection", request_log: RequestLog
) -> SnapshotSink:
    """Connect to Cassandra and build the sink the collector writes to.

    Args:
        writer: Cassandra and results settings.
        connection: The connection to open, closed again if the sink cannot be built.
        request_log: Receives every request, shared by all connection attempts.

    Returns:
        A sink writing station_status at QUORUM.

    Raises:
        Exception: Any driver error, after the connection has been closed.
    """
    from bixi_collector.adapters.cassandra_request_runner import CassandraRequestRunner
    from bixi_collector.adapters.cassandra_sink import STATION_STATUS_FEED, CassandraSink

    session = connection.open()
    # A failed attempt must not leave driver threads and sockets behind before the next retry.
    try:
        sink = CassandraSink(
            session, CassandraRequestRunner(session, request_log, writer.concurrency)
        )
    except Exception:
        connection.close()
        raise
    logger.info("Connected to Cassandra, writing %s", STATION_STATUS_FEED)
    return sink


def main() -> None:
    """Build the collector from the environment and poll until a stop signal."""
    settings = Settings.from_env(os.environ)
    _configure_logging(settings.log_level)
    writer = _live_writer_settings(os.environ)

    stop = threading.Event()
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stop.set())

    fetcher = HttpFeedFetcher(
        timeout_seconds=settings.http_timeout_seconds,
        user_agent=settings.user_agent,
        max_response_bytes=settings.max_response_bytes,
    )
    feeds = _discover_until_available(fetcher, settings, stop)
    logger.info("Discovered %d feeds: %s", len(feeds), ", ".join(f.name for f in feeds))

    files = GzipJsonlSink(settings.output_dir)
    sink: SnapshotSink = files
    background: BackgroundSink | None = None
    connection: CassandraConnection | None = None
    summary: SummaryRequestLog | None = None
    # Without Cassandra settings the collector writes only the raw files, exactly as before.
    if writer is not None:
        from bixi_common.adapters import cassandra_connection

        live_connection = cassandra_connection.CassandraConnection(writer.cassandra)
        live_summary = SummaryRequestLog(
            writer.results_dir / "live-writer.jsonl", _LIVE_SUMMARY_SECONDS
        )
        connection, summary = live_connection, live_summary
        background = BackgroundSink(
            lambda: _live_cassandra_sink(writer, live_connection, live_summary),
            capacity=_LIVE_QUEUE_CAPACITY,
            name="cassandra-writer",
        )
        sink = FanOutSink(files, [background])
    detector = DataHashChangeDetector()
    _resume_from_history(feeds, GzipJsonlHistory(settings.output_dir), detector)
    timing = PollTiming(
        min_poll_seconds=settings.min_poll_seconds,
        backoff_base_seconds=settings.backoff_base_seconds,
        backoff_max_seconds=settings.backoff_max_seconds,
    )
    threads = [
        threading.Thread(
            target=FeedPoller(feed, fetcher, sink, detector, timing, stop).run,
            name=feed.name,
        )
        for feed in feeds
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if background is not None:
        background.close(_LIVE_CLOSE_SECONDS)
    if connection is not None:
        connection.close()
    if summary is not None:
        summary.close()
    logger.info("Stopped cleanly")


def replay() -> None:
    """Replay recorded station_status snapshots into Cassandra and write a report."""
    settings = Settings.from_env(os.environ)
    writer = _require_writer_settings()
    replay_settings = ReplaySettings.from_env(os.environ)
    _configure_logging(settings.log_level)
    from bixi_common.adapters.cassandra_connection import CassandraConnection

    from bixi_collector.adapters.cassandra_request_runner import CassandraRequestRunner
    from bixi_collector.adapters.cassandra_sink import STATION_STATUS_FEED, CassandraSink

    started_at = datetime.now(UTC)
    request_log = JsonlRequestLog(writer.results_dir / "replay.jsonl")
    connection = CassandraConnection(writer.cassandra)
    try:
        session = connection.open()
        runner = CassandraRequestRunner(session, request_log, writer.concurrency)
        replayer = SnapshotReplay(
            GzipJsonlHistory(settings.output_dir),
            CassandraSink(session, runner),
            replay_settings.speed,
        )
        started = time.monotonic()
        replayer.run(STATION_STATUS_FEED, replay_settings.start, replay_settings.end)
        report = ReplayReport(
            started_at=started_at,
            deployment=writer.deployment,
            speed=replay_settings.speed,
            first_fetched_at=replayer.first_fetched_at,
            last_fetched_at=replayer.last_fetched_at,
            snapshots=replayer.snapshots,
            failed_snapshots=replayer.failed_snapshots,
            requests=runner.requests,
            failed_requests=runner.failures,
            elapsed_seconds=time.monotonic() - started,
        ).to_dict()
    finally:
        request_log.close()
        connection.close()
    path = _write_report(writer.results_dir, "replay", started_at, report)
    logger.info("Report written to %s", path)
    print(json.dumps(report, indent=2))


def benchmark() -> None:
    """Measure write and read latency at ONE, QUORUM and ALL and write a report."""
    writer = _require_writer_settings()
    benchmark_settings = BenchmarkSettings.from_env(os.environ)
    _configure_logging(os.environ.get("LOG_LEVEL", "INFO").upper())
    from bixi_common.adapters.cassandra_connection import CassandraConnection

    from bixi_collector.adapters.cassandra_consistency_benchmark import (
        CassandraConsistencyBenchmark,
    )
    from bixi_collector.adapters.cassandra_request_runner import CassandraRequestRunner

    started_at = datetime.now(UTC)
    request_log = JsonlRequestLog(writer.results_dir / "consistency-benchmark.jsonl")
    connection = CassandraConnection(writer.cassandra)
    try:
        session = connection.open()
        runner = CassandraRequestRunner(session, request_log, writer.concurrency)
        report = (
            CassandraConsistencyBenchmark(session, runner, writer.deployment, writer.concurrency)
            .run(started_at, benchmark_settings.requests, benchmark_settings.warmup)
            .to_dict()
        )
    finally:
        request_log.close()
        connection.close()
    path = _write_report(writer.results_dir, "consistency-benchmark", started_at, report)
    logger.info("Report written to %s", path)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
