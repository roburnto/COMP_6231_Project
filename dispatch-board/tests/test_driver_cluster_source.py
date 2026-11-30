"""Tests for DriverClusterSource with fake driver metadata."""

from datetime import date
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from bixi_dispatch_board.adapters.driver_cluster_source import DriverClusterSource

HALF = 2**63


class Token(NamedTuple):
    """A ring token, hashable like the driver's.

    Attributes:
        value: The token's value.
    """

    value: int


def _host(address: str, up: bool | None) -> SimpleNamespace:
    """Build a driver host.

    Args:
        address: Its address.
        up: Its state.

    Returns:
        The host.
    """
    return SimpleNamespace(address=address, datacenter="dc1", rack="rack1", is_up=up)


class FakeTokenMap:
    """A two-token ring where each token's range is stored on both hosts.

    Attributes:
        ring: Sorted tokens.
        token_to_host_owner: Owner of each token.
        token_class: Turns a routing key into a token.
    """

    def __init__(self, a: SimpleNamespace, b: SimpleNamespace) -> None:
        """Build the ring.

        Args:
            a: Owner of the first token.
            b: Owner of the second token.
        """
        first, second = Token(-HALF // 2), Token(HALF // 2)
        self.ring = [first, second]
        self.token_to_host_owner = {first: a, second: b}
        self._hosts = [a, b]
        self.token_class = SimpleNamespace(from_key=lambda key: Token(42))

    def get_replicas(self, keyspace: str, token: Any) -> list[SimpleNamespace]:
        """Return both hosts for the first token's range, and only b for the second.

        Args:
            keyspace: Keyspace name.
            token: A ring token.

        Returns:
            The replicas.
        """
        return self._hosts if token == self.ring[0] else [self._hosts[1]]


def _source(token_map: Any, hosts: list[SimpleNamespace]) -> tuple[DriverClusterSource, list]:
    """Build a source over fake metadata.

    Args:
        token_map: The ring, or None.
        hosts: Every known host.

    Returns:
        The source and the list of (keyspace, routing key) replica lookups.
    """
    lookups: list[tuple[str, Any]] = []

    def get_replicas(keyspace: str, key: Any) -> list[SimpleNamespace]:
        lookups.append((keyspace, key))
        return hosts[:1]

    metadata = SimpleNamespace(
        token_map=token_map, all_hosts=lambda: hosts, get_replicas=get_replicas
    )
    prepared = SimpleNamespace(bind=lambda values: SimpleNamespace(routing_key=("key", *values)))
    session = SimpleNamespace(
        cluster=SimpleNamespace(metadata=metadata), prepare=lambda q: prepared
    )
    return DriverClusterSource(session, "bixi"), lookups


def test_hosts_have_state_tokens_and_effective_ownership() -> None:
    """Each host shows its state, its tokens and the share of the ring it holds a copy of."""
    a, b = _host("10.0.0.2", True), _host("10.0.0.1", False)
    source, _ = _source(FakeTokenMap(a, b), [a, b])

    hosts = source.hosts()

    assert [(h.address, h.up, h.tokens) for h in hosts] == [
        ("10.0.0.1", False, 1),
        ("10.0.0.2", True, 1),
    ]
    assert hosts[0].ownership == pytest.approx(1.0)
    assert hosts[1].ownership == pytest.approx(0.5)


def test_hosts_without_a_ring_have_no_ownership() -> None:
    """Before the driver knows the ring, hosts are still listed."""
    source, _ = _source(None, [_host("10.0.0.1", None)])

    [host] = source.hosts()

    assert (host.up, host.tokens, host.ownership) == (None, 0, None)


def test_replicas_use_the_station_day_routing_key() -> None:
    """A station-day's replicas come from its partition key, as nodetool getendpoints does."""
    a = _host("10.0.0.1", True)
    token_map = FakeTokenMap(a, a)
    source, lookups = _source(token_map, [a])

    replicas = source.replicas("42", date(2026, 11, 13))

    assert lookups == [("bixi", ("key", "42", date(2026, 11, 13)))]
    assert replicas.to_dict() == {
        "station_id": "42",
        "day": "2026-11-13",
        "token": "42",
        "replicas": ["10.0.0.1"],
    }
