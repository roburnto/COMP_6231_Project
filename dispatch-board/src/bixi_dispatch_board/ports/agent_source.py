"""Interface for reading what the agents hold, trade and plan."""

from datetime import date, datetime
from typing import Protocol

from bixi_dispatch_board.domain.agent_snapshot import AgentSnapshot


class AgentSource(Protocol):
    """Reads the agents' leases, contract-net trades and latest plans."""

    def read(self, consistency: str, day: date, now: datetime) -> AgentSnapshot:
        """Read everything the Agent View shows at one consistency level.

        Args:
            consistency: "QUORUM" or "ONE".
            day: Montreal day of the trades and plans.
            now: UTC time of the refresh.

        Returns:
            The snapshot.

        Raises:
            BoardReadError: If any read failed.
        """
        ...
