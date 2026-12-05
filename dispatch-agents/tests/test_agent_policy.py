"""Tests for AgentPolicy on a replay clock."""

from datetime import UTC, datetime, timedelta

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.adapters.memory_tender_store import MemoryTenderStore
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.city_event import CityEvent
from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.replay_clock import ReplayClock
from bixi_dispatch_agents.services.agent_policy import AgentPolicy
from bixi_dispatch_agents.services.asker_bid_advisor import AskerBidAdvisor
from bixi_dispatch_agents.services.bid_limits import BidLimits
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.inline_queue import InlineQueue
from bixi_dispatch_agents.services.plan_reviewer import PlanReviewer
from bixi_dispatch_agents.services.zone_alerts import ZoneAlerts
from scripted_asker import ScriptedAsker

START = datetime(2026, 8, 12, 10, tzinfo=UTC)
CYCLE = timedelta(minutes=10)


def status(bikes: int, docks: int) -> StationStatus:
    """Build an in-service status.

    Args:
        bikes: Bikes available.
        docks: Docks available.

    Returns:
        The status.
    """
    return StationStatus(bikes, docks, True, True, True, None)


def make_policy(
    zones: dict[str, tuple[Station, ...]], forecasts: dict, alerts: ZoneAlerts | None = None
) -> AgentPolicy:
    """Build the policy on a fresh replay clock and tender table.

    Args:
        zones: Stations by zone.
        forecasts: Forecasts by hour.
        alerts: Zone anomalies, or None.

    Returns:
        The policy.
    """
    clock = ReplayClock(START)
    net = ContractNet(
        MemoryTenderStore(clock),
        AgentRunReport("replay", "one-device", START),
        truck_capacity=20,
        max_move_m=5000,
        calls_per_zone=3,
        bid_window_seconds=600,
        tender_ttl_seconds=1800,
    )
    return AgentPolicy(
        zones, forecasts, net, clock, 20, risk_threshold=3, max_move_m=5000, alerts=alerts
    )


def test_a_zone_plans_with_the_forecast_of_the_current_hour() -> None:
    """A station forecast to empty within the hour is filled before it is empty."""
    zones = {
        "z": (
            Station("busy", "Busy", "Ville-Marie", 45.500, -73.57),
            Station("calm", "Calm", "Ville-Marie", 45.502, -73.57),
        )
    }
    forecasts = {START: {"busy": DemandForecast(departures=8.0, arrivals=0.0)}}
    statuses = {"busy": status(6, 4), "calm": status(9, 1)}
    policy = make_policy(zones, forecasts)

    moves = policy.plan(START + timedelta(minutes=20), statuses, {"z": 2})

    assert [(m.from_station_id, m.to_station_id) for m in moves] == [("calm", "busy")]
    assert policy.plan(START + timedelta(hours=1), statuses, {"z": 2}) == []


def test_a_zone_short_of_bikes_is_served_by_another_zone_over_cycles() -> None:
    """Call, bid and award take three cycles of the replay's clock, and the move is kept once."""
    zones = {
        "downtown": (Station("empty", "Empty", "Ville-Marie", 45.500, -73.57),),
        "plateau": (
            Station("rich", "Rich", "Le Plateau-Mont-Royal", 45.505, -73.57),
            Station("half", "Half", "Le Plateau-Mont-Royal", 45.510, -73.57),
        ),
    }
    statuses = {"empty": status(0, 20), "rich": status(15, 5), "half": status(10, 10)}
    policy = make_policy(zones, {})
    free = {"downtown": 2, "plateau": 2}

    plans = [policy.plan(START + cycle * CYCLE, statuses, free) for cycle in range(3)]

    # Posted at the first cycle, bid on at the second, awarded at the third.
    assert plans[:2] == [[], []]
    assert [(m.from_station_id, m.to_station_id, m.bikes) for m in plans[2]] == [
        ("rich", "empty", 5)
    ]


def test_the_reviewed_policy_runs_only_the_moves_the_model_keeps() -> None:
    """With a reviewer, a dropped move is not run, and the policy is named for the report."""
    zones = {
        "z": (
            Station("busy", "Busy", "Ville-Marie", 45.500, -73.57),
            Station("calm", "Calm", "Ville-Marie", 45.502, -73.57),
        )
    }
    forecasts = {START: {"busy": DemandForecast(departures=8.0, arrivals=0.0)}}
    statuses = {"busy": status(6, 4), "calm": status(9, 1)}
    clock = ReplayClock(START)
    net = ContractNet(
        MemoryTenderStore(clock),
        AgentRunReport("replay", "one-device", START),
        truck_capacity=20,
        max_move_m=5000,
        calls_per_zone=3,
        bid_window_seconds=600,
        tender_ttl_seconds=1800,
    )
    asker = ScriptedAsker({"moves": [{"move": 1, "keep": False, "reason": "Busy is fine."}]})
    policy = AgentPolicy(zones, forecasts, net, clock, 20, 3, 5000, reviewer=PlanReviewer(asker))

    assert policy.name == "agents-reviewed"
    assert policy.plan(START + timedelta(minutes=20), statuses, {"z": 2}) == []
    assert len(asker.asked) == 1
    assert asker.asked[0][1]["truck_trips_this_cycle"] == 2
    decision = policy.decisions()["review"][0]
    assert (decision["verdict"], decision["reason"]) == ("drop", "Busy is fine.")
    assert decision["model"] == "gemini via openrouter.ai"


def test_awarded_moves_come_before_the_zones_own_moves() -> None:
    """An award is listed first, so it gets a truck before the winner's own moves."""
    zones = {
        "downtown": (Station("empty", "Empty", "Ville-Marie", 45.500, -73.57),),
        "plateau": (
            Station("rich", "Rich", "Le Plateau-Mont-Royal", 45.505, -73.57),
            Station("half", "Half", "Le Plateau-Mont-Royal", 45.510, -73.57),
            Station("full", "Full", "Le Plateau-Mont-Royal", 45.520, -73.56),
            Station("low", "Low", "Le Plateau-Mont-Royal", 45.521, -73.56),
        ),
    }
    statuses = {
        "empty": status(0, 20),
        "rich": status(15, 5),
        "half": status(10, 10),
        "full": status(19, 1),
        "low": status(1, 19),
    }
    policy = make_policy(zones, {})
    free = {"downtown": 1, "plateau": 1}

    plans = [policy.plan(START + cycle * CYCLE, statuses, free) for cycle in range(3)]

    assert [(m.from_station_id, m.to_station_id) for m in plans[1]] == [("full", "low")]
    assert [(m.from_station_id, m.to_station_id) for m in plans[2]] == [
        ("rich", "empty"),
        ("full", "low"),
    ]
    assert plans[2][0].move_id is not None


def test_an_award_for_a_station_no_longer_short_is_skipped_as_stale() -> None:
    """A call whose station recovered before the award is counted, not run."""
    zones = {
        "downtown": (Station("empty", "Empty", "Ville-Marie", 45.500, -73.57),),
        "plateau": (
            Station("rich", "Rich", "Le Plateau-Mont-Royal", 45.505, -73.57),
            Station("half", "Half", "Le Plateau-Mont-Royal", 45.510, -73.57),
        ),
    }
    statuses = {"empty": status(0, 20), "rich": status(15, 5), "half": status(10, 10)}
    policy = make_policy(zones, {})
    free = {"downtown": 2, "plateau": 2}

    for cycle in range(2):
        policy.plan(START + cycle * CYCLE, statuses, free)
    recovered = {**statuses, "empty": status(10, 10)}

    assert policy.plan(START + 2 * CYCLE, recovered, free) == []
    assert policy.stale_trades == 1
    assert policy.plan(START + 3 * CYCLE, recovered, free) == []
    assert policy.stale_trades == 1


class VeryEarly:
    """Always asks the zone to act very early."""

    def choose(self, task, instructions, facts, options) -> ModelChoice:
        """Pick very_early."""
        return ModelChoice("very_early", "Crowds leave the fireworks", "test-model")


def test_an_event_lets_the_model_make_the_zone_act_earlier() -> None:
    """Near fireworks, the model's earlier threshold sends a truck that the usual one would not."""
    zones = {
        "z": (
            Station("port", "Old Port", "Ville-Marie", 45.5075, -73.5540),
            Station("spare", "Spare", "Ville-Marie", 45.5085, -73.5540),
        )
    }
    statuses = {"port": status(5, 15), "spare": status(14, 6)}
    event = CityEvent("Fireworks", START, START + timedelta(hours=2), 45.5225, -73.5345, 3000)

    usual = make_policy(zones, {}).plan(START, statuses, {"z": 2})
    alerts = ZoneAlerts([event], VeryEarly(), InlineQueue(), 3)
    early = make_policy(zones, {}, alerts).plan(START, statuses, {"z": 2})

    assert usual == []
    assert [(m.from_station_id, m.to_station_id) for m in early] == [("spare", "port")]
    assert [a.kind for a in alerts.raised] == ["event"]


def test_a_traded_move_names_who_chose_its_winner() -> None:
    """The decision's model is the label contract net wrote before "chose it", else rules."""
    reason = "Contract net: plateau fills Empty. hosted:openrouter.ai chose it: Closest."

    assert AgentPolicy._chooser(reason) == "hosted:openrouter.ai"
    assert AgentPolicy._chooser("Contract net: plateau fills Empty") == "rules"


def test_a_bidder_holding_back_moves_fewer_bikes_and_keeps_its_reason() -> None:
    """With bid limits the traded move carries only the offer, and the decision is reported."""
    zones = {
        "downtown": (Station("empty", "Empty", "Ville-Marie", 45.500, -73.57),),
        "plateau": (
            Station("rich", "Rich", "Le Plateau-Mont-Royal", 45.505, -73.57),
            Station("half", "Half", "Le Plateau-Mont-Royal", 45.510, -73.57),
        ),
    }
    statuses = {"empty": status(0, 20), "rich": status(15, 5), "half": status(10, 10)}
    asker = ScriptedAsker(
        {"offers": [{"station": 1, "offer": 2, "reason": "Fireworks at 21:00 nearby."}]}
    )
    clock = ReplayClock(START)
    limits = BidLimits(InlineQueue(), 50, CYCLE, AskerBidAdvisor(asker))  # type: ignore[arg-type]
    net = ContractNet(
        MemoryTenderStore(clock),
        AgentRunReport("replay", "one-device", START),
        truck_capacity=20,
        max_move_m=5000,
        calls_per_zone=3,
        bid_window_seconds=600,
        tender_ttl_seconds=1800,
        limits=limits,
    )
    policy = AgentPolicy(zones, {}, net, clock, 20, risk_threshold=3, max_move_m=5000)
    free = {"downtown": 2, "plateau": 2}

    plans = [policy.plan(START + cycle * CYCLE, statuses, free) for cycle in range(3)]

    assert [(m.from_station_id, m.to_station_id, m.bikes) for m in plans[2]] == [
        ("rich", "empty", 2)
    ]
    assert policy.decisions()["bid"][0]["reason"] == "Fireworks at 21:00 nearby."
