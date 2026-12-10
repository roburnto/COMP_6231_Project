"""Reading the agents' leases, trades and plans from Cassandra."""

import logging
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_board.domain.agent_snapshot import AgentSnapshot
from bixi_dispatch_board.ports.board_read_error import BoardReadError

logger = logging.getLogger(__name__)

# A suspect claim kept until midnight is longer than any working claim.
WORKING_CLAIM_MAX_SECONDS = 3600
CALL_ROW = ""
TENDERS_SHOWN = 25
MONTREAL = ZoneInfo("America/Montreal")
BUCKET_MINUTES = 10
PLAN_COLUMNS = (
    "SELECT planned_at, from_station_id, to_station_id, bikes, reason, consistency, stale"
)
REVIEW_COLUMNS = (
    ", review_verdict, review_rank, review_reason, review_model, reviewed_at, review_consistency"
)
# Each move's truck and the positions of its pickup and drop in that truck's route.
ROUTE_COLUMNS = ", truck, pickup_stop, drop_stop"
PLAN_FROM = " FROM dispatch_plans WHERE zone = ? AND day = ? LIMIT 40"
# Anomalies about a whole zone, such as an event or a surge, are stored under this prefix.
ZONE_PREFIX = "zone:"
# An agent whose AI metrics are older than this is shown as not reporting, and its per-minute
# figures leave the totals.
AI_FRESH_SECONDS = 60
# Tenders live 10 minutes, so 20 minutes of calls covers every live one and the latest awards.
TENDER_WINDOW_MINUTES = 20


class CassandraAgentSource:
    """Scans agent_leases and recent dispatch_tenders, then reads each held zone's plans."""

    def __init__(self, session: Any, reader: LoggedReader) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each read.
        """
        self._reader = reader
        self._leases = session.prepare("SELECT lease, holder, TTL(holder) AS ttl FROM agent_leases")
        self._tenders = session.prepare(
            "SELECT tender_id, bidder, posted_by, kind, station_id, bikes, posted_at, "
            "bid_station_id, bid_bikes, bid_cost, awarded_to, awarded_at, award_reason, "
            "award_model FROM dispatch_tenders WHERE day = ? AND bucket = ?"
        )
        self._plans, self._has_review, self._has_route = _prepare_plans(session)
        self._anomalies = session.prepare(
            "SELECT detected_at, station_id, kind, reason, llm, model FROM station_anomalies "
            "WHERE day = ? LIMIT 20"
        )
        self._ai = session.prepare(
            "SELECT agent, updated_at, model, consistency, calls, failures, asks, fallbacks, "
            "prompt_tokens, completion_tokens, cost_usd, calls_last_minute, "
            "tokens_last_minute, p50_ms, p95_ms, breaker_open, calls_by_task, fallback_reasons "
            "FROM agent_ai_metrics WHERE day = ?"
        )

    def read(self, consistency: str, day: date, now: datetime) -> AgentSnapshot:
        """Read everything the page shows at one consistency level.

        Args:
            consistency: "QUORUM" or "ONE".
            day: Montreal day of the tenders and plans.
            now: UTC time of the refresh.

        Returns:
            The snapshot.

        Raises:
            BoardReadError: If the lease scan or a plan read failed. A failed tender or anomaly
                read only leaves those out, so the leases still show.
        """
        leases = self._reader.run(self._leases, None, "scan_leases", consistency)
        if leases is None:
            raise BoardReadError("the lease scan failed", requests=1, failed_requests=1)
        results = self._reader.run_each(
            self._tenders, _recent_buckets(now), "read_tenders", consistency
        )
        tenders = None
        if all(rows is not None for rows in results):
            tenders = [row for rows in results for row in rows]
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in leases:
            kind, _, name = row.lease.partition(":")
            groups[kind].append({"name": name, "holder": row.holder, "ttl": row.ttl})
        zones = sorted(groups["zone"], key=lambda z: z["name"])
        plans = self._plans_of([z["name"] for z in zones], day, consistency)
        anomalies = self._reader.run(self._anomalies, (day,), "read_anomalies", consistency)
        ai_rows = self._reader.run(self._ai, (day,), "read_ai_metrics", consistency)
        return AgentSnapshot(
            generated_at=now,
            consistency=consistency,
            stale=consistency != "QUORUM",
            agents=sorted(
                ({"agent": a["name"], "ttl": a["ttl"]} for a in groups["agent"]),
                key=lambda a: a["agent"],
            ),
            zones=[{"zone": z["name"], "holder": z["holder"], "ttl": z["ttl"]} for z in zones],
            roles=sorted(
                (
                    {"role": r["name"], "holder": r["holder"], "ttl": r["ttl"]}
                    for r in groups["role"]
                ),
                key=lambda r: r["role"],
            ),
            suspects=sorted(
                (
                    {
                        "station_id": s["name"].rpartition(":")[2],
                        "holder": s["holder"],
                        "ttl": s["ttl"],
                        "state": "investigating"
                        if (s["ttl"] or 0) <= WORKING_CLAIM_MAX_SECONDS
                        else "done",
                    }
                    for s in groups["suspect"]
                ),
                key=lambda s: (s["state"] != "investigating", s["holder"], s["station_id"]),
            ),
            tenders=[] if tenders is None else self._tenders_of(tenders),
            tenders_error=None if tenders is not None else "the tender read failed",
            plans=plans,
            anomalies=None
            if anomalies is None
            else [
                {
                    "detected_at": _iso(row.detected_at),
                    "station_id": row.station_id,
                    "zone": row.station_id[len(ZONE_PREFIX) :]
                    if row.station_id.startswith(ZONE_PREFIX)
                    else None,
                    "kind": row.kind,
                    "reason": row.reason,
                    "llm": bool(row.llm),
                    "model": row.model,
                }
                for row in anomalies
            ],
            ai=None if ai_rows is None else _ai_of(ai_rows, now),
        )

    def _plans_of(self, zones: list[str], day: date, consistency: str) -> list[dict[str, Any]]:
        """Read the latest plan of each zone.

        Args:
            zones: The held zones.
            day: Montreal day.
            consistency: "QUORUM" or "ONE".

        Returns:
            Per zone, the time, level and moves of its latest plan.

        Raises:
            BoardReadError: If any read failed.
        """
        results = self._reader.run_each(
            self._plans, [(zone, day) for zone in zones], "read_plans", consistency
        )
        failed = sum(1 for rows in results if rows is None)
        if failed:
            raise BoardReadError(
                f"{failed} of {len(results)} plan reads failed",
                requests=len(results),
                failed_requests=failed,
            )
        plans = []
        for zone, rows in zip(zones, results, strict=True):
            if not rows:
                continue
            latest = rows[0].planned_at
            moves = [r for r in rows if r.planned_at == latest]
            reviews = [_review(m) if self._has_review else None for m in moves]
            plans.append(
                {
                    "zone": zone,
                    "planned_at": _iso(latest),
                    "consistency": moves[0].consistency,
                    "stale": bool(moves[0].stale),
                    "reviewed": bool(reviews) and all(r is not None for r in reviews),
                    "moves": [
                        {
                            "from": m.from_station_id,
                            "to": m.to_station_id,
                            "bikes": m.bikes,
                            "reason": m.reason,
                            "review": review,
                            "truck": m.truck if self._has_route else None,
                            "pickup_stop": m.pickup_stop if self._has_route else None,
                            "drop_stop": m.drop_stop if self._has_route else None,
                        }
                        for m, review in zip(moves, reviews, strict=True)
                    ],
                }
            )
        return plans

    @staticmethod
    def _tenders_of(rows: list[Any]) -> list[dict[str, Any]]:
        """Group the tender rows into calls with their bids, newest first.

        Args:
            rows: Call rows and bid rows of one day.

        Returns:
            The newest calls, each with its bids and award.
        """
        bids: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        calls = []
        for row in rows:
            if row.bidder != CALL_ROW and row.bid_bikes is not None:
                bids[row.tender_id].append(
                    {
                        "bidder": row.bidder,
                        "station_id": row.bid_station_id,
                        "bikes": row.bid_bikes,
                        "cost_m": round(row.bid_cost or 0.0),
                    }
                )
            # An award can outlive its call, so a row with no poster is skipped.
            elif row.bidder == CALL_ROW and row.posted_by is not None:
                calls.append(row)
        calls.sort(key=lambda r: r.posted_at, reverse=True)
        return [
            {
                "posted_by": row.posted_by,
                "kind": row.kind,
                "station_id": row.station_id,
                "bikes": row.bikes,
                "posted_at": _iso(row.posted_at),
                "awarded_to": row.awarded_to,
                "award_reason": row.award_reason,
                "award_model": row.award_model,
                "bids": sorted(bids.get(row.tender_id, []), key=lambda b: b["cost_m"]),
            }
            for row in calls[:TENDERS_SHOWN]
        ]


def _prepare_plans(session: Any) -> tuple[Any, bool, bool]:
    """Prepare the plan read, with the review and route columns the table has.

    A keyspace created before plan reviews or truck routes has none of those columns until
    they are added, and the page must keep showing plans meanwhile.

    Args:
        session: An open session.

    Returns:
        The statement, whether it reads the review columns, and whether it reads the route
        columns.
    """
    for review, route in ((True, True), (True, False), (False, True)):
        columns = (REVIEW_COLUMNS if review else "") + (ROUTE_COLUMNS if route else "")
        try:
            statement = session.prepare(PLAN_COLUMNS + columns + PLAN_FROM)
        # The driver raises InvalidRequest for an undefined column.
        except Exception as error:
            logger.info("Plan columns not all present: %s", error)
            continue
        if not (review and route):
            logger.warning("Reading plans with reviews %s and routes %s", review, route)
        return statement, review, route
    logger.warning("Reading plans without reviews or routes")
    return session.prepare(PLAN_COLUMNS + PLAN_FROM), False, False


def _review(row: Any) -> dict[str, Any] | None:
    """Give the model's verdict on one move, if a review has landed.

    Args:
        row: A dispatch_plans row read with the review columns.

    Returns:
        The verdict, order, reason, model ("rules" when no model answered), time and the
        level it was written at, or None if the move is not reviewed.
    """
    if row.review_verdict is None:
        return None
    return {
        "verdict": row.review_verdict,
        "rank": row.review_rank,
        "reason": row.review_reason,
        "model": row.review_model,
        "reviewed_at": _iso(row.reviewed_at),
        "consistency": row.review_consistency,
    }


def _ai_of(rows: list[Any], now: datetime) -> dict[str, Any]:
    """Summarize each agent's model use today, and the cluster's totals.

    Args:
        rows: agent_ai_metrics rows of the day.
        now: UTC time of the refresh.

    Returns:
        "agents", one entry per agent sorted by name, and "totals". Totals add up every
        agent's day, while calls and tokens per minute count only agents reporting in the last
        minute. Percentiles cannot be merged, so the totals give the slowest agent's.
    """
    agents = []
    for row in sorted(rows, key=lambda r: r.agent):
        updated = row.updated_at.replace(tzinfo=UTC)
        age = (now - updated).total_seconds()
        asks = row.asks or 0
        fallbacks = row.fallbacks or 0
        agents.append(
            {
                "agent": row.agent,
                "updated_at": updated.isoformat(),
                "age_s": round(age, 1),
                "reporting": age <= AI_FRESH_SECONDS,
                "model": row.model,
                "consistency": row.consistency,
                "calls": row.calls or 0,
                "failures": row.failures or 0,
                "asks": asks,
                "fallbacks": fallbacks,
                "fallback_rate": round(fallbacks / asks, 3) if asks else None,
                "prompt_tokens": row.prompt_tokens or 0,
                "completion_tokens": row.completion_tokens or 0,
                "cost_usd": round(row.cost_usd or 0.0, 6),
                "calls_last_minute": row.calls_last_minute or 0,
                "tokens_last_minute": row.tokens_last_minute or 0,
                "p50_ms": row.p50_ms,
                "p95_ms": row.p95_ms,
                "breaker_open": bool(row.breaker_open),
                "calls_by_task": dict(row.calls_by_task or {}),
                "fallback_reasons": dict(row.fallback_reasons or {}),
            }
        )
    live = [a for a in agents if a["reporting"]]
    asks = sum(a["asks"] for a in agents)
    fallbacks = sum(a["fallbacks"] for a in agents)
    p50s = [a["p50_ms"] for a in live if a["p50_ms"] is not None]
    p95s = [a["p95_ms"] for a in live if a["p95_ms"] is not None]
    reasons: dict[str, int] = defaultdict(int)
    for a in agents:
        for reason, count in a["fallback_reasons"].items():
            reasons[reason] += count
    return {
        "agents": agents,
        "totals": {
            "agents_reporting": len(live),
            "calls": sum(a["calls"] for a in agents),
            "failures": sum(a["failures"] for a in agents),
            "asks": asks,
            "fallbacks": fallbacks,
            "fallback_rate": round(fallbacks / asks, 3) if asks else None,
            "prompt_tokens": sum(a["prompt_tokens"] for a in agents),
            "completion_tokens": sum(a["completion_tokens"] for a in agents),
            "cost_usd": round(sum(a["cost_usd"] for a in agents), 6),
            "calls_last_minute": sum(a["calls_last_minute"] for a in live),
            "tokens_last_minute": sum(a["tokens_last_minute"] for a in live),
            "p50_ms_worst": max(p50s, default=None),
            "p95_ms_worst": max(p95s, default=None),
            "breakers_open": sum(1 for a in live if a["breaker_open"]),
            "fallback_reasons": dict(reasons),
        },
    }


def _recent_buckets(now: datetime) -> list[tuple[date, int]]:
    """List the tender partitions of the last 20 minutes, as the agents file them.

    Tenders are partitioned by Montreal day and 10-minute bucket of their posting time.

    Args:
        now: The current time.

    Returns:
        The (day, bucket) of each 10-minute slot from 20 minutes ago to now.
    """
    buckets: list[tuple[date, int]] = []
    for minutes_ago in (TENDER_WINDOW_MINUTES, TENDER_WINDOW_MINUTES // 2, 0):
        local = (now - timedelta(minutes=minutes_ago)).astimezone(MONTREAL)
        bucket = (local.date(), (local.hour * 60 + local.minute) // BUCKET_MINUTES)
        if bucket not in buckets:
            buckets.append(bucket)
    return buckets


def _iso(value: datetime | None) -> str | None:
    """Format a driver timestamp, which is naive UTC, in ISO 8601.

    Args:
        value: The timestamp, or None.

    Returns:
        The time with its UTC offset, or None.
    """
    return None if value is None else value.replace(tzinfo=UTC).isoformat()
