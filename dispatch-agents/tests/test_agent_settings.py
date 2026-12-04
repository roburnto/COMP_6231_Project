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


def test_hosted_model_defaults_to_the_chosen_one_and_its_key_is_never_shown() -> None:
    """The comparison's pick is the default model, and the key stays out of the text form."""
    plain = AgentSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a"})
    hosted = AgentSettings.from_env(
        {
            "CASSANDRA_CONTACT_POINTS": "a",
            "HOSTED_LLM_MODEL": "some/model",
            "HOSTED_LLM_API_KEY": "secret-value",
            "LLM_ORDER": "local, hosted",
        }
    )

    assert plain.hosted_llm_model == "google/gemini-3.5-flash-lite"
    assert plain.hosted_llm_api_key is None and plain.llm_order == ("hosted", "local")
    assert hosted.hosted_llm_url == "https://openrouter.ai/api/v1"
    assert hosted.llm_order == ("local", "hosted")
    assert "secret-value" not in repr(hosted)


@pytest.mark.parametrize("order", ["local,local", "cloud", ""])
def test_model_order_must_name_known_kinds_once(order: str) -> None:
    """An unknown or repeated kind of model is refused."""
    with pytest.raises(ValueError, match="LLM_ORDER"):
        AgentSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a", "LLM_ORDER": order})


def test_plan_reviews_are_on_unless_turned_off() -> None:
    """PLAN_REVIEW defaults to on, and false turns it off."""
    assert AgentSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a"}).plan_review
    off = AgentSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a", "PLAN_REVIEW": "false"})
    assert not off.plan_review


def test_ai_guardrails_have_defaults_and_reject_bad_numbers() -> None:
    """The guardrails work with no settings, and a cap must be a positive number."""
    plain = AgentSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a"})
    capped = AgentSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a", "AI_COST_CAP_USD": "0.25"})

    assert (plain.ai_timeout_seconds, plain.ai_cost_cap_usd) == (15, 1.0)
    assert capped.ai_cost_cap_usd == 0.25
    for bad in ("0", "-1", "lots"):
        with pytest.raises(ValueError, match="AI_COST_CAP_USD"):
            AgentSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a", "AI_COST_CAP_USD": bad})


def test_truck_loans_default_to_model_and_must_name_a_mode() -> None:
    """AGENT_TRUCK_LOANS defaults to model, takes rules or off, and refuses anything else."""
    env = {"CASSANDRA_CONTACT_POINTS": "a"}

    assert AgentSettings.from_env(env).truck_loans == "model"
    assert AgentSettings.from_env(env | {"AGENT_TRUCK_LOANS": " Off "}).truck_loans == "off"
    with pytest.raises(ValueError, match="AGENT_TRUCK_LOANS"):
        AgentSettings.from_env(env | {"AGENT_TRUCK_LOANS": "yes"})


def test_bid_advice_defaults_to_model_with_half_held_back_by_rule() -> None:
    """AGENT_BID_ADVICE defaults to model, and the hold-back share is a percentage."""
    env = {"CASSANDRA_CONTACT_POINTS": "a"}

    plain = AgentSettings.from_env(env)
    assert (plain.bid_advice, plain.bid_hold_back_percent, plain.bid_advice_minutes) == (
        "model",
        50,
        10,
    )
    tuned = AgentSettings.from_env(
        env | {"AGENT_BID_ADVICE": "Rules", "AGENT_BID_HOLD_BACK_PERCENT": "0"}
    )
    assert (tuned.bid_advice, tuned.bid_hold_back_percent) == ("rules", 0)
    with pytest.raises(ValueError, match="AGENT_BID_ADVICE"):
        AgentSettings.from_env(env | {"AGENT_BID_ADVICE": "yes"})
    for bad in ("101", "-1", "half"):
        with pytest.raises(ValueError, match="AGENT_BID_HOLD_BACK_PERCENT"):
            AgentSettings.from_env(env | {"AGENT_BID_HOLD_BACK_PERCENT": bad})


def test_zone_alerts_and_chained_routes_are_on_unless_turned_off() -> None:
    """What was evaluated runs live by default: zone anomalies on, three moves per truck."""
    env = {"CASSANDRA_CONTACT_POINTS": "a"}
    settings = AgentSettings.from_env(env)
    assert settings.zone_alerts
    assert settings.moves_per_truck == 3
    off = AgentSettings.from_env(
        env | {"AGENT_ZONE_ALERTS": " False ", "AGENT_MOVES_PER_TRUCK": "1"}
    )
    assert not off.zone_alerts
    assert off.moves_per_truck == 1
