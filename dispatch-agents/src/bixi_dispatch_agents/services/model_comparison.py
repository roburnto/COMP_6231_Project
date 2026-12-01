"""Running the same suspects through several models, to choose one."""

import logging
from collections.abc import Sequence

from bixi_dispatch_agents.domain.model_result import ModelResult
from bixi_dispatch_agents.domain.sensed_suspects import SensedSuspects
from bixi_dispatch_agents.ports.chat_model import ChatModel
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator

logger = logging.getLogger(__name__)


class ModelComparison:
    """Asks every model about every suspect, with the same tools, and stores nothing."""

    def __init__(
        self, investigator: AnomalyInvestigator, models: Sequence[tuple[str, ChatModel]]
    ) -> None:
        """Initialize the comparison.

        Args:
            investigator: Runs one suspect's tool-use loop on one model.
            models: Each model as its label and client.
        """
        self._investigator = investigator
        self._models = list(models)

    def run(self, sensed: SensedSuspects, limit: int) -> list[ModelResult]:
        """Investigate the first suspects with each model in turn.

        A model that stops answering is not asked about the remaining suspects, so one dead
        model does not slow the whole comparison.

        Args:
            sensed: The suspects and the tools over the state they were found in.
            limit: Most suspects to compare on.

        Returns:
            One result per model, in the order given.
        """
        suspects = sensed.suspects[:limit]
        results = []
        for label, client in self._models:
            result = ModelResult(label)
            for suspect in suspects:
                if result.failed:
                    break
                try:
                    investigation = self._investigator.investigate(
                        suspect, sensed.tools, [(label, client)]
                    )
                # One provider's unexpected fault must not lose the other models' results.
                except Exception:
                    logger.exception("%s failed on %s", label, suspect.station.station_id)
                    result.failed = True
                    break
                result.investigations.append(investigation)
                result.failed = label in investigation.failed_models
            logger.info("%s: %d suspects", label, len(result.investigations))
            results.append(result)
        return results
