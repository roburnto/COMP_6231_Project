"""Contract-net tenders kept in dispatch_tenders."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid
from bixi_dispatch_agents.domain.tender_bucket import bucket_of, recent_buckets

LEVEL = "QUORUM"
# The call is the row with an empty bidder, so it sorts before every bid of its tender.
CALL_ROW = ""


class CassandraTenderStore:
    """Writes calls and bids with plain inserts, and awards with a lightweight transaction.

    Only the posting zone writes its call and only each bidder writes its own bid row, so
    those need no transaction. The award is conditional on the call still being open, so a
    call is awarded once even if two agents briefly hold the posting zone.

    Tenders are partitioned by Montreal day and 10-minute bucket of their posting time, and a
    read covers only the buckets a live tender can be in. Expired calls and bids leave
    tombstones, so one partition per day collected more than Cassandra lets one read scan.
    """

    def __init__(self, session: Any, reader: LoggedReader, ttl_seconds: int = 600) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each request.
            ttl_seconds: Lifetime of calls, bids and awards, which sets the buckets read.
        """
        self._reader = reader
        self._ttl = ttl_seconds
        self._read = session.prepare(
            "SELECT tender_id, bidder, posted_by, kind, station_id, bikes, posted_at, "
            "bid_station_id, bid_bikes, bid_cost, bid_spare_trips, bid_source_bikes, "
            "bid_source_docks, bid_source_net, bid_reason, bid_model, awarded_to, awarded_at, "
            "award_reason, award_model FROM dispatch_tenders WHERE day = ? AND bucket = ?"
        )
        self._post = session.prepare(
            "INSERT INTO dispatch_tenders (day, bucket, tender_id, bidder, posted_by, kind, "
            "station_id, bikes, posted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) USING TTL ?"
        )
        self._bid = session.prepare(
            "INSERT INTO dispatch_tenders (day, bucket, tender_id, bidder, bid_station_id, "
            "bid_bikes, bid_cost, bid_spare_trips, bid_source_bikes, bid_source_docks, "
            "bid_source_net, bid_reason, bid_model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "USING TTL ?"
        )
        self._award = session.prepare(
            "UPDATE dispatch_tenders USING TTL ? SET awarded_to = ?, awarded_at = ?, "
            "award_reason = ?, award_model = ? "
            "WHERE day = ? AND bucket = ? AND tender_id = ? AND bidder = ? "
            "IF posted_by = ? AND awarded_to = null"
        )

    def tenders(self, now: datetime) -> list[Tender] | None:
        """Read every live call, with its bids.

        Args:
            now: The current time, which sets the buckets read.

        Returns:
            The calls, or None if a read failed.
        """
        buckets = recent_buckets(now, self._ttl)
        results = self._reader.run_each(self._read, buckets, "read_tenders", LEVEL)
        if any(rows is None for rows in results):
            return None
        bids: dict[Any, list[TenderBid]] = defaultdict(list)
        calls = []
        for row in (row for rows in results for row in rows):
            if row.bidder != CALL_ROW and row.bid_bikes is not None:
                bids[row.tender_id].append(
                    TenderBid(
                        row.bidder,
                        row.bid_station_id,
                        row.bid_bikes,
                        row.bid_cost or 0.0,
                        row.bid_spare_trips,
                        row.bid_source_bikes,
                        row.bid_source_docks,
                        row.bid_source_net,
                        row.bid_reason,
                        row.bid_model,
                    )
                )
            # An award can outlive its call by up to one TTL, so a row with no poster is skipped.
            elif row.bidder == CALL_ROW and row.posted_by is not None:
                calls.append(row)
        return [
            Tender(
                day=bucket_of(self._utc(row.posted_at))[0],
                tender_id=row.tender_id,
                posted_by=row.posted_by,
                kind=row.kind,
                station_id=row.station_id,
                bikes=row.bikes,
                posted_at=self._utc(row.posted_at),
                awarded_to=row.awarded_to,
                awarded_at=None if row.awarded_at is None else self._utc(row.awarded_at),
                bids=tuple(bids.get(row.tender_id, ())),
                award_reason=row.award_reason,
                award_model=row.award_model,
            )
            for row in calls
        ]

    def post(self, tender: Tender, ttl_seconds: int) -> bool:
        """Post a call.

        Args:
            tender: The call, with no bids and no award.
            ttl_seconds: Time after which the call disappears.

        Returns:
            Whether it was written.
        """
        values = (
            *bucket_of(tender.posted_at),
            tender.tender_id,
            CALL_ROW,
            tender.posted_by,
            tender.kind,
            tender.station_id,
            tender.bikes,
            tender.posted_at,
            ttl_seconds,
        )
        return self._reader.run(self._post, values, "post_tender", LEVEL) is not None

    def bid(self, tender: Tender, bid: TenderBid, ttl_seconds: int) -> bool:
        """Answer a call, overwriting the bidder's earlier bid on it.

        Args:
            tender: The call.
            bid: The bid.
            ttl_seconds: Time after which the bid disappears.

        Returns:
            Whether it was written.
        """
        values = (
            *bucket_of(tender.posted_at),
            tender.tender_id,
            bid.bidder,
            bid.station_id,
            bid.bikes,
            bid.cost,
            bid.spare_trips,
            bid.source_bikes,
            bid.source_docks,
            bid.source_net,
            bid.reason,
            bid.offered_by,
            ttl_seconds,
        )
        return self._reader.run(self._bid, values, "bid_tender", LEVEL) is not None

    def award(
        self,
        tender: Tender,
        bidder: str,
        awarded_at: datetime,
        ttl_seconds: int,
        reason: str | None = None,
        model: str | None = None,
    ) -> bool | None:
        """Award a call to one bidder, only if it is still open.

        Args:
            tender: The call.
            bidder: The winning zone.
            awarded_at: UTC time of the award.
            ttl_seconds: Time after which the award disappears.
            reason: Why the bidder won.
            model: The model that chose the bidder, or "rules" if the rule chose.

        Returns:
            Whether this award was the one applied, or None if the request failed.
        """
        values = (
            ttl_seconds,
            bidder,
            awarded_at,
            reason,
            model,
            *bucket_of(tender.posted_at),
            tender.tender_id,
            CALL_ROW,
            tender.posted_by,
        )
        rows = self._reader.run(self._award, values, "award_tender", LEVEL)
        if rows is None:
            return None
        return bool(rows and rows[0][0])

    @staticmethod
    def _utc(value: datetime) -> datetime:
        """Mark a timestamp from the driver as UTC.

        Args:
            value: A naive UTC timestamp, as the driver returns it.

        Returns:
            The same instant with its time zone set.
        """
        return value if value.tzinfo else value.replace(tzinfo=UTC)
