"""Asking the shared model client which zone should lend a truck to a zone short of trucks."""

from collections.abc import Sequence
from typing import Any

from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.model_option import ModelOption
from bixi_dispatch_agents.domain.zone_need import ZoneNeed
from bixi_dispatch_agents.services.model_asker import SCORING_GOALS, ModelAsker

TASK = "loan"
NONE = "none"
INSTRUCTIONS = (
    "You decide whether one dispatch zone of BIXI, the Montreal bike-share, lends one of its "
    "trucks to another zone for the rest of this hour. The borrowing zone has stations about "
    "to run out of bikes or docks that its own trucks cannot reach this cycle. Each option is "
    "a zone less short than the borrower: it says how many trucks that zone has, how many of "
    "its stations are at risk, how many of those its own trucks leave short, and how far its "
    "centre is from the borrower's. A lent truck leaves "
    "its own zone with one truck fewer until the hour ends, and a far lender loses time "
    "driving over. Choose the lender whose truck helps riders most overall, or answer none if "
    "no loan is worth it. Write the reason for a dispatcher, in plain words, naming the "
    "zones, as one or two complete sentences that make sense on their own." + SCORING_GOALS
)


class AskerLoanAdvisor:
    """Offers each possible lender as an option, plus none, so the model can only pick those."""

    def __init__(self, asker: ModelAsker) -> None:
        """Set the shared model client.

        Args:
            asker: Asks the guarded model, and counts its fallbacks.
        """
        self._asker = asker

    def advise(
        self, borrower: ZoneNeed, lenders: Sequence[ZoneNeed], situation: str | None
    ) -> ModelChoice | None:
        """Ask the model to pick a lender. Blocks while it answers.

        Args:
            borrower: The zone short of trucks.
            lenders: Zones that can spare a truck.
            situation: A known event or demand surge in the borrower's zone, or None.

        Returns:
            The model's choice, a lender's zone or "none", or None if the rules must decide.
        """
        options = [ModelOption(need.zone, self._summary(need, borrower)) for need in lenders] + [
            ModelOption(NONE, "Lend no truck; every zone keeps its own trucks this hour")
        ]
        facts: dict[str, Any] = {
            "borrower": {
                "zone": borrower.zone,
                "trucks": borrower.trucks,
                "stations_at_risk": borrower.at_risk,
                "stations_its_trucks_cannot_serve": borrower.unserved,
            },
        }
        if situation:
            facts["borrower"]["situation"] = situation
        choice = self._asker.choose(TASK, INSTRUCTIONS, facts, options)
        valid = {option.option_id for option in options}
        if choice is None or choice.option_id not in valid:
            return None
        return choice

    @staticmethod
    def _summary(lender: ZoneNeed, borrower: ZoneNeed) -> str:
        """Describe one possible lender in a line.

        Args:
            lender: The zone that could lend.
            borrower: The zone that would borrow, for the distance.

        Returns:
            The zone, its trucks, its stations at risk and how many its trucks leave short, and
            the distance between centres.
        """
        served = (
            "all served by its own trucks"
            if lender.unserved <= 0
            else f"{lender.unserved} left short by its own trucks"
        )
        line = (
            f"Zone {lender.zone} has {lender.trucks} trucks and {lender.at_risk} stations at "
            f"risk, {served}"
        )
        distance = lender.distance_km(borrower)
        if distance is not None:
            line += f"; its centre is {distance:.1f} km from zone {borrower.zone}"
        return line
