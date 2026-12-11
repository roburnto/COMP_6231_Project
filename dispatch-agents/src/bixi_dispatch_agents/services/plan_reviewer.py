"""The model's review of a zone's truck plan, after the solver has stored it."""

import logging
import threading
from collections.abc import Mapping, Sequence
from typing import Any

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.depletion import minutes_until_empty
from bixi_dispatch_agents.domain.move_review import DROP, KEEP, MoveReview
from bixi_dispatch_agents.domain.plan_review import PlanReview
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.zone_plan import ZonePlan
from bixi_dispatch_agents.ports.answer_asker import AnswerAsker
from bixi_dispatch_agents.ports.review_sink import ReviewSink
from bixi_dispatch_agents.services.model_asker import SCORING_GOALS

logger = logging.getLogger(__name__)

TASK = "plan_review"
RULES = "rules"
RULES_REASON = "No model answered, so the solver's order stands. "
MAX_REASON_CHARS = 500

INSTRUCTIONS = (
    "You review the truck moves a solver planned for one zone of BIXI bike share in "
    "Montreal, for the next hour. Each move carries bikes from a station with spare bikes to "
    "a station about to run out of bikes, or away from one about to run out of docks. You may "
    "keep or drop each move and choose the order the kept ones are done in, but you cannot "
    "add a move or change one. Drop a move only when the facts show it will not help, for "
    "example when the station it serves is not really at risk, or when its origin is about "
    "to need its own bikes. Answer with every move exactly once, kept moves first in the "
    "order to do them, each with two plain sentences a dispatcher can read aloud: what the "
    "move does for the station at risk, and why it sits at that place in the order, compared "
    "with the move before it or after it. Name the stations, and use only the facts you are given. "
    "Give the real reason for the order: a station's minutes_until_empty or minutes_until_full "
    "when it is more urgent than the others, the bikes moved when size decides, or both. Never "
    "say a move is first only because of the order you were given, and do not copy the "
    "solver's note. Write for a dispatcher: say a station is already empty when its minutes are "
    "0 instead of quoting the field name, never say a move is done first because it is done "
    "first, and name no model. "
    "The zone's truck trips this cycle bound how many moves start now, in the order you give."
    + SCORING_GOALS
)


def answer_schema(count: int) -> dict[str, Any]:
    """Describe the answer for a plan of some moves.

    The list must hold every move once, so its length and the move numbers are bounded, and
    the shared client sends an answer outside them back to the model.

    Args:
        count: Moves in the plan.

    Returns:
        The JSON schema of the answer.
    """
    return {
        "type": "object",
        "properties": {
            "moves": {
                "type": "array",
                "minItems": count,
                "maxItems": count,
                "items": {
                    "type": "object",
                    "properties": {
                        "move": {"type": "integer", "minimum": 1, "maximum": count},
                        "keep": {"type": "boolean"},
                        "reason": {"type": "string", "minLength": 1, "maxLength": 480},
                    },
                    "required": ["move", "keep", "reason"],
                },
            }
        },
        "required": ["moves"],
    }


class PlanReviewer:
    """Asks a model to keep, drop or reorder a plan's moves, and stores its reasons.

    The model picks only among the solver's moves, so it cannot invent a truck, a station or
    a bike count. A plan whose moves match the zone's last reviewed plan reuses that review
    without asking again, since the solver repeats itself while the state does not change.
    """

    def __init__(
        self,
        asker: AnswerAsker,
        sink: ReviewSink | None = None,
        report: AgentRunReport | None = None,
    ) -> None:
        """Initialize the reviewer.

        Args:
            asker: Asks the models, with the shared guardrails.
            sink: Stores each review beside its plan, or None in a replay.
            report: Counts reviews, or None in a replay.
        """
        self._asker = asker
        self._sink = sink
        self._report = report
        self._last: dict[str, tuple[tuple[tuple[str, str, int], ...], PlanReview]] = {}
        self._lock = threading.Lock()

    def review(
        self,
        zone: str,
        moves: Sequence[PlannedMove],
        stations: Mapping[str, Station],
        statuses: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
        trips: int | None = None,
    ) -> PlanReview | None:
        """Review one zone's moves.

        Args:
            zone: The zone.
            moves: The solver's moves, in its order.
            stations: Stations by ID, for their names.
            statuses: Each station's state when the plan was made.
            forecasts: Each station's forecast for the hour.
            trips: Truck trips the zone can start this cycle, or None if unknown.

        Returns:
            The review, or None when there are no moves. When no model gives a valid answer,
            the rules keep every move in the solver's order, with the model "rules", and the
            next plan asks a model again.
        """
        if not moves:
            return None
        key = tuple((m.from_station_id, m.to_station_id, m.bikes) for m in moves)
        with self._lock:
            last = self._last.get(zone)
        if last is not None and last[0] == key:
            self._count("reviews_reused")
            return PlanReview(last[1].moves, last[1].model, reused=True)
        facts = self._facts(zone, moves, stations, statuses, forecasts)
        if trips is not None:
            facts["truck_trips_this_cycle"] = trips
        answer = self._asker.ask(TASK, INSTRUCTIONS, facts, answer_schema(len(moves)))
        if answer is None:
            self._count("reviews_failed")
            return self._by_rules(moves)
        verdicts = self._verdicts(answer.data, len(moves))
        if verdicts is None:
            logger.warning("The %s review did not name each move once, so the plan stands", zone)
            self._count("reviews_invalid")
            return self._by_rules(moves)
        review = PlanReview(verdicts, answer.model)
        with self._lock:
            self._last[zone] = (key, review)
        self._count("plan_reviews")
        return review

    def review_and_store(
        self,
        plan: ZonePlan,
        stations: Mapping[str, Station],
        statuses: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
        trips: int | None = None,
    ) -> PlanReview | None:
        """Review a stored plan and add the verdicts to its rows.

        Args:
            plan: The plan as stored, with a fixed ID on every move.
            stations: Stations by ID.
            statuses: Each station's state when the plan was made.
            forecasts: Each station's forecast for the hour.
            trips: Truck trips the zone can start this cycle, or None if unknown.

        Returns:
            The review, or None if the plan has no moves.
        """
        review = self.review(plan.zone, plan.moves, stations, statuses, forecasts, trips)
        if review is None:
            return None
        if self._report is not None:
            self._report.review_dropped_moves += review.dropped
        if self._sink is not None and not self._sink.write(plan, review):
            logger.warning("Could not store every verdict of the %s review", plan.zone)
            self._count("review_store_failures")
        return review

    @staticmethod
    def apply(moves: Sequence[PlannedMove], review: PlanReview | None) -> list[PlannedMove]:
        """Keep the moves the review kept, in its order.

        Args:
            moves: The solver's moves.
            review: The review, or None to keep the solver's plan as it is.

        Returns:
            The moves to carry out.
        """
        if review is None:
            return list(moves)
        return [moves[index] for index in review.kept_in_order]

    @staticmethod
    def _by_rules(moves: Sequence[PlannedMove]) -> PlanReview:
        """Keep the solver's plan as it is, marked as decided by the rules.

        Args:
            moves: The solver's moves.

        Returns:
            Every move kept, in order, with the solver's own reason.
        """
        return PlanReview(
            tuple(
                MoveReview(index, KEEP, index + 1, (RULES_REASON + move.reason)[:MAX_REASON_CHARS])
                for index, move in enumerate(moves)
            ),
            RULES,
        )

    def _count(self, name: str) -> None:
        """Add one to a counter of the run report.

        Args:
            name: The report's attribute.
        """
        if self._report is not None:
            setattr(self._report, name, getattr(self._report, name) + 1)

    @staticmethod
    def _verdicts(data: Mapping[str, Any], count: int) -> tuple[MoveReview, ...] | None:
        """Check the answer names every move once, and turn it into verdicts.

        Args:
            data: The answer, already matching the schema.
            count: Moves in the plan.

        Returns:
            One verdict per move in the plan's order, or None if a move is missing, repeated
            or unknown.
        """
        items = data.get("moves")
        if not isinstance(items, list):
            return None
        numbers = [item.get("move") for item in items if isinstance(item, Mapping)]
        if sorted(n for n in numbers if isinstance(n, int)) != list(range(1, count + 1)):
            return None
        by_index: dict[int, MoveReview] = {}
        rank = 0
        for item in items:
            keep = bool(item.get("keep"))
            if keep:
                rank += 1
            reason = " ".join(str(item.get("reason", "")).split())[:MAX_REASON_CHARS]
            index = item["move"] - 1
            by_index[index] = MoveReview(
                index, KEEP if keep else DROP, rank if keep else None, reason
            )
        return tuple(by_index[i] for i in range(count))

    @staticmethod
    def _facts(
        zone: str,
        moves: Sequence[PlannedMove],
        stations: Mapping[str, Station],
        statuses: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
    ) -> dict[str, Any]:
        """Describe the plan for the model.

        Args:
            zone: The zone.
            moves: The solver's moves.
            stations: Stations by ID.
            statuses: Each station's state.
            forecasts: Each station's forecast for the hour.

        Returns:
            The zone and each move with both stations' state and forecast.
        """

        def describe(station_id: str) -> dict[str, Any]:
            """Summarize one station.

            Args:
                station_id: The station.

            Returns:
                Its name, bikes, docks and forecast for the hour.
            """
            station = stations.get(station_id)
            status = statuses.get(station_id)
            forecast = forecasts.get(station_id)
            net = 0.0 if forecast is None else forecast.arrivals - forecast.departures
            return {
                "name": station.name if station else station_id,
                "bikes": None if status is None else status.bikes_available,
                "docks": None if status is None else status.docks_available,
                "forecast_departures": None if forecast is None else round(forecast.departures, 1),
                "forecast_arrivals": None if forecast is None else round(forecast.arrivals, 1),
                "minutes_until_empty": None
                if status is None
                else minutes_until_empty(status.bikes_available, net),
                "minutes_until_full": None
                if status is None
                else minutes_until_empty(status.docks_available, -net),
            }

        return {
            "zone": zone,
            "moves": [
                {
                    "move": number,
                    "from": describe(move.from_station_id),
                    "to": describe(move.to_station_id),
                    "bikes": move.bikes,
                    "distance_m": move.distance_m,
                    "solver_note": move.reason.split(" The truck takes")[0],
                }
                for number, move in enumerate(moves, start=1)
            ],
        }
