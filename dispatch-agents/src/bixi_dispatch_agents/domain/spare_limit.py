"""How much of a station's spare a zone is willing to give away to other zones."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SpareLimit:
    """The most a zone offers other zones from one of its spare stations.

    Attributes:
        station_id: The spare station.
        kind: "bikes" if it gives bikes, "docks" if it takes them.
        bikes: Most bikes it may give or take in bids, at most its spare.
        reason: Why, in a line for a dispatcher.
        model: Label of the model that set it, or "rules".
    """

    station_id: str
    kind: str
    bikes: int
    reason: str
    model: str
