"""A model the anomaly agent may use, local or hosted."""

from dataclasses import dataclass

LOCAL = "local"
HOSTED = "hosted"
KINDS = (LOCAL, HOSTED)
OLLAMA_API = "ollama"
OPENAI_API = "openai"


@dataclass(frozen=True)
class ModelOffer:
    """Where a model is reached and how to talk to it.

    Attributes:
        kind: "local" for a model announced by a node, or "hosted" for a provider's API.
        source: The node offering it, or the provider's host name.
        api: "ollama" for Ollama's own API, or "openai" for an OpenAI-compatible one.
        url: Base URL of the API.
        model: Name of the model at that API.
    """

    kind: str
    source: str
    api: str
    url: str
    model: str

    @property
    def label(self) -> str:
        """Name of the model and where it runs, as stored with each verdict."""
        return f"{self.model} {'on' if self.kind == LOCAL else 'via'} {self.source}"
