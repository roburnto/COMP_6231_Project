"""Tests for effective_ownership."""

import pytest

from bixi_dispatch_board.services.ring_ownership import effective_ownership

QUARTER = 2**62


def test_four_nodes_with_three_replicas_own_three_quarters_each() -> None:
    """With even tokens and RF 3, each of four nodes holds 75%, as nodetool status shows."""
    tokens = [-2 * QUARTER, -QUARTER, 0, QUARTER]
    nodes = ["a", "b", "c", "d"]
    replicas = [{nodes[(i + k) % 4] for k in range(3)} for i in range(4)]

    ownership = effective_ownership(tokens, replicas)

    assert ownership == pytest.approx({"a": 0.75, "b": 0.75, "c": 0.75, "d": 0.75})
    assert sum(ownership.values()) == pytest.approx(3.0)


def test_uneven_ranges_wrap_around_the_ring() -> None:
    """The first token's range runs from the last token, through the end of the ring."""
    ownership = effective_ownership([0, QUARTER], [{"a"}, {"b"}])

    assert ownership == pytest.approx({"a": 0.75, "b": 0.25})


def test_a_single_token_owns_the_whole_ring() -> None:
    """One token covers the full ring rather than an empty range."""
    assert effective_ownership([5], [{"a"}]) == pytest.approx({"a": 1.0})
