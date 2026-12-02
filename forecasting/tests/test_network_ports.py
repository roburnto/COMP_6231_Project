"""Tests for the fixed LightGBM listen ports."""

from bixi_forecasting.services.network_ports import pin_listen_ports


def test_one_worker_per_node_uses_the_first_port() -> None:
    """Workers on different addresses all listen on the first port."""
    network = {
        "num_machines": 3,
        "machines": "100.0.0.1:54889,100.0.0.2:59585,100.0.0.3:41000",
        "local_listen_port": 59585,
    }
    pinned = pin_listen_ports(network, 1, 10030)
    assert pinned["machines"] == "100.0.0.1:10030,100.0.0.2:10030,100.0.0.3:10030"
    assert pinned["local_listen_port"] == 10030
    assert pinned["num_machines"] == 3


def test_workers_sharing_an_address_take_the_next_ports() -> None:
    """A second worker on the same address listens one port higher."""
    network = {"num_machines": 3, "machines": "10.0.0.1:1,10.0.0.2:2,10.0.0.1:3"}
    pinned = pin_listen_ports(network, 2, 10030)
    assert pinned["machines"] == "10.0.0.1:10030,10.0.0.2:10030,10.0.0.1:10031"
    assert pinned["local_listen_port"] == 10031
