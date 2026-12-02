"""Fixed listen ports for LightGBM's workers, so firewalls between nodes can allow them."""

from collections.abc import Mapping
from typing import Any


def pin_listen_ports(network: Mapping[str, Any], rank: int, first_port: int) -> dict[str, Any]:
    """Replace the random ports Ray chose for LightGBM's workers with fixed ones.

    Ray gives each worker a free port, but the tailnet only lets nodes reach each other
    on pinned ports, so the workers could never connect. Each worker instead listens on
    first_port, or the next port up when an earlier worker already uses its address.

    Args:
        network: The parameters from ray.train.lightgbm.get_network_params, with
            machines as "address:port" entries in rank order.
        rank: This worker's rank.
        first_port: The port of the first worker on each address.

    Returns:
        The parameters with machines and local_listen_port set to the fixed ports.
    """
    entries = [entry.rsplit(":", 1)[0] for entry in str(network["machines"]).split(",")]
    ports = [first_port + entries[:index].count(address) for index, address in enumerate(entries)]
    return {
        **network,
        "machines": ",".join(
            f"{address}:{port}" for address, port in zip(entries, ports, strict=True)
        ),
        "local_listen_port": ports[rank],
    }
