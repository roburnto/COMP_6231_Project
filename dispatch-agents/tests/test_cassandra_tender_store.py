"""Tests for CassandraTenderStore with a stand-in reader."""

import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

from bixi_dispatch_agents.adapters.cassandra_tender_store import CassandraTenderStore
from bixi_dispatch_agents.domain.tender import Tender

DAY = date(2026, 11, 13)
POSTED = datetime(2026, 11, 13, 20, 41)
TENDER_ID = uuid.UUID(int=1)


class FakeSession:
    """Prepares statements as their CQL."""

    def prepare(self, cql: str) -> str:
        """Return the CQL itself.

        Args:
            cql: The statement.

        Returns:
            The same CQL.
        """
        return cql


class ScriptedReader:
    """Answers each request with the next scripted result.

    Attributes:
        results: Results to return, in order.
        calls: Each (CQL, values, operation, consistency) sent.
    """

    def __init__(self, results: list[Any]) -> None:
        """Initialize the reader.

        Args:
            results: Results to return, in order.
        """
        self.results = results
        self.calls: list[tuple[str, Any, str, str]] = []

    def run(self, statement: str, values: Any, operation: str, consistency: str) -> Any:
        """Return the next result.

        Args:
            statement: The CQL.
            values: Bound values.
            operation: Name for the log.
            consistency: The level.

        Returns:
            The next scripted result.
        """
        self.calls.append((statement, values, operation, consistency))
        return self.results.pop(0)

    def run_each(
        self, statement: str, parameters: list[tuple[Any, ...]], operation: str, consistency: str
    ) -> list[Any]:
        """Return the next result for each parameter set.

        Args:
            statement: The CQL.
            parameters: Values of each request.
            operation: Name for the log.
            consistency: The level.

        Returns:
            One scripted result per request.
        """
        return [self.run(statement, values, operation, consistency) for values in parameters]


def row(**values: Any) -> SimpleNamespace:
    """Build a result row with every column, unset ones as None.

    Args:
        **values: Columns to set.

    Returns:
        The row.
    """
    columns = (
        "tender_id bidder posted_by kind station_id bikes posted_at bid_station_id bid_bikes "
        "bid_cost bid_spare_trips bid_source_bikes bid_source_docks bid_source_net bid_reason "
        "bid_model awarded_to "
        "awarded_at award_reason award_model"
    ).split()
    return SimpleNamespace(**({column: None for column in columns} | values))


def test_rows_group_into_calls_with_their_bids() -> None:
    """The empty-bidder row is the call, other rows are bids, and orphans are skipped."""
    rows = [
        row(
            tender_id=TENDER_ID,
            bidder="",
            posted_by="downtown",
            kind="bikes",
            station_id="s1",
            bikes=8,
            posted_at=POSTED,
        ),
        row(
            tender_id=TENDER_ID, bidder="plateau", bid_station_id="s2", bid_bikes=5, bid_cost=420.0
        ),
        row(tender_id=uuid.UUID(int=2), bidder="", awarded_to="west"),
        row(
            tender_id=uuid.UUID(int=3),
            bidder="",
            posted_by="east",
            kind="docks",
            station_id="s3",
            bikes=4,
            posted_at=POSTED,
            awarded_to="west",
            awarded_at=POSTED,
            award_reason="Closest with enough docks.",
            award_model="hosted:openrouter.ai",
        ),
    ]
    reader = ScriptedReader([rows, [], None, []])
    store = CassandraTenderStore(FakeSession(), reader)
    now = datetime(2026, 11, 13, 20, 42, tzinfo=UTC)

    tenders = store.tenders(now)

    assert tenders is not None and len(tenders) == 2
    tender, awarded = tenders
    assert (awarded.award_reason, awarded.award_model) == (
        "Closest with enough docks.",
        "hosted:openrouter.ai",
    )
    assert (tender.award_reason, tender.award_model) == (None, None)
    assert (tender.posted_by, tender.station_id, tender.bikes) == ("downtown", "s1", 8)
    assert tender.posted_at.tzinfo is UTC
    assert [(b.bidder, b.station_id, b.bikes, b.cost) for b in tender.bids] == [
        ("plateau", "s2", 5, 420.0)
    ]
    assert store.tenders(now) is None
    # 15:42 in Montreal is bucket 94, and the 10-minute TTL reaches back into bucket 93.
    assert [call[1] for call in reader.calls[:2]] == [(DAY, 93), (DAY, 94)]


def test_award_is_conditional_on_the_call_being_open() -> None:
    """The award is a lightweight transaction, and its applied column is read."""
    reader = ScriptedReader([[(True,)], [(False, "west")], None])
    store = CassandraTenderStore(FakeSession(), reader)
    tender = Tender(DAY, TENDER_ID, "downtown", "bikes", "s1", 8, POSTED.replace(tzinfo=UTC))
    at = datetime(2026, 11, 13, 20, 42, tzinfo=UTC)

    assert store.award(tender, "plateau", at, 600, "Nearest.", "m") is True
    assert store.award(tender, "plateau", at, 600) is False
    assert store.award(tender, "plateau", at, 600) is None
    assert "IF posted_by = ? AND awarded_to = null" in reader.calls[0][0]
    assert "award_reason = ?, award_model = ?" in reader.calls[0][0]
    assert reader.calls[0][1] == (
        600,
        "plateau",
        at,
        "Nearest.",
        "m",
        DAY,
        94,
        TENDER_ID,
        "",
        "downtown",
    )
    assert {call[3] for call in reader.calls} == {"QUORUM"}
