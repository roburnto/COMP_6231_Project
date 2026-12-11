"""Asking the shared model client which bid should win a contract-net call."""

from collections.abc import Mapping
from typing import Any

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.award_choice import AwardChoice
from bixi_dispatch_agents.domain.model_option import ModelOption
from bixi_dispatch_agents.domain.station_balance import StationBalance
from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid
from bixi_dispatch_agents.services.model_asker import SCORING_GOALS, ModelAsker

TASK = "trade"
INSTRUCTIONS = (
    "You run the award step of a contract-net trade between dispatch zones of BIXI, the "
    "Montreal bike-share. One zone posted a call because one of its stations is about to run "
    "out of bikes, or out of docks, and its own trucks cannot fix it. Other zones bid to fill "
    "it from one of their stations. Choose the bid that best serves riders: weigh the truck's "
    "distance, which sets how soon the station is fixed and how long the truck is away, "
    "against how many of the bikes asked for the bid covers. Write the reason for a "
    "dispatcher, in plain words, naming the zones, as one or two complete sentences that make "
    "sense on their own. Each bid says how many bikes or docks its "
    "station has now and how they will change this hour, and how many truck trips its zone "
    "has left this cycle: a bid from a zone with no trip left only moves when one frees up, "
    "and a bid that takes bikes from a station about to empty trades one shortage for another. "
    "A bidding zone's own agent may say why it offers what it does; weigh that too." + SCORING_GOALS
)


class AskerTradeAdvisor:
    """Offers each bid as an option, so the model can only pick a zone that bid."""

    def __init__(self, asker: ModelAsker) -> None:
        """Set the shared model client.

        Args:
            asker: Asks the guarded model, and counts its fallbacks.
        """
        self._asker = asker

    def advise(
        self,
        tender: Tender,
        stations: Mapping[str, Station],
        target: StationBalance | None = None,
    ) -> AwardChoice | None:
        """Ask the model to pick a call's winner. Blocks while it answers.

        Args:
            tender: A call with at least one bid.
            stations: Every station by ID, for names in the facts.
            target: What the call's station still lacks, with its state, or None.

        Returns:
            The model's choice, or None if the rules must decide.
        """
        by_bidder = {bid.bidder: bid for bid in tender.bids}
        options = [
            ModelOption(bid.bidder, self._summary(bid, stations))
            for bid in sorted(tender.bids, key=lambda b: b.bidder)
        ]
        facts: dict[str, Any] = {
            "call": {
                "zone": tender.posted_by,
                "station": self._name(tender.station_id, stations),
                "short_of": tender.kind,
                "bikes_asked": tender.bikes,
            },
        }
        if target is not None:
            facts["call"].update(
                {
                    "bikes_now": target.bikes_now,
                    "docks_now": target.docks_now,
                    "net_change_this_hour": target.net_hour,
                    "still_short_after_own_moves": target.bikes,
                }
            )
        choice = self._asker.choose(TASK, INSTRUCTIONS, facts, options)
        if choice is None or choice.option_id not in by_bidder:
            return None
        return AwardChoice(by_bidder[choice.option_id], choice.reason, choice.model)

    @classmethod
    def _summary(cls, bid: TenderBid, stations: Mapping[str, Station]) -> str:
        """Describe one bid in a line.

        Args:
            bid: The bid.
            stations: Every station by ID.

        Returns:
            The zone, its station, the bikes offered and the distance.
        """
        name = cls._name(bid.station_id, stations)
        line = f"Zone {bid.bidder} offers {bid.bikes} from {name}, {bid.cost:.0f} m away"
        if bid.source_bikes is not None and bid.source_docks is not None:
            net = bid.source_net or 0.0
            line += (
                f"; that station has {bid.source_bikes} bikes and {bid.source_docks} free "
                f"docks now, {net:+.1f} bikes expected this hour"
            )
        if bid.reason and bid.offered_by not in (None, "rules"):
            line += f"; zone {bid.bidder} says: {bid.reason}"
        if bid.spare_trips is not None:
            line += (
                f"; zone {bid.bidder} has {bid.spare_trips} truck trips left this cycle"
                if bid.spare_trips
                else f"; zone {bid.bidder} has no truck trip left this cycle"
            )
        return line

    @staticmethod
    def _name(station_id: str, stations: Mapping[str, Station]) -> str:
        """Name a station, or give its ID if it is unknown.

        Args:
            station_id: The station.
            stations: Every station by ID.

        Returns:
            Its name.
        """
        station = stations.get(station_id)
        return station_id if station is None else station.name
