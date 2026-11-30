"""Composition roots for the collector, the snapshot replay and the consistency benchmark."""

import json
import logging
import os
import signal
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bixi_common.adapters.jsonl_request_log import JsonlRequestLog
from bixi_common.domain.role_settings import RoleSettings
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
from bixi_collector.ports.feed_fetch_error import FeedFetchError
from bixi_collector.ports.feed_fetcher import FeedFetcher
from bixi_collector.ports.snapshot_sink import SnapshotSink
from bixi_collector.replay_settings import ReplaySettings
from bixi_collector.services.backoff import backoff_seconds
from bixi_collector.services.feed_discovery import discover_feeds
from bixi_collector.services.feed_poller import FeedPoller
from bixi_collector.services.snapshot_replay import SnapshotReplay
from bixi_collector.settings import Settings
from bixi_collector.writer_settings import WriterSettings

COLLECTOR_ROLE = "collector"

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


def _collector_role(
    writer: WriterSettings,
    roles: RoleSettings,
    node_id: str,
    active: threading.Event,
    stop: threading.Event,
    write_rate: Callable[[], Mapping[str, str]],
) -> threading.Thread:
    """Start the thread that keeps this node's claim on the collector role.

    It connects to Cassandra, retrying until it can, then announces the node and claims or
    renews the collector lease every interval. Pollers poll only while ``active`` is set.

    Args:
        writer: Cassandra and results settings.
        roles: Announcement interval and lease TTL.
        node_id: ID of this node.
        active: Set while this node holds the collector role.
        stop: Set to end the thread, which then releases the role.
        write_rate: The live writer's latest rate, announced with the role for the Cluster View.

    Returns:
        The started thread.
    """
    from bixi_common.adapters.cassandra_connection import CassandraConnection
    from bixi_common.adapters.cassandra_lease_store import CassandraLeaseStore
    from bixi_common.adapters.cassandra_node_registry import CassandraNodeRegistry
    from bixi_common.adapters.logged_reader import LoggedReader
    from bixi_common.services.role_lease import RoleLease
    from bixi_common.services.role_runner import RoleRunner

    def run() -> None:
        connection = CassandraConnection(writer.cassandra)
        request_log = JsonlRequestLog(writer.results_dir / f"collector-role-{node_id}.jsonl")
        failures = 0
        session = None
        while session is None and not stop.is_set():
            try:
                session = connection.open()
            # Cassandra may still be starting, so the node stays on standby and retries.
            except Exception as error:
                failures += 1
                delay = backoff_seconds(failures, 5, 60)
                logger.warning("Role connection failed (%s), retrying in %ds", error, delay)
                stop.wait(delay)
        if session is not None:
            reader = LoggedReader(session, request_log, concurrency=2)
            lease = RoleLease(
                CassandraLeaseStore(session, reader), COLLECTOR_ROLE, node_id, roles.ttl_seconds
            )
            runner = RoleRunner(
                COLLECTOR_ROLE,
                node_id,
                CassandraNodeRegistry(session, reader),
                roles.interval_seconds,
                roles.ttl_seconds,
                lease=lease,
                capabilities=write_rate,
                active=active,
            )
            runner.start(stop)
            runner.join()
        connection.close()
        request_log.close()

    thread = threading.Thread(target=run, name="collector-role")
    thread.start()
    return thread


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

    roles = RoleSettings.from_env(os.environ)
    files = GzipJsonlSink(settings.output_dir, roles.node_id)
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

    # On a cluster node the collector runs on every node, and only the holder of the
    # collector role polls. Elsewhere it always polls, exactly as before.
    active: threading.Event | None = None
    role_thread: threading.Thread | None = None
    if roles.node_id is not None and writer is not None and summary is not None:
        active = threading.Event()
        role_thread = _collector_role(
            writer, roles, roles.node_id, active, stop, summary.latest_rate
        )
    elif roles.node_id is not None:
        logger.warning("NODE_ID is set without Cassandra, so this collector always polls")
    detector = DataHashChangeDetector()
    history = GzipJsonlHistory(settings.output_dir)
    timing = PollTiming(
        min_poll_seconds=settings.min_poll_seconds,
        backoff_base_seconds=settings.backoff_base_seconds,
        backoff_max_seconds=settings.backoff_max_seconds,
    )
    threads = [
        threading.Thread(
            target=FeedPoller(
                feed, fetcher, sink, detector, timing, stop, history, active, background
            ).run,
            name=feed.name,
        )
        for feed in feeds
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if role_thread is not None:
        role_thread.join()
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
