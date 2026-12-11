"""Asking the shared model client how much of its spare a zone should offer other zones."""

from collections.abc import Mapping, Sequence
from typing import Any

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.spare_limit import SpareLimit
from bixi_dispatch_agents.domain.station_balance import BIKES, StationBalance
from bixi_dispatch_agents.services.model_asker import SCORING_GOALS, ModelAsker

TASK = "bid"
MAX_REASON_CHARS = 120
INSTRUCTIONS = (
    "You run the bidding side of a contract-net trade between dispatch zones of BIXI, the "
    "Montreal bike-share. Other zones have posted calls for stations about to run out of "
    "bikes or docks. Your zone can answer from its spare stations, which the forecast says "
    "can give bikes away, or take bikes in, this hour without falling below half full or "
    "rising above it. For each spare station, decide how much of its spare to offer: all of "
    "it, part, or none. Keep some back when the station is likely to need it soon, for "
    "example a known event starting nearby within two hours, a busy expected change this "
    "hour, or a zone that already has stations at risk it cannot serve. Offer freely when "
    "nothing points to a later need. Write each reason as one complete sentence for a "
    "dispatcher, in plain words; the other zone's agent reads it when it chooses a winner."
    + SCORING_GOALS
)


class AskerBidAdvisor:
    """Asks the model for one offer per spare station, bounded by that station's spare."""

    def __init__(self, asker: ModelAsker) -> None:
        """Set the shared model client.

        Args:
            asker: Asks the guarded model, and counts its fallbacks.
        """
        self._asker = asker

    def advise(
        self,
        zone: str,
        result: PlanResult,
        stations: Mapping[str, Station],
        events: Mapping[str, Sequence[str]],
    ) -> list[SpareLimit] | None:
        """Ask the model how much each spare station offers. Blocks while it answers.

        Args:
            zone: The bidding zone.
            result: The zone's plan this cycle, with its spares.
            stations: Every station by ID, for names in the facts.
            events: Known events soon near each spare station, by station ID.

        Returns:
            One limit per spare station, or None if the rules must decide.
        """
        spares = list(result.spares)
        if not spares:
            return None
        facts: dict[str, Any] = {
            "zone": zone,
            "stations_at_risk": result.at_risk,
            "stations_its_own_moves_left_short": len(result.shortages),
            "truck_trips_left_this_cycle": result.spare_trips,
            "spare_stations": [
                self._fact(number, spare, stations, events)
                for number, spare in enumerate(spares, start=1)
            ],
        }
        answer = self._asker.ask(
            TASK, INSTRUCTIONS, facts, self.schema(len(spares), max(s.bikes for s in spares))
        )
        if answer is None:
            return None
        limits: list[SpareLimit] = []
        seen: set[int] = set()
        for item in answer.data.get("offers", []):
            number = int(item.get("station", 0))
            if not 1 <= number <= len(spares) or number in seen:
                continue
            seen.add(number)
            spare = spares[number - 1]
            offer = max(0, min(int(item.get("offer", 0)), spare.bikes))
            reason = " ".join(str(item.get("reason", "")).split())
            limits.append(
                SpareLimit(
                    spare.station_id, spare.kind, offer, reason[:MAX_REASON_CHARS], answer.model
                )
            )
        return limits or None

    @staticmethod
    def schema(count: int, most: int) -> dict[str, Any]:
        """Describe the answer: one offer per spare station.

        Args:
            count: Spare stations.
            most: Largest spare, which bounds every offer.

        Returns:
            The JSON schema of the answer.
        """
        return {
            "type": "object",
            "properties": {
                "offers": {
                    "type": "array",
                    "minItems": count,
                    "maxItems": count,
                    "items": {
                        "type": "object",
                        "properties": {
                            "station": {"type": "integer", "minimum": 1, "maximum": count},
                            "offer": {"type": "integer", "minimum": 0, "maximum": most},
                            "reason": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": MAX_REASON_CHARS,
                            },
                        },
                        "required": ["station", "offer", "reason"],
                    },
                }
            },
            "required": ["offers"],
        }

    @staticmethod
    def _fact(
        number: int,
        spare: StationBalance,
        stations: Mapping[str, Station],
        events: Mapping[str, Sequence[str]],
    ) -> dict[str, Any]:
        """Describe one spare station.

        Args:
            number: Its number in the question.
            spare: Its balance after the zone's own moves.
            stations: Every station by ID.
            events: Known events soon near each spare station.

        Returns:
            The station's facts.
        """
        station = stations.get(spare.station_id)
        fact: dict[str, Any] = {
            "station": number,
            "name": spare.station_id if station is None else station.name,
            "can_spare": (
                f"gives up to {spare.bikes} bikes"
                if spare.kind == BIKES
                else f"takes up to {spare.bikes} bikes"
            ),
            "bikes_now": spare.bikes_now,
            "free_docks_now": spare.docks_now,
            "expected_change_this_hour": spare.net_hour,
        }
        if events.get(spare.station_id):
            fact["events_soon"] = list(events[spare.station_id])
        return fact
