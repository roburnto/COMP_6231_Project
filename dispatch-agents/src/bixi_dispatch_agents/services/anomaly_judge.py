"""Scoring anomaly verdicts against what BIXI itself reported afterwards."""

from collections.abc import Mapping, Sequence
from typing import Any

from bixi_dispatch_agents.domain.station_outcome import StationOutcome
from bixi_dispatch_agents.domain.suspect import NORMAL
from bixi_dispatch_agents.domain.verdict_score import VerdictScore

RULES = "rules"


class AnomalyJudge:
    """Uses BIXI's later flags on a station as the answer key for each verdict on it.

    A suspect counts as a real problem when, after the verdict and within the window, BIXI
    reported it not installed, not renting or not returning, or an alert naming it started,
    and it carried no such flag at the verdict. It counts as no problem when it reported again
    with no new flag. A suspect that sent nothing more and got no flag is unknown, since a
    station that stopped reporting cannot show a flag, and is left out of the scores and
    counted apart. The rules alone call every suspect an anomaly. A model is scored on the
    suspects it decided.
    """

    def score(
        self,
        suspects: Sequence[Mapping[str, Any]],
        models: Sequence[Mapping[str, Any]],
        outcomes: Mapping[str, StationOutcome],
    ) -> list[VerdictScore]:
        """Score the rules and each model.

        Args:
            suspects: The suspects, each with its station_id.
            models: Each model's entry from a model-compare report, with its verdicts.
            outcomes: BIXI's signals for each suspect, by station ID.

        Returns:
            The rules' score first, then each model's.
        """
        truth = {s["station_id"]: outcomes[s["station_id"]].known for s in suspects}
        scores = [self._count(RULES, {station_id: True for station_id in truth}, truth)]
        for model in models:
            called = {
                verdict["station_id"]: verdict["kind"] != NORMAL
                for verdict in model.get("verdicts", ())
                if verdict["station_id"] in truth
            }
            scores.append(self._count(model["model"], called, truth))
        return scores

    @staticmethod
    def base_rate(outcomes: Mapping[str, StationOutcome], suspects: set[str]) -> dict[str, Any]:
        """How often BIXI flagged stations that were not suspects, in the same window.

        Only stations whose outcome is known count, as for the suspects, so a station that
        never reported in the window is left out.

        Args:
            outcomes: BIXI's signals for every station, by ID.
            suspects: Station IDs that were suspects, left out.

        Returns:
            The stations counted, those newly flagged, and the share.
        """
        others = [
            o
            for station_id, o in outcomes.items()
            if station_id not in suspects and o.known is not None
        ]
        flagged = sum(1 for o in others if o.newly_flagged)
        return {
            "stations": len(others),
            "newly_flagged": flagged,
            "share": round(flagged / len(others), 4) if others else None,
        }

    @staticmethod
    def _count(
        source: str, called: Mapping[str, bool], truth: Mapping[str, bool | None]
    ) -> VerdictScore:
        """Count one source's verdicts against the answer key.

        Args:
            source: The model, or "rules".
            called: Whether it called each decided suspect an anomaly, by station ID.
            truth: Whether BIXI newly flagged each suspect, or None if unknown, by station ID.

        Returns:
            The counts, with unknown suspects counted apart by verdict.
        """
        pairs = [(called[s], truth[s]) for s in called if truth[s] is not None]
        unknown = [called[s] for s in called if truth[s] is None]
        return VerdictScore(
            source=source,
            decided=len(called),
            unknown_called=sum(1 for c in unknown if c),
            unknown_cleared=sum(1 for c in unknown if not c),
            true_positives=sum(1 for c, t in pairs if c and t),
            false_positives=sum(1 for c, t in pairs if c and not t),
            false_negatives=sum(1 for c, t in pairs if not c and t),
            true_negatives=sum(1 for c, t in pairs if not c and not t),
        )
