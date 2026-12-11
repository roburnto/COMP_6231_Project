"""Tests for CassandraAgentSource and AgentRefresher, with a fake reader."""

import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from bixi_dispatch_board.adapters.cassandra_agent_source import CassandraAgentSource
from bixi_dispatch_board.domain.agent_snapshot import AgentSnapshot
from bixi_dispatch_board.ports.board_read_error import BoardReadError
from bixi_dispatch_board.services.agent_refresher import AgentRefresher

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
DAY = date(2026, 12, 1)
CALL = uuid.uuid4()


class FakeSession:
    """Prepares a statement as its CQL text."""

    def prepare(self, cql: str) -> str:
        """Return the CQL itself.

        Args:
            cql: The statement.

        Returns:
            The statement.
        """
        return cql


def lease(name: str, holder: str, ttl: int) -> SimpleNamespace:
    """Build an agent_leases row.

    Args:
        name: The lease.
        holder: Its holder.
        ttl: Seconds left.

    Returns:
        The row.
    """
    return SimpleNamespace(lease=name, holder=holder, ttl=ttl)


def tender(bidder: str, **values: Any) -> SimpleNamespace:
    """Build a dispatch_tenders row of the one call.

    Args:
        bidder: "" for the call row, or the bidding zone.
        **values: Columns to set.

    Returns:
        The row.
    """
    columns = [
        "posted_by", "kind", "station_id", "bikes", "posted_at", "bid_station_id",
        "bid_bikes", "bid_cost", "awarded_to", "awarded_at", "award_reason", "award_model",
    ]  # fmt: skip
    return SimpleNamespace(tender_id=CALL, bidder=bidder, **({c: None for c in columns} | values))


def ai_row(agent: str, calls: int, p50: float, p95: float, age_s: int) -> SimpleNamespace:
    """Build an agent_ai_metrics row.

    Args:
        agent: The agent.
        calls: Its calls today, and half that many asks with one fallback.
        p50: Median latency.
        p95: 95th percentile latency.
        age_s: Seconds since it was written.

    Returns:
        The row.
    """
    updated = NOW.replace(tzinfo=None) - timedelta(seconds=age_s)
    return SimpleNamespace(
        agent=agent, updated_at=updated, model="gemini via openrouter.ai", consistency="QUORUM",
        calls=calls, failures=1, asks=calls // 2, fallbacks=1, prompt_tokens=1000 * calls,
        completion_tokens=100 * calls, cost_usd=0.01 * calls, calls_last_minute=calls // 10,
        tokens_last_minute=500, p50_ms=p50, p95_ms=p95, breaker_open=False,
        calls_by_task={"anomaly": calls}, fallback_reasons={"timeout": 1},
    )  # fmt: skip


class FakeReader:
    """Answers scans and per-zone plan reads, failing at chosen levels.

    Attributes:
        failing: Consistency levels whose reads fail.
        tenders_broken: Whether the tender read fails at every level, as with tombstones.
        buckets: The (day, bucket) of each tender read.
    """

    def __init__(self) -> None:
        """Start with every level working and the tenders readable."""
        self.failing: set[str] = set()
        self.tenders_broken = False
        self.buckets: list[tuple[Any, ...]] = []

    def run(self, statement: str, values: Any, operation: str, consistency: str) -> Any:
        """Answer a scan.

        Args:
            statement: The CQL.
            values: Bound values.
            operation: Ignored.
            consistency: The level.

        Returns:
            The rows, or None at a failing level.
        """
        if consistency in self.failing or ("dispatch_tenders" in statement and self.tenders_broken):
            return None
        if "agent_leases" in statement:
            return [
                lease("agent:node-1", "node-1", 25),
                lease("agent:node-2", "node-2", 28),
                lease("zone:downtown", "node-1", 22),
                lease("zone:plateau", "node-2", 29),
                lease("role:collector", "node-2", 21),
                lease("suspect:2026-12-01:660", "node-1", 41),
                lease("suspect:2026-12-01:166", "node-2", 30000),
            ]
        if "agent_ai_metrics" in statement:
            return [ai_row("node-2", 20, 30.0, 900.0, 0), ai_row("node-1", 10, 50.0, 400.0, 600)]
        if "station_anomalies" in statement:
            return [
                SimpleNamespace(
                    detected_at=NOW, station_id="660", kind="stuck", reason="No change for 3 h",
                    llm=True, model="hosted:gemini",
                ),
                SimpleNamespace(
                    detected_at=NOW, station_id="zone:plateau", kind="surge",
                    reason="Six stations emptying far faster than forecast", llm=False, model=None,
                ),
            ]  # fmt: skip
        return [
            tender("", posted_by="downtown", kind="bikes", station_id="s1", bikes=10,
                   posted_at=datetime(2026, 12, 1, 14, 59), awarded_to="plateau",
                   award_reason="Nearest full load.", award_model="rules"),
            tender("plateau", bid_station_id="s9", bid_bikes=8, bid_cost=812.4),
        ]  # fmt: skip

    def run_each(
        self,
        statement: str,
        parameters: Sequence[tuple[Any, ...]],
        operation: str,
        consistency: str,
    ) -> list[Any]:
        """Answer tender reads per bucket, and plan reads per zone: two moves for downtown.

        Args:
            statement: The CQL.
            parameters: (zone, day) per read.
            operation: Ignored.
            consistency: The level.

        Returns:
            Rows per read.
        """
        if "dispatch_tenders" in statement:
            # The call and its bid sit in the newest bucket, and the older ones are empty.
            if consistency in self.failing or self.tenders_broken:
                return [None for _ in parameters]
            self.buckets = list(parameters)
            return [[] for _ in parameters[1:]] + [
                self.run(statement, None, operation, consistency)
            ]
        latest, older = datetime(2026, 12, 1, 14, 59, 50), datetime(2026, 12, 1, 14, 59, 40)

        def move(at: datetime, bikes: int, verdict: str | None = None) -> SimpleNamespace:
            return SimpleNamespace(
                planned_at=at, from_station_id="a", to_station_id="b", bikes=bikes,
                reason="b runs out", consistency="QUORUM", stale=False,
                review_verdict=verdict, review_rank=1 if verdict == "keep" else None,
                review_reason="b empties first" if verdict else None,
                review_model="gemini via openrouter.ai" if verdict else None,
                reviewed_at=NOW.replace(tzinfo=None) if verdict else None,
                review_consistency="QUORUM" if verdict else None,
                truck=1 if verdict else None, pickup_stop=0 if verdict else None,
                drop_stop=2 if verdict else None,
            )  # fmt: skip

        return [
            [move(latest, 5, "keep"), move(latest, 3), move(older, 9)] if zone == "downtown" else []
            for zone, _ in parameters
        ]


def test_groups_leases_trades_and_latest_plans() -> None:
    """Leases split into agents, zones, roles and suspects, and each zone shows its newest plan."""
    source_reader = FakeReader()
    view = CassandraAgentSource(FakeSession(), source_reader).read("QUORUM", DAY, NOW).to_dict()

    assert [a["agent"] for a in view["agents"]] == ["node-1", "node-2"]
    assert [(z["zone"], z["holder"]) for z in view["zones"]] == [
        ("downtown", "node-1"),
        ("plateau", "node-2"),
    ]
    assert view["roles"] == [{"role": "collector", "holder": "node-2", "ttl": 21}]
    assert [(s["station_id"], s["state"]) for s in view["suspects"]] == [
        ("660", "investigating"),
        ("166", "done"),
    ]
    [call] = view["tenders"]
    # 15:00 UTC is 10:00 in Montreal, bucket 60, and 20 minutes back reaches bucket 58.
    assert source_reader.buckets == [(DAY, 58), (DAY, 59), (DAY, 60)]
    assert call["awarded_to"] == "plateau" and call["bids"][0]["cost_m"] == 812
    assert (call["award_reason"], call["award_model"]) == ("Nearest full load.", "rules")
    [plan] = view["plans"]
    assert plan["zone"] == "downtown" and [m["bikes"] for m in plan["moves"]] == [5, 3]
    assert plan["moves"][0]["reason"] == "b runs out"
    assert plan["moves"][0]["review"] == {
        "verdict": "keep",
        "rank": 1,
        "reason": "b empties first",
        "model": "gemini via openrouter.ai",
        "reviewed_at": NOW.isoformat(),
        "consistency": "QUORUM",
    }
    # The second move has no review yet, so the plan is not marked reviewed.
    assert plan["moves"][1]["review"] is None and not plan["reviewed"]
    # The first move is routed: truck index 1 picks up at its first stop and drops at its third.
    assert [(m["truck"], m["pickup_stop"], m["drop_stop"]) for m in plan["moves"]] == [
        (1, 0, 2),
        (None, None, None),
    ]
    anomaly, zone_anomaly = view["anomalies"]
    assert anomaly["station_id"] == "660" and anomaly["llm"] and anomaly["model"] == "hosted:gemini"
    assert anomaly["zone"] is None
    # A zone's anomaly names the zone, not a station.
    assert (zone_anomaly["zone"], zone_anomaly["kind"]) == ("plateau", "surge")
    assert view["consistency"] == "QUORUM" and not view["stale"]


class OldSchemaSession:
    """Refuses the review and route columns, as a keyspace made before them does."""

    def prepare(self, cql: str) -> str:
        """Return the CQL, or fail on a review or route column.

        Args:
            cql: The statement.

        Returns:
            The statement.

        Raises:
            ValueError: If the statement reads a review or route column.
        """
        if "review_verdict" in cql or "pickup_stop" in cql:
            raise ValueError("Undefined column name")
        return cql


class NoRouteSession:
    """Refuses statements that name the route columns, as a keyspace made before routes does."""

    def prepare(self, cql: str) -> str:
        """Return the CQL, or fail on a route column.

        Args:
            cql: The statement.

        Returns:
            The statement.

        Raises:
            ValueError: If the statement reads a route column.
        """
        if "pickup_stop" in cql:
            raise ValueError("Undefined column name pickup_stop")
        return cql


class NoReviewSession:
    """Refuses statements that name the review columns, on a keyspace with routes but no reviews."""

    def prepare(self, cql: str) -> str:
        """Return the CQL, or fail on a review column.

        Args:
            cql: The statement.

        Returns:
            The statement.

        Raises:
            ValueError: If the statement reads a review column.
        """
        if "review_verdict" in cql:
            raise ValueError("Undefined column name review_verdict")
        return cql


def test_plans_keep_their_routes_on_a_table_without_review_columns() -> None:
    """With route columns but no review columns, plans show their trucks and no reviews."""
    view = CassandraAgentSource(NoReviewSession(), FakeReader()).read("QUORUM", DAY, NOW).to_dict()

    [plan] = view["plans"]
    assert [m["review"] for m in plan["moves"]] == [None, None]
    assert plan["moves"][0]["truck"] == 1


def test_plans_still_show_on_a_table_without_review_columns() -> None:
    """Before the review and route columns are added, plans show with neither."""
    view = CassandraAgentSource(OldSchemaSession(), FakeReader()).read("QUORUM", DAY, NOW).to_dict()

    [plan] = view["plans"]
    assert [m["review"] for m in plan["moves"]] == [None, None] and not plan["reviewed"]
    assert [m["truck"] for m in plan["moves"]] == [None, None]


def test_plans_keep_their_reviews_on_a_table_without_route_columns() -> None:
    """Before the route columns are added, plans show their reviews and no trucks."""
    view = CassandraAgentSource(NoRouteSession(), FakeReader()).read("QUORUM", DAY, NOW).to_dict()

    [plan] = view["plans"]
    assert plan["moves"][0]["review"]["verdict"] == "keep"
    assert [m["truck"] for m in plan["moves"]] == [None, None]


def test_falls_back_to_one_with_a_stale_marker_and_recovers() -> None:
    """A failed QUORUM scan gives a stale ONE view, and the next refresh tries QUORUM again."""
    reader = FakeReader()
    refresher = AgentRefresher(CassandraAgentSource(FakeSession(), reader), clock=lambda: NOW)

    reader.failing = {"QUORUM"}
    stale = refresher.refresh()
    reader.failing = set()
    fresh = refresher.refresh()

    assert stale is not None and (stale.consistency, stale.stale) == ("ONE", True)
    assert "QUORUM" in (stale.error or "")
    assert fresh is not None and (fresh.consistency, fresh.stale) == ("QUORUM", False)


def test_keeps_the_last_view_marked_stale_when_every_level_fails() -> None:
    """With no replica reachable, the page keeps its last rows rather than going blank."""
    reader = FakeReader()
    refresher = AgentRefresher(CassandraAgentSource(FakeSession(), reader), clock=lambda: NOW)
    assert AgentRefresher(CassandraAgentSource(FakeSession(), reader)).snapshot() is None
    refresher.refresh()

    reader.failing = {"QUORUM", "ONE"}
    kept = refresher.refresh()

    assert isinstance(kept, AgentSnapshot) and kept.stale and kept.consistency == "QUORUM"
    assert len(kept.zones) == 2


def test_a_failed_scan_is_a_read_error() -> None:
    """The source reports failed scans so the refresher can fall back."""
    reader = FakeReader()
    reader.failing = {"ONE"}
    try:
        CassandraAgentSource(FakeSession(), reader).read("ONE", DAY, NOW)
    except BoardReadError as error:
        assert error.failed_requests == 1
    else:
        raise AssertionError("expected a read error")


def test_a_failed_tender_read_leaves_out_only_the_trades() -> None:
    """Too many tombstones in the tenders partition must not blank the leases and plans."""
    reader = FakeReader()
    reader.tenders_broken = True

    view = CassandraAgentSource(FakeSession(), reader).read("QUORUM", DAY, NOW).to_dict()

    assert view["tenders"] == [] and view["tenders_error"] == "the tender read failed"
    assert len(view["zones"]) == 2 and view["consistency"] == "QUORUM" and not view["stale"]


def test_ai_metrics_per_agent_and_totals() -> None:
    """Each agent's AI row shows, and the totals add the day but count only live agents' minute."""
    view = CassandraAgentSource(FakeSession(), FakeReader()).read("QUORUM", DAY, NOW).to_dict()

    ai = view["ai"]
    assert [(a["agent"], a["reporting"]) for a in ai["agents"]] == [
        ("node-1", False),
        ("node-2", True),
    ]
    assert ai["agents"][1]["fallback_rate"] == 0.1
    totals = ai["totals"]
    assert (totals["calls"], totals["asks"], totals["fallbacks"]) == (30, 15, 2)
    assert totals["cost_usd"] == 0.3 and totals["calls_last_minute"] == 2
    assert totals["p95_ms_worst"] == 900.0 and totals["agents_reporting"] == 1
    assert totals["fallback_reasons"] == {"timeout": 2}


def test_ai_endpoint_gives_only_the_metrics_with_the_read_level() -> None:
    """/api/ai's body is the metrics beside the snapshot's time, level and stale marker."""
    snapshot = CassandraAgentSource(FakeSession(), FakeReader()).read("ONE", DAY, NOW)

    body = snapshot.ai_dict()

    assert set(body) == {"generated_at", "consistency", "stale", "error", "ai"}
    assert body["consistency"] == "ONE" and body["stale"]


def test_a_zone_that_loses_its_holder_stays_listed_as_unclaimed() -> None:
    """An expired lease has no row, but a zone seen before is still listed, with no holder."""
    reader = FakeReader()
    refresher = AgentRefresher(CassandraAgentSource(FakeSession(), reader), clock=lambda: NOW)
    first = refresher.refresh()
    assert first is not None and first.zones
    held = {z["zone"] for z in first.zones}
    gone = sorted(held)[0]
    original = reader.run

    def without(statement: str, values: Any, operation: str, consistency: str) -> Any:
        """Answer as before, minus the lease of one zone.

        Args:
            statement: The CQL.
            values: Bound values.
            operation: The operation name.
            consistency: The level.

        Returns:
            The rows.
        """
        rows = original(statement, values, operation, consistency)
        if operation == "scan_leases":
            return [r for r in rows if r.lease != f"zone:{gone}"]
        return rows

    reader.run = without  # type: ignore[method-assign]
    second = refresher.refresh()

    assert second is not None
    by_zone = {z["zone"]: z for z in second.zones}
    assert set(by_zone) == held
    assert by_zone[gone]["holder"] is None and by_zone[gone]["ttl"] is None
