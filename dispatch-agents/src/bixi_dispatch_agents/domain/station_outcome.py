"""What BIXI itself reported about one station around an anomaly verdict."""

from dataclasses import dataclass


@dataclass(frozen=True)
class StationOutcome:
    """BIXI's own signals for one station, before and after a verdict.

    Attributes:
        station_id: The station.
        flagged_before: Whether its last report at or before the verdict already said it was
            not installed, not renting or not returning, or an alert naming it was active then.
        flagged_after: Whether a report after the verdict, within the window, said so, or an
            alert naming the station started within the window.
        reported_after: Whether it sent any new report after the verdict, within the window.
        flags: Which signals were seen after the verdict, such as "not_installed".
    """

    station_id: str
    flagged_before: bool
    flagged_after: bool
    reported_after: bool
    flags: tuple[str, ...] = ()

    @property
    def newly_flagged(self) -> bool:
        """Whether BIXI flagged the station after the verdict and not already before it."""
        return self.flagged_after and not self.flagged_before

    @property
    def known(self) -> bool | None:
        """The answer key: whether BIXI flagged the station, or None if it cannot be told.

        A station newly flagged is a real problem. One that reported again with no new flag
        is not. One that sent nothing after the verdict and got no flag cannot be judged,
        since a station that stopped reporting has no way to show a flag.

        Returns:
            True, False, or None for unknown.
        """
        if self.newly_flagged:
            return True
        return False if self.reported_after else None
