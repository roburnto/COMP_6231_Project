"""Storage of station status and system alert snapshots in Cassandra."""

from datetime import UTC, datetime, timedelta
from typing import Any

from cassandra.query import UNSET_VALUE

from bixi_collector.adapters.cassandra_write_error import CassandraWriteError
from bixi_collector.domain.cassandra_request import CassandraRequest
from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.domain.station_status_row import StationStatusRow
from bixi_collector.domain.system_alert_row import SystemAlertRow
from bixi_collector.ports.request_runner import RequestRunner
from bixi_collector.services.station_status_rows import station_status_rows
from bixi_collector.services.system_alert_rows import system_alert_rows

STATION_STATUS_FEED = "station_status"
SYSTEM_ALERTS_FEED = "system_alerts"

# A snapshot clears the alerts partition just before writing its own alerts, so the table
# holds exactly the newest snapshot's list and an older replayed snapshot changes nothing.
ALERTS_CLEAR = "DELETE FROM system_alerts USING TIMESTAMP ? WHERE feed = ?"
ALERT_INSERT = (
    "INSERT INTO system_alerts (feed, alert_id, type, station_ids, summary, description,"
    " starts_at, ends_at, last_updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) USING TIMESTAMP ?"
)

# The write time is the fetch time, so replaying an older snapshot never overwrites newer state.
HISTORY_INSERT = (
    "INSERT INTO station_status_history (station_id, day, reported_at, bikes_available,"
    " docks_available, is_installed, is_renting, is_returning)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?) USING TIMESTAMP ?"
)
LATEST_INSERT = (
    "INSERT INTO station_status_latest (station_id, reported_at, last_seen_at,"
    " bikes_available, docks_available, is_installed, is_renting, is_returning)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?) USING TIMESTAMP ?"
)

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def write_timestamp(fetched_at: datetime) -> int:
    """Convert a fetch time into a Cassandra write timestamp.

    Args:
        fetched_at: UTC time the snapshot was fetched.

    Returns:
        Microseconds since the Unix epoch.
    """
    return (fetched_at - _EPOCH) // timedelta(microseconds=1)


def _value(value: Any) -> Any:
    """Bind a missing optional value as unset rather than null.

    Args:
        value: The column value, or None if the feed did not provide it.

    Returns:
        The value, or the driver's unset marker, which writes no cell and so no tombstone.
    """
    return UNSET_VALUE if value is None else value


class CassandraSink:
    """Writes station_status snapshots to the status tables and system_alerts to its table.

    Other feeds are ignored. A station's history row is keyed by its own
    last_reported time, and every write is stamped with the fetch time, so writing the same
    snapshot twice changes nothing.
    """

    def __init__(
        self,
        session: Any,
        runner: RequestRunner,
        consistency: str = "QUORUM",
    ) -> None:
        """Prepare the inserts.

        Args:
            session: An open Cassandra session in the project keyspace.
            runner: Sends the inserts and returns one record per request.
            consistency: Consistency level for every write.
        """
        self._runner = runner
        self._consistency = consistency
        self._history = session.prepare(HISTORY_INSERT)
        self._history.is_idempotent = True
        self._latest = session.prepare(LATEST_INSERT)
        self._latest.is_idempotent = True
        self._alerts_clear = session.prepare(ALERTS_CLEAR)
        self._alerts_clear.is_idempotent = True
        self._alert = session.prepare(ALERT_INSERT)
        self._alert.is_idempotent = True
        # Each station's last history key written, so an unchanged station is not rewritten.
        self._written: dict[str, datetime] = {}

    def write(self, snapshot: Snapshot) -> None:
        """Write one station_status or system_alerts snapshot.

        Args:
            snapshot: The snapshot to store. Other feeds are ignored.

        Raises:
            CassandraWriteError: If any of the snapshot's writes failed.
        """
        if snapshot.feed == SYSTEM_ALERTS_FEED:
            self._write_alerts(snapshot)
            return
        if snapshot.feed != STATION_STATUS_FEED:
            return
        rows = station_status_rows(snapshot)
        timestamp = write_timestamp(snapshot.fetched_at)
        # Implausible report times have no day to file them under, so they only update latest.
        changed = [
            row
            for row in rows
            if row.reported_at is not None and self._written.get(row.station_id) != row.reported_at
        ]
        requests = [self._history_request(row, timestamp) for row in changed]
        requests += [self._latest_request(row, timestamp) for row in rows]
        records = self._runner.run(requests)

        for row, record in zip(changed, records[: len(changed)], strict=True):
            if record.success and row.reported_at is not None:
                self._written[row.station_id] = row.reported_at
        failed = sum(1 for record in records if not record.success)
        if failed:
            raise CassandraWriteError(
                f"{failed} of {len(records)} writes failed for the snapshot fetched at "
                f"{snapshot.fetched_at.isoformat()}"
            )

    def _write_alerts(self, snapshot: Snapshot) -> None:
        """Replace the stored alerts with the snapshot's list.

        Args:
            snapshot: A system_alerts snapshot.

        Raises:
            CassandraWriteError: If any of the snapshot's writes failed.
        """
        timestamp = write_timestamp(snapshot.fetched_at)
        requests = [
            CassandraRequest(
                "clear_system_alerts",
                self._alerts_clear,
                (timestamp - 1, SYSTEM_ALERTS_FEED),
                self._consistency,
            )
        ]
        requests += [self._alert_request(row, timestamp) for row in system_alert_rows(snapshot)]
        records = self._runner.run(requests)
        failed = sum(1 for record in records if not record.success)
        if failed:
            raise CassandraWriteError(
                f"{failed} of {len(records)} alert writes failed for the snapshot fetched at "
                f"{snapshot.fetched_at.isoformat()}"
            )

    def _alert_request(self, row: SystemAlertRow, timestamp: int) -> CassandraRequest:
        """Build the insert for one alert.

        Args:
            row: The alert.
            timestamp: Write timestamp in microseconds.

        Returns:
            The request.
        """
        parameters = (
            SYSTEM_ALERTS_FEED,
            row.alert_id,
            _value(row.type),
            set(row.station_ids),
            _value(row.summary),
            _value(row.description),
            _value(row.starts_at),
            _value(row.ends_at),
            _value(row.last_updated),
            timestamp,
        )
        return CassandraRequest("insert_system_alert", self._alert, parameters, self._consistency)

    def _history_request(self, row: StationStatusRow, timestamp: int) -> CassandraRequest:
        """Build the history insert for one station.

        Args:
            row: The station's state.
            timestamp: Write timestamp in microseconds.

        Returns:
            The request.
        """
        parameters = (
            row.station_id,
            row.day,
            row.reported_at,
            _value(row.bikes_available),
            _value(row.docks_available),
            _value(row.is_installed),
            _value(row.is_renting),
            _value(row.is_returning),
            timestamp,
        )
        return CassandraRequest(
            "insert_status_history", self._history, parameters, self._consistency
        )

    def _latest_request(self, row: StationStatusRow, timestamp: int) -> CassandraRequest:
        """Build the latest-state upsert for one station.

        Args:
            row: The station's state.
            timestamp: Write timestamp in microseconds.

        Returns:
            The request.
        """
        parameters = (
            row.station_id,
            _value(row.reported_at),
            row.last_seen_at,
            _value(row.bikes_available),
            _value(row.docks_available),
            _value(row.is_installed),
            _value(row.is_renting),
            _value(row.is_returning),
            timestamp,
        )
        return CassandraRequest("upsert_status_latest", self._latest, parameters, self._consistency)
