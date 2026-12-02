"""Fixed listen ports for LightGBM's workers, so firewalls between nodes can allow them."""

from collections.abc import Mapping
from typing import Any


def pin_listen_ports(
    network: Mapping[str, Any], rank: int, first_port: int, port_count: int, slot: int
) -> dict[str, Any]:
    """Replace the random ports Ray chose for LightGBM's workers with fixed ones.

    Ray gives each worker a free port, but the tailnet only lets nodes reach each other
    on pinned ports, so the workers could never connect. The workers instead listen in
    the range of port_count ports from first_port. The range is cut into slots, each
    wide enough for the most workers on one address, and a restarted worker group
    moves to the next slot, since a port the failed group held can stay bound for a
    while after it stops.

    Args:
        network: The parameters from ray.train.lightgbm.get_network_params, with
            machines as "address:port" entries in rank order.
        rank: This worker's rank.
        first_port: The first port of the range.
        port_count: Ports in the range.
        slot: The worker group's start number, which picks the slot.

    Returns:
        The parameters with machines and local_listen_port set to the fixed ports.

    Raises:
        ValueError: If more workers share one address than the range has ports.
    """
    entries = [entry.rsplit(":", 1)[0] for entry in str(network["machines"]).split(",")]
    width = max(entries.count(address) for address in entries)
    if width > port_count:
        raise ValueError(f"{width} workers share one address, but only {port_count} ports are set")
    base = first_port + (slot % (port_count // width)) * width
    ports = [base + entries[:index].count(address) for index, address in enumerate(entries)]
    return {
        **network,
        "machines": ",".join(
            f"{address}:{port}" for address, port in zip(entries, ports, strict=True)
        ),
        "local_listen_port": ports[rank],
    }
