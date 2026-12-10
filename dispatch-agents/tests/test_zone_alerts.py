"""Tests for ZoneAlerts and the built-in event list."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.adapters.json_event_list import JsonEventList
from bixi_dispatch_agents.domain.city_event import CityEvent
from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.model_option import ModelOption
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.services.inline_queue import InlineQueue
from bixi_dispatch_agents.services.zone_alerts import ZoneAlerts

NOW = datetime(2026, 7, 3, 1, 0, tzinfo=UTC)
STATIONS = (
    Station("port", "Old Port", "Ville-Marie", 45.5075, -73.5540),
    Station("far", "Far", "Ahuntsic", 45.5600, -73.6600),
)
FIREWORKS = CityEvent("Fireworks", NOW - timedelta(minutes=30), NOW, 45.5225, -73.5345, 3000)


class FixedAsker:
    """Always picks the given level, and records each question.

    Attributes:
        asked: The facts of each question.
    """

    def __init__(self, level: str | None) -> None:
        """Initialize the asker.

        Args:
            level: The level to pick, or None to decline.
        """
        self._level = level
        self.asked: list[Mapping[str, Any]] = []

    def choose(
        self,
        task: str,
        instructions: str,
        facts: Mapping[str, Any],
        options: Sequence[ModelOption],
    ) -> ModelChoice | None:
        """Pick the level, or decline."""
        self.asked.append(facts)
        if self._level is None:
            return None
        return ModelChoice(self._level, "Crowds leave the fireworks", "test-model")


def status(bikes: int, docks: int) -> StationStatus:
    """Build an in-service status.

    Args:
        bikes: Bikes available.
        docks: Docks available.

    Returns:
        The status.
    """
    return StationStatus(bikes, docks, True, True, True, None)


def test_an_event_nearby_lets_the_model_set_an_earlier_threshold() -> None:
    """Near a listed event the model is asked once, and its level raises the threshold."""
    asker = FixedAsker("very_early")
    decided = []
    alerts = ZoneAlerts(
        [FIREWORKS], asker, InlineQueue(), 3, on_decided=lambda a, c: decided.append((a, c))
    )
    statuses = {"port": status(5, 15)}

    anomaly = alerts.detect("downtown", STATIONS[:1], statuses, NOW)
    first = alerts.threshold(anomaly, statuses, {}, NOW)
    again = alerts.threshold(anomaly, statuses, {}, NOW + timedelta(minutes=10))

    assert anomaly is not None and anomaly.kind == "event"
    assert "Montreal time" in anomaly.detail and "2026-07-02 20:" in anomaly.detail
    assert first[0] == again[0] == 9
    assert len(asker.asked) == 1
    assert decided[0][1].option_id == "very_early"


def test_ordinary_cycles_ask_nothing_and_keep_the_usual_threshold() -> None:
    """Away from the event, or outside its hours, there is no anomaly and no model call."""
    asker = FixedAsker("early")
    alerts = ZoneAlerts([FIREWORKS], asker, InlineQueue(), 3)
    statuses = {"far": status(5, 15)}

    far = alerts.detect("north", STATIONS[1:], statuses, NOW)
    later = alerts.detect(
        "downtown", STATIONS[:1], {"port": status(5, 15)}, NOW + timedelta(hours=3)
    )

    assert far is None and later is None
    assert alerts.threshold(None, statuses, {}, NOW) == (3, None)
    assert asker.asked == []


def test_stations_far_off_the_forecast_are_a_demand_surge() -> None:
    """Enough stations well off the forecast over one surge window make a surge."""
    stations = tuple(Station(f"s{i}", f"S{i}", "Ville-Marie", None, None) for i in range(4))
    alerts = ZoneAlerts([], FixedAsker("early"), InlineQueue(), 3, surge_bikes=5, surge_stations=3)
    before = {s.station_id: status(10, 10) for s in stations}
    start = NOW - timedelta(minutes=10)
    alerts.expect("z", before, {}, (), start)

    calm = {**before, "s0": status(4, 16)}
    rush = {**before, "s0": status(4, 16), "s1": status(3, 17), "s2": status(16, 4)}

    assert alerts.detect("z", stations, rush, start + timedelta(minutes=5)) is None
    assert alerts.detect("z", stations, calm, NOW) is None
    surge = alerts.detect("z", stations, rush, NOW)
    assert surge is not None and surge.kind == "surge"
    assert surge.detail.startswith("3 stations") and "S1 (7 bikes)" in surge.detail
    assert alerts.threshold(surge, rush, {}, NOW)[0] == 6
    assert alerts.detect("z", stations, rush, NOW + timedelta(minutes=30)) is None


def test_stations_moved_by_trucks_are_not_a_surge() -> None:
    """A truck move's stations are left out, so the zone's own trucks never look like demand."""
    stations = tuple(Station(f"s{i}", f"S{i}", "Ville-Marie", None, None) for i in range(4))
    alerts = ZoneAlerts([], FixedAsker("early"), InlineQueue(), 3, surge_bikes=5, surge_stations=3)
    before = {s.station_id: status(10, 10) for s in stations}
    start = NOW - timedelta(minutes=10)
    moves = (PlannedMove("s2", "s1", 7, 100, "test"),)
    alerts.expect("z", before, {}, moves, start)

    trucked = {**before, "s0": status(4, 16), "s1": status(17, 3), "s2": status(3, 17)}

    assert alerts.detect("z", stations, trucked, NOW) is None


def test_a_declining_model_keeps_the_usual_threshold() -> None:
    """When the model declines or fails, the solver plans as usual."""
    alerts = ZoneAlerts([FIREWORKS], FixedAsker(None), InlineQueue(), 3)
    statuses = {"port": status(5, 15)}

    anomaly = alerts.detect("downtown", STATIONS[:1], statuses, NOW)

    assert alerts.threshold(anomaly, statuses, {}, NOW) == (3, None)


def test_the_built_in_list_holds_the_2026_fireworks_nights_in_utc() -> None:
    """Each listed day becomes one event, converted from Montreal time."""
    events = JsonEventList.load()

    fireworks = [e for e in events if "Feux" in e.name]
    assert len(fireworks) == 8
    assert fireworks[0].starts_at == datetime(2026, 7, 3, 0, 0, tzinfo=UTC)
    show = next(e for e in events if e.name.startswith("Fete nationale parade"))
    assert show.ends_at - show.starts_at == timedelta(hours=12)


def test_the_model_sees_the_zones_trucks_and_which_stations_empty_or_fill() -> None:
    """The question carries the trucks, the free trips and stations emptying or filling."""
    asker = FixedAsker("early")
    alerts = ZoneAlerts([FIREWORKS], asker, InlineQueue(), 3)
    statuses = {"port": status(1, 19)}

    anomaly = alerts.detect("downtown", STATIONS[:1], statuses, NOW)
    alerts.threshold(anomaly, statuses, {}, NOW, trucks=2, trips=1, busy=1)

    facts = asker.asked[0]
    assert (facts["trucks"], facts["truck_trips_this_cycle"], facts["trucks_busy"]) == (2, 1, 1)
    assert "stations_emptying_by_level" in facts
    assert "stations_filling_by_level" in facts
