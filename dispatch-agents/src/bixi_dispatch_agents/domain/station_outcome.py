"""What BIXI itself reported about one station around an anomaly verdict."""

from dataclasses import dataclass


@dataclass(frozen=True)
class StationOutcome:
    """BIXI's own signals for one station, before and after a verdict.

    Attributes:
        station_id: The station.
        flagged_before: Whether its last report at or before the verdict already said it was
            not installed, not renting or not returning.
        flagged_after: Whether a report after the verdict, within the window, said so, or a
            current system alert names the station.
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
