"""Model inputs paired with the observed demand."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class LabelledRows:
    """Feature rows and their departures and arrivals.

    Attributes:
        features: One row per station and hour, in the order of FEATURE_NAMES.
        labels: Departures in column 0 and arrivals in column 1.
    """

    features: np.ndarray
    labels: np.ndarray

    def __len__(self) -> int:
        """Count the rows.

        Returns:
            The number of rows.
        """
        return len(self.labels)

    @classmethod
    def empty(cls, width: int) -> "LabelledRows":
        """Create a set with no rows.

        Args:
            width: Number of feature columns.

        Returns:
            The empty set.
        """
        return cls(np.empty((0, width), dtype=np.float32), np.empty((0, 2), dtype=np.float32))

    @classmethod
    def concat(cls, parts: Sequence["LabelledRows"]) -> "LabelledRows":
        """Join several sets in order.

        Args:
            parts: The sets to join. At least one is required.

        Returns:
            The combined set.
        """
        return cls(
            np.concatenate([part.features for part in parts]),
            np.concatenate([part.labels for part in parts]),
        )

    def interleave(self, parts: int) -> list["LabelledRows"]:
        """Deal the rows into parts like cards, so each part sees every station and season.

        Args:
            parts: Number of parts.

        Returns:
            The parts, whose sizes differ by at most one row.
        """
        return [
            LabelledRows(self.features[offset::parts], self.labels[offset::parts])
            for offset in range(parts)
        ]
