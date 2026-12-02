"""Tests for the fixed LightGBM listen ports."""

import pytest

from bixi_forecasting.jobs.checkpoint_store import CheckpointStore
from bixi_forecasting.services.network_ports import pin_listen_ports


def test_one_worker_per_node_uses_the_first_port() -> None:
    """Workers on different addresses all listen on the first port."""
    network = {
        "num_machines": 3,
        "machines": "100.0.0.1:54889,100.0.0.2:59585,100.0.0.3:41000",
        "local_listen_port": 59585,
    }
    pinned = pin_listen_ports(network, 1, 10030, 2, 0)
    assert pinned["machines"] == "100.0.0.1:10030,100.0.0.2:10030,100.0.0.3:10030"
    assert pinned["local_listen_port"] == 10030
    assert pinned["num_machines"] == 3


def test_a_restarted_group_moves_to_the_next_port() -> None:
    """Each new group start takes the next slot, wrapping round the range."""
    network = {"num_machines": 2, "machines": "10.0.0.1:1,10.0.0.2:2"}
    assert pin_listen_ports(network, 0, 10030, 2, 1)["machines"] == "10.0.0.1:10031,10.0.0.2:10031"
    assert pin_listen_ports(network, 0, 10030, 2, 2)["local_listen_port"] == 10030


def test_workers_sharing_an_address_take_the_next_ports() -> None:
    """A second worker on the same address listens one port higher."""
    network = {"num_machines": 3, "machines": "10.0.0.1:1,10.0.0.2:2,10.0.0.1:3"}
    pinned = pin_listen_ports(network, 2, 10030, 4, 1)
    assert pinned["machines"] == "10.0.0.1:10032,10.0.0.2:10032,10.0.0.1:10033"
    assert pinned["local_listen_port"] == 10033


def test_too_many_workers_on_one_address_fail() -> None:
    """More workers on one address than ports in the range is an error."""
    network = {"num_machines": 3, "machines": "10.0.0.1:1,10.0.0.1:2,10.0.0.1:3"}
    with pytest.raises(ValueError):
        pin_listen_ports(network, 0, 10030, 2, 0)


def test_store_numbers_each_group_once() -> None:
    """Every worker of a group gets the same slot, and the next group the next one."""
    store = CheckpointStore()
    assert store.port_slot("a:1,b:2") == 0
    assert store.port_slot("a:1,b:2") == 0
    assert store.port_slot("a:3,b:4") == 1
    assert store.port_slot("a:3,b:4") == 1
