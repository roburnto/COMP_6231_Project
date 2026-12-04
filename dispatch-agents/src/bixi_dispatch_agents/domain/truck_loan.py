"""One truck lent by one zone to another for the rest of an hour."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class TruckLoan:
    """A truck a zone lends to another zone until the hour ends.

    Attributes:
        hour: UTC start of the hour the loan lasts for.
        lender: The zone that gives up the truck.
        slot: Which of the lender's lendable trucks, from 0, so one truck is lent once.
        borrower: The zone that uses the truck.
        reason: Why this lender was chosen, for a dispatcher.
        model: Label of the model that chose the lender, or "rules".
        loaned_at: UTC time the loan was made.
    """

    hour: datetime
    lender: str
    slot: int
    borrower: str
    reason: str
    model: str
    loaned_at: datetime
