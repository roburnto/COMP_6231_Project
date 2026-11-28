"""One node as it is advertised in node_registry."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class NodeRecord:
    """A live node, the roles running on it and what it offers.

    Attributes:
        node_id: ID of the node.
        roles: Roles whose process announced itself within its TTL.
        capabilities: What the node offers others, such as "llm_url" for a local model.
        seen_at: UTC time of the node's last announcement.
    """

    node_id: str
    roles: frozenset[str]
    capabilities: Mapping[str, str] = field(default_factory=dict)
    seen_at: datetime | None = None
