"""Share of the token ring each node holds a replica of."""

from collections.abc import Collection, Sequence

_RING_SIZE = 2**64


def effective_ownership(
    tokens: Sequence[int], replicas: Sequence[Collection[str]]
) -> dict[str, float]:
    """Compute each node's effective ownership, as nodetool status reports it.

    Each ring token ends the range that starts after the previous token, wrapping around, and
    that range is stored on the token's replicas. A node's ownership is the share of the ring
    covered by ranges it holds a copy of, so the shares add up to the replication factor.

    Args:
        tokens: The ring's Murmur3 tokens, sorted.
        replicas: Addresses of the replicas of each token's range, in the same order.

    Returns:
        Ownership from 0 to 1 per address.
    """
    ownership: dict[str, float] = {}
    for index, token in enumerate(tokens):
        previous = tokens[index - 1]
        width = (token - previous) % _RING_SIZE or _RING_SIZE
        for address in replicas[index]:
            ownership[address] = ownership.get(address, 0.0) + width / _RING_SIZE
    return ownership
