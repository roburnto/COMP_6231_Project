"""The winner chosen for one contract-net call, and why."""

from dataclasses import dataclass

from bixi_dispatch_agents.domain.tender_bid import TenderBid


@dataclass(frozen=True)
class AwardChoice:
    """One call's winning bid and the reason for it.

    Attributes:
        bid: The winning bid, always one of the call's own bids.
        reason: One sentence on why it won.
        model: Label of the model that chose, or None if the rule chose.
    """

    bid: TenderBid
    reason: str
    model: str | None = None
