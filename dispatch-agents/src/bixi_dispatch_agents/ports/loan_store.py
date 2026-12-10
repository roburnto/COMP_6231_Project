"""Port for the shared table of truck loans and zone needs."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from bixi_dispatch_agents.domain.truck_loan import TruckLoan
from bixi_dispatch_agents.domain.zone_need import ZoneNeed


class LoanStore(Protocol):
    """Keeps each hour's truck loans, claimed once each, and each zone's latest need."""

    def loans(self, hour: datetime) -> Sequence[TruckLoan] | None:
        """Read the loans of one hour.

        Args:
            hour: UTC start of the hour.

        Returns:
            The loans, or None if the read failed.
        """
        ...

    def claim(self, loan: TruckLoan) -> bool | None:
        """Make a loan only if that lender's slot is still free this hour.

        Args:
            loan: The loan, which expires when its hour ends.

        Returns:
            Whether this loan was the one applied, or None if the request failed.
        """
        ...

    def needs(self, hour: datetime) -> Sequence[ZoneNeed] | None:
        """Read every zone's latest need this hour.

        Args:
            hour: UTC start of the hour.

        Returns:
            The needs, or None if the read failed.
        """
        ...

    def publish(self, hour: datetime, need: ZoneNeed) -> bool:
        """Replace a zone's need for the hour.

        Args:
            hour: UTC start of the hour.
            need: The zone's need.

        Returns:
            Whether it was written.
        """
        ...
