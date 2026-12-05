"""Runtime settings for scoring dispatch policies on a replayed window."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from bixi_common.domain.cassandra_config import CassandraConfig
from bixi_common.env_values import contact_points, deployment, positive_int

from bixi_dispatch_agents.settings import percent

TRUE_VALUES = ("1", "true", "yes")
# The policies a replay can run without a model, in the order they run.
BASE_POLICIES = (
    "nothing",
    "greedy",
    "bixi-priority",
    "central",
    "agents",
    "agents-loans",
    "agents-holdback",
)
# Run when REPLAY_POLICIES is not set: all but central, agents-loans and agents-holdback.
DEFAULT_POLICIES = tuple(
    name for name in BASE_POLICIES if name not in ("central", "agents-loans", "agents-holdback")
)

MONTREAL = ZoneInfo("America/Montreal")


@dataclass(frozen=True)
class ReplaySettings:
    """Which window to replay, where the stations start, and the trucks every policy gets.

    Attributes:
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding the tables.
        deployment: Where the cluster runs, one device or laptops.
        results_dir: Directory for the report and the request log.
        start_at: UTC start of the replayed window.
        end_at: UTC end of the replayed window.
        state_at: UTC time of the snapshot the stations start from.
        cycle_minutes: Minutes between two planning cycles.
        handling_minutes: Minutes to load and unload a move, on top of driving.
        truck_speed_kmh: Average driving speed.
        truck_capacity: Bikes one truck carries.
        trucks_per_zone: Trucks each zone has.
        risk_threshold: Bikes or docks below which a station is at risk.
        max_move_m: Longest move allowed, in metres.
        calls_per_zone: Contract-net calls a zone may post each cycle.
        moves_per_truck: Moves one truck may chain in a cycle, as for the live agents, 3 by
            default. 1 keeps single trips.
        route_max_minutes: Longest a chained route may take.
        zone_alerts: Whether to add the agents with zone anomalies (known events and demand
            surges) and the model setting how early a zone acts, as the live agents do with
            AGENT_ZONE_ALERTS. It asks the hosted model, so it costs tokens.
        surge_bikes: Bikes a station must be off the forecast over one surge window to count.
        surge_stations: Stations that must be that far off for a demand surge.
        surge_minutes: Minutes over which bikes are compared with the forecast, whatever the
            cycle.
        loan_min_gap: Fewest more stations left short a borrower must have than a lender that
            has some of its own left short, as for the live agents.
        groups: Named groups of days, each over its own local hours, such as mornings and
            fireworks nights, or empty to use days with start_at and end_at.
        read_concurrency: Reads allowed in flight.
        request_timeout_seconds: Client-side timeout for each request.
        plan_review: Whether to add the agents with a model's review of each zone's plan as
            another policy. It asks the hosted model, so it costs tokens.
        trade_advice: Whether to add the agents with a model picking each contract-net
            winner as another policy. It asks the hosted model, so it costs tokens.
        loan_advice: Whether to add the agents with a model choosing which zone lends a truck
            to a zone short of trucks, as agents-ai-loans. It asks the hosted model, so it
            costs tokens. Compare it with agents-loans, where the rules choose, so a gain is not
            only from moving trucks.
        bid_advice: Whether to add the agents with a model setting how much of each spare
            station a zone offers in its bids, and picking each call's winner, as
            agents-ai-bids. It asks the hosted model, so it costs tokens. Compare it with
            agents-ai-trades, where only the winner is the model's, and agents-holdback with
            agents, where a fixed rule holds part of each spare back.
        bid_hold_back_percent: Share of each spare the hold-back rule keeps back.
        live: Whether to add agents-live, the agents with every model role the live nodes run
            by default (plan review, trade picks, zone anomalies, truck loans and bid offers)
            together. It asks the hosted model, so it costs tokens.
        days: Montreal days to replay, each over the same local hours as start_at and
            end_at, or empty for the one window from start_at to end_at.
        allow_average_forecasts: Whether to score a day where some station-hours fall back to
            the weekday-and-hour averages. Off by default, so every day uses the model.
        policies: Policies to run without a model, from BASE_POLICIES, in that order.
        metro_gtfs: GTFS zip of the metro, for the BIXI-style priority baseline, or None to
            run it without its metro part.
    """

    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    deployment: str
    results_dir: Path
    start_at: datetime
    end_at: datetime
    state_at: datetime
    cycle_minutes: int
    handling_minutes: int
    truck_speed_kmh: int
    truck_capacity: int
    trucks_per_zone: int
    risk_threshold: int
    max_move_m: int
    calls_per_zone: int
    read_concurrency: int
    request_timeout_seconds: int
    plan_review: bool = False
    trade_advice: bool = False
    loan_advice: bool = False
    bid_advice: bool = False
    bid_hold_back_percent: int = 50
    live: bool = False
    days: tuple[date, ...] = ()
    metro_gtfs: Path | None = None
    allow_average_forecasts: bool = False
    policies: tuple[str, ...] = DEFAULT_POLICIES
    moves_per_truck: int = 1
    route_max_minutes: int = 60
    zone_alerts: bool = False
    surge_bikes: int = 5
    surge_stations: int = 3
    surge_minutes: int = 10
    loan_min_gap: int = 3
    groups: tuple[tuple[str, tuple[date, ...], time, time], ...] = ()

    def accepts(self, forecast_sources: Mapping[str, int]) -> bool:
        """Whether a day's forecasts are fit to score.

        Args:
            forecast_sources: The day's station-hours by forecast source.

        Returns:
            Whether every station-hour came from the model, or averages are allowed.
        """
        return self.allow_average_forecasts or not forecast_sources.get("average", 0)

    def windows(self) -> list[tuple[str, datetime, datetime]]:
        """The windows to replay, each with its group name and UTC start and end.

        Returns:
            One window per day of each group, over that group's local hours. Without groups,
            one window per day in days over the local hours of start_at to end_at, or the
            single window from start_at to end_at when no days are set, all in group "".
        """
        if self.groups:
            return [
                (
                    name,
                    datetime.combine(day, start, MONTREAL).astimezone(UTC),
                    datetime.combine(day, end, MONTREAL).astimezone(UTC),
                )
                for name, days, start, end in self.groups
                for day in days
            ]
        if not self.days:
            return [("", self.start_at, self.end_at)]
        start = self.start_at.astimezone(MONTREAL).time()
        end = self.end_at.astimezone(MONTREAL).time()
        return [
            (
                "",
                datetime.combine(day, start, MONTREAL).astimezone(UTC),
                datetime.combine(day, end, MONTREAL).astimezone(UTC),
            )
            for day in self.days
        ]

    @property
    def cassandra(self) -> CassandraConfig:
        """The connection settings, as the shared connection takes them."""
        return CassandraConfig(
            contact_points=self.contact_points,
            local_dc=self.local_dc,
            keyspace=self.keyspace,
            request_timeout_seconds=self.request_timeout_seconds,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "ReplaySettings":
        """Build settings from environment variables.

        REPLAY_START, REPLAY_END and REPLAY_STATE_AT are ISO 8601 times, taken as Montreal
        local time when they have no offset. REPLAY_DAYS is an optional comma-separated list
        of dates, each replayed over the local hours of REPLAY_START to REPLAY_END.

        Args:
            env: Environment variables to read from.

        Returns:
            The settings.

        Raises:
            ValueError: If a required value is missing or a value is invalid.
        """
        points = contact_points(env)
        if not points:
            raise ValueError("CASSANDRA_CONTACT_POINTS must be set")
        start_at = _local_time(env, "REPLAY_START")
        end_at = _local_time(env, "REPLAY_END")
        if end_at <= start_at:
            raise ValueError("REPLAY_END must be after REPLAY_START")
        return cls(
            contact_points=points,
            local_dc=env.get("CASSANDRA_LOCAL_DC", "dc1"),
            keyspace=env.get("CASSANDRA_KEYSPACE", "bixi"),
            deployment=deployment(env),
            results_dir=Path(env.get("RESULTS_DIR", "/results/task-5")),
            start_at=start_at,
            end_at=end_at,
            state_at=_local_time(env, "REPLAY_STATE_AT"),
            cycle_minutes=positive_int(env, "REPLAY_CYCLE_MINUTES", 10),
            handling_minutes=positive_int(env, "REPLAY_HANDLING_MINUTES", 10),
            truck_speed_kmh=positive_int(env, "REPLAY_TRUCK_SPEED_KMH", 20),
            truck_capacity=positive_int(env, "AGENT_TRUCK_CAPACITY", 20),
            trucks_per_zone=positive_int(env, "AGENT_TRUCKS_PER_ZONE", 2),
            risk_threshold=positive_int(env, "AGENT_RISK_THRESHOLD", 3),
            max_move_m=positive_int(env, "AGENT_MAX_MOVE_M", 5000),
            calls_per_zone=positive_int(env, "AGENT_CALLS_PER_ZONE", 3),
            read_concurrency=positive_int(env, "AGENT_READ_CONCURRENCY", 32),
            request_timeout_seconds=positive_int(env, "CASSANDRA_REQUEST_TIMEOUT_SECONDS", 5),
            plan_review=env.get("REPLAY_PLAN_REVIEW", "").strip().lower() in TRUE_VALUES,
            trade_advice=env.get("REPLAY_TRADE_ADVICE", "").strip().lower() in TRUE_VALUES,
            loan_advice=env.get("REPLAY_LOAN_ADVICE", "").strip().lower() in TRUE_VALUES,
            bid_advice=env.get("REPLAY_BID_ADVICE", "").strip().lower() in TRUE_VALUES,
            bid_hold_back_percent=percent(env, "AGENT_BID_HOLD_BACK_PERCENT", 50),
            live=env.get("REPLAY_LIVE", "").strip().lower() in TRUE_VALUES,
            days=_days(env),
            metro_gtfs=Path(env["REPLAY_METRO_GTFS"]) if env.get("REPLAY_METRO_GTFS") else None,
            allow_average_forecasts=env.get("REPLAY_ALLOW_AVERAGE_FORECASTS", "").strip().lower()
            in TRUE_VALUES,
            policies=_policies(env),
            moves_per_truck=positive_int(env, "AGENT_MOVES_PER_TRUCK", 3),
            route_max_minutes=positive_int(env, "AGENT_ROUTE_MAX_MINUTES", 60),
            zone_alerts=env.get("REPLAY_ZONE_ALERTS", "").strip().lower() in TRUE_VALUES,
            surge_bikes=positive_int(env, "AGENT_SURGE_BIKES", 5),
            surge_stations=positive_int(env, "AGENT_SURGE_STATIONS", 3),
            surge_minutes=positive_int(env, "AGENT_SURGE_MINUTES", 10),
            loan_min_gap=positive_int(env, "AGENT_LOAN_MIN_GAP", 3),
            groups=_groups(env),
        )


def _local_time(env: Mapping[str, str], name: str) -> datetime:
    """Read a required time, as Montreal local time when it has no offset.

    Args:
        env: Environment variables to read from.
        name: Name of the variable.

    Returns:
        The time in UTC.

    Raises:
        ValueError: If the variable is missing or not an ISO 8601 time.
    """
    raw = env.get(name)
    if not raw:
        raise ValueError(f"{name} must be set")
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        value = value.replace(tzinfo=MONTREAL)
    return value.astimezone(UTC)


def _groups(env: Mapping[str, str]) -> tuple[tuple[str, tuple[date, ...], time, time], ...]:
    """Read the optional named groups of windows.

    REPLAY_WINDOWS lists groups separated by ";", each as name@HH:MM-HH:MM@day,day, such as
    "nights@19:00-23:59@2026-07-02,2026-07-09". A group's hours are Montreal local time
    within one day.

    Args:
        env: Environment variables to read from.

    Returns:
        Each group's name, days in order, and local start and end, or empty when not set.

    Raises:
        ValueError: If a group is malformed, ends before it starts, or repeats a name.
    """
    groups = []
    for part in env.get("REPLAY_WINDOWS", "").split(";"):
        if not part.strip():
            continue
        try:
            name, hours, days = (piece.strip() for piece in part.split("@"))
            start, end = (time.fromisoformat(h.strip()) for h in hours.split("-"))
        except ValueError as error:
            raise ValueError(
                f"REPLAY_WINDOWS group {part!r} is not name@HH:MM-HH:MM@days"
            ) from error
        if end <= start:
            raise ValueError(f"REPLAY_WINDOWS group {name} must end after it starts")
        listed = tuple(
            sorted({date.fromisoformat(d.strip()) for d in days.split(",") if d.strip()})
        )
        if not name or not listed:
            raise ValueError(f"REPLAY_WINDOWS group {part!r} needs a name and days")
        groups.append((name, listed, start, end))
    if len({g[0] for g in groups}) != len(groups):
        raise ValueError("REPLAY_WINDOWS repeats a group name")
    return tuple(groups)


def _days(env: Mapping[str, str]) -> tuple[date, ...]:
    """Read the optional days to replay.

    Args:
        env: Environment variables to read from.

    Returns:
        The days in order, without repeats, or empty when REPLAY_DAYS is not set.

    Raises:
        ValueError: If a day is not an ISO 8601 date.
    """
    raw = env.get("REPLAY_DAYS", "")
    days = {date.fromisoformat(part.strip()) for part in raw.split(",") if part.strip()}
    return tuple(sorted(days))


def _policies(env: Mapping[str, str]) -> tuple[str, ...]:
    """Read the optional policies to run without a model.

    Args:
        env: Environment variables to read from.

    Returns:
        The chosen policies in BASE_POLICIES order, or DEFAULT_POLICIES when REPLAY_POLICIES is
        not set.

    Raises:
        ValueError: If a name is not one of BASE_POLICIES.
    """
    raw = env.get("REPLAY_POLICIES", "")
    names = {name.strip() for name in raw.split(",") if name.strip()}
    if not names:
        return DEFAULT_POLICIES
    unknown = sorted(names - set(BASE_POLICIES))
    if unknown:
        raise ValueError(f"REPLAY_POLICIES has unknown policies: {', '.join(unknown)}")
    return tuple(name for name in BASE_POLICIES if name in names)
