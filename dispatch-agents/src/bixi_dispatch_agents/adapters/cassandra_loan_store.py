"""Truck loans and zone needs kept in truck_loans and zone_needs."""

from datetime import UTC, datetime, timedelta
from typing import Any

from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_agents.domain.truck_loan import TruckLoan
from bixi_dispatch_agents.domain.zone_need import ZoneNeed

LEVEL = "QUORUM"
# Rows outlive their hour a little, so a reader near the hour's end still sees them.
GRACE_SECONDS = 120


class CassandraLoanStore:
    """Claims loans with a lightweight transaction and writes needs with plain inserts.

    Only a zone's holder writes its need, so needs take no transaction. A loan is conditional
    on the lender's slot being free that hour, so two borrowers can never take one truck.
    Both tables are partitioned by UTC hour, and every row expires shortly after its hour, so
    a read covers one small partition and no tombstones pile up across hours.
    """

    def __init__(self, session: Any, reader: LoggedReader) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each request.
        """
        self._reader = reader
        self._read_loans = session.prepare(
            "SELECT lender, slot, borrower, reason, model, loaned_at FROM truck_loans "
            "WHERE hour = ?"
        )
        self._claim = session.prepare(
            "INSERT INTO truck_loans (hour, lender, slot, borrower, reason, model, loaned_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) IF NOT EXISTS USING TTL ?"
        )
        self._read_needs = session.prepare(
            "SELECT zone, trucks, at_risk, unserved, reported_at FROM zone_needs WHERE hour = ?"
        )
        self._publish = session.prepare(
            "INSERT INTO zone_needs (hour, zone, trucks, at_risk, unserved, reported_at) "
            "VALUES (?, ?, ?, ?, ?, ?) USING TTL ?"
        )

    def loans(self, hour: datetime) -> list[TruckLoan] | None:
        """Read the loans of one hour.

        Args:
            hour: UTC start of the hour.

        Returns:
            The loans, or None if the read failed.
        """
        rows = self._reader.run(self._read_loans, (hour,), "read_loans", LEVEL)
        if rows is None:
            return None
        return [
            TruckLoan(
                hour,
                row.lender,
                row.slot,
                row.borrower,
                row.reason or "",
                row.model or "rules",
                self._utc(row.loaned_at),
            )
            for row in rows
        ]

    def claim(self, loan: TruckLoan) -> bool | None:
        """Make a loan only if that lender's slot is still free this hour.

        Args:
            loan: The loan, which expires shortly after its hour ends.

        Returns:
            Whether this loan was the one applied, or None if the request failed.
        """
        values = (
            loan.hour,
            loan.lender,
            loan.slot,
            loan.borrower,
            loan.reason,
            loan.model,
            loan.loaned_at,
            self._ttl(loan.hour, loan.loaned_at),
        )
        rows = self._reader.run(self._claim, values, "claim_loan", LEVEL)
        if rows is None:
            return None
        return bool(rows and rows[0][0])

    def needs(self, hour: datetime) -> list[ZoneNeed] | None:
        """Read every zone's latest need this hour.

        Args:
            hour: UTC start of the hour.

        Returns:
            The needs, or None if the read failed.
        """
        rows = self._reader.run(self._read_needs, (hour,), "read_needs", LEVEL)
        if rows is None:
            return None
        return [
            ZoneNeed(row.zone, row.trucks, row.at_risk, row.unserved, self._utc(row.reported_at))
            for row in rows
        ]

    def publish(self, hour: datetime, need: ZoneNeed) -> bool:
        """Replace a zone's need for the hour.

        Args:
            hour: UTC start of the hour.
            need: The zone's need.

        Returns:
            Whether it was written.
        """
        values = (
            hour,
            need.zone,
            need.trucks,
            need.at_risk,
            need.unserved,
            need.reported_at,
            self._ttl(hour, need.reported_at),
        )
        return self._reader.run(self._publish, values, "publish_need", LEVEL) is not None

    @staticmethod
    def _ttl(hour: datetime, now: datetime) -> int:
        """Seconds a row of the hour should live from now.

        Args:
            hour: UTC start of the hour.
            now: UTC time of the write.

        Returns:
            Seconds to the hour's end plus a short grace, at least the grace.
        """
        left = (hour + timedelta(hours=1) - now).total_seconds()
        return int(max(0, left)) + GRACE_SECONDS

    @staticmethod
    def _utc(value: datetime | None) -> datetime:
        """Mark a timestamp from the driver as UTC.

        Args:
            value: A naive UTC timestamp, as the driver returns it.

        Returns:
            The same instant with its time zone set, or the epoch if missing.
        """
        if value is None:
            return datetime.fromtimestamp(0, UTC)
        return value if value.tzinfo else value.replace(tzinfo=UTC)
