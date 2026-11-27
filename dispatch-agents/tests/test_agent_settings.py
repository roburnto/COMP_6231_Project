"""Tests for AgentSettings."""

from pathlib import Path

import pytest

from bixi_dispatch_agents.settings import AgentSettings


def test_defaults() -> None:
    """Only the contact points are required."""
    settings = AgentSettings.from_env(
        {"CASSANDRA_CONTACT_POINTS": "cassandra-1, cassandra-2", "AGENT_ID": "agent-1"}
    )

    assert settings.contact_points == ("cassandra-1", "cassandra-2")
    assert settings.agent_id == "agent-1"
    assert (settings.cycle_seconds, settings.lease_ttl_seconds) == (10, 30)
    assert settings.results_dir == Path("/results/task-5")
    assert settings.forecast_hour is None
    assert (settings.calls_per_zone, settings.tender_ttl_seconds) == (3, 600)


def test_lease_must_outlast_two_cycles() -> None:
    """A lease that could expire between two renewals is refused."""
    with pytest.raises(ValueError, match="twice"):
        AgentSettings.from_env(
            {
                "CASSANDRA_CONTACT_POINTS": "a",
                "AGENT_CYCLE_SECONDS": "20",
                "AGENT_LEASE_TTL_SECONDS": "30",
            }
        )


def test_tender_must_outlast_its_bid_window() -> None:
    """A tender that could expire before its award is refused."""
    with pytest.raises(ValueError, match="three times"):
        AgentSettings.from_env(
            {
                "CASSANDRA_CONTACT_POINTS": "a",
                "AGENT_CYCLE_SECONDS": "10",
                "AGENT_TENDER_TTL_SECONDS": "25",
            }
        )
