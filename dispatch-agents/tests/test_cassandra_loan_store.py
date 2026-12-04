"""Tests for CassandraLoanStore with a stand-in reader."""

from datetime import UTC, datetime
from types import SimpleNamespace

from bixi_dispatch_agents.adapters.cassandra_loan_store import CassandraLoanStore
from bixi_dispatch_agents.domain.truck_loan import TruckLoan
from bixi_dispatch_agents.domain.zone_need import ZoneNeed
from test_cassandra_tender_store import FakeSession, ScriptedReader

HOUR = datetime(2026, 7, 2, 23, tzinfo=UTC)
NOW = datetime(2026, 7, 2, 23, 40, tzinfo=UTC)


def test_a_loan_is_a_conditional_insert_that_expires_after_its_hour() -> None:
    """The claim is IF NOT EXISTS at QUORUM, applied or not, and lives to the hour's end."""
    reader = ScriptedReader([[(True,)], [(False,)], None])
    store = CassandraLoanStore(FakeSession(), reader)
    loan = TruckLoan(HOUR, "west", 0, "downtown", "Quiet", "rules", NOW)

    assert store.claim(loan) is True
    assert store.claim(loan) is False
    assert store.claim(loan) is None
    cql, values, operation, level = reader.calls[0]
    assert "IF NOT EXISTS USING TTL" in cql
    assert (operation, level) == ("claim_loan", "QUORUM")
    assert values[-1] == 20 * 60 + 120


def test_loans_and_needs_read_back_as_utc() -> None:
    """Rows of the hour become loans and needs, with naive driver times marked UTC."""
    naive = NOW.replace(tzinfo=None)
    reader = ScriptedReader(
        [
            [SimpleNamespace(lender="west", slot=0, borrower="downtown", reason=None,
                             model=None, loaned_at=naive)],
            [SimpleNamespace(zone="west", trucks=2, at_risk=1, unserved=0, reported_at=naive)],
            [],
        ]
    )  # fmt: skip
    store = CassandraLoanStore(FakeSession(), reader)

    assert store.loans(HOUR) == [TruckLoan(HOUR, "west", 0, "downtown", "", "rules", NOW)]
    assert store.needs(HOUR) == [ZoneNeed("west", 2, 1, 0, NOW)]
    assert store.publish(HOUR, ZoneNeed("downtown", 2, 9, 4, NOW)) is True
    assert reader.calls[2][1][:5] == (HOUR, "downtown", 2, 9, 4)
