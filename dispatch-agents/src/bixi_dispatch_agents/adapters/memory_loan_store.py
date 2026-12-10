"""Truck loans and zone needs kept in memory, for replays and tests."""

from datetime import datetime

from bixi_dispatch_agents.domain.truck_loan import TruckLoan
from bixi_dispatch_agents.domain.zone_need import ZoneNeed


class MemoryLoanStore:
    """Keeps each hour's loans and needs, claiming each lender's slot at most once.

    Attributes:
        failing: Whether every request fails.
    """

    def __init__(self) -> None:
        """Initialize an empty table."""
        self._loans: dict[datetime, dict[tuple[str, int], TruckLoan]] = {}
        self._needs: dict[datetime, dict[str, ZoneNeed]] = {}
        self.failing = False

    def loans(self, hour: datetime) -> list[TruckLoan] | None:
        """Read the loans of one hour.

        Args:
            hour: UTC start of the hour.

        Returns:
            The loans, or None while failing.
        """
        if self.failing:
            return None
        return list(self._loans.get(hour, {}).values())

    def claim(self, loan: TruckLoan) -> bool | None:
        """Make a loan only if that lender's slot is still free this hour.

        Args:
            loan: The loan.

        Returns:
            Whether it was applied, or None while failing.
        """
        if self.failing:
            return None
        hour = self._loans.setdefault(loan.hour, {})
        key = (loan.lender, loan.slot)
        if key in hour:
            return False
        hour[key] = loan
        return True

    def needs(self, hour: datetime) -> list[ZoneNeed] | None:
        """Read every zone's latest need this hour.

        Args:
            hour: UTC start of the hour.

        Returns:
            The needs, or None while failing.
        """
        if self.failing:
            return None
        return list(self._needs.get(hour, {}).values())

    def publish(self, hour: datetime, need: ZoneNeed) -> bool:
        """Replace a zone's need for the hour.

        Args:
            hour: UTC start of the hour.
            need: The zone's need.

        Returns:
            False while failing, True otherwise.
        """
        if self.failing:
            return False
        self._needs.setdefault(hour, {})[need.zone] = need
        return True
