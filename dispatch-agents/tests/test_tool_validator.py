"""Tests for ToolValidator against the real tool definitions."""

import pytest

from bixi_dispatch_agents.domain.tool_call import ToolCall
from bixi_dispatch_agents.services.station_tools import DEFINITIONS
from bixi_dispatch_agents.services.tool_validator import ToolValidator

VALIDATOR = ToolValidator(DEFINITIONS)


def test_accepts_valid_arguments_as_object_or_json_string() -> None:
    """Objects and JSON strings both parse, and optional arguments may be left out."""
    assert VALIDATOR.parse(ToolCall("get_status_history", {"station_id": "1", "hours": 6})) == {
        "station_id": "1",
        "hours": 6,
    }
    assert VALIDATOR.parse(ToolCall("get_forecast", '{"station_id": "1"}')) == {"station_id": "1"}
    assert VALIDATOR.parse(ToolCall("get_alerts", None)) == {}


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (ToolCall("drop_table", {}), "unknown tool"),
        (ToolCall("get_forecast", {}), "missing required"),
        (ToolCall("get_forecast", {"station_id": "1", "x": 1}), "unexpected"),
        (ToolCall("get_forecast", {"station_id": 1}), "must be a string"),
        (ToolCall("get_status_history", {"station_id": "1", "hours": 99}), "at most 48"),
        (ToolCall("get_status_history", {"station_id": "1", "hours": True}), "integer"),
        (ToolCall("report_anomaly", {"kind": "fire", "reason": "x"}), "must be one of"),
        (ToolCall("report_anomaly", {"kind": "normal", "reason": ""}), "must not be empty"),
        (ToolCall("get_forecast", "{not json"), "not valid JSON"),
        (ToolCall("get_forecast", ["1"]), "must be an object"),
    ],
)
def test_rejects_invalid_calls_with_a_message(call: ToolCall, message: str) -> None:
    """Each kind of bad call gives an error the model can read."""
    with pytest.raises(ValueError, match=message):
        VALIDATOR.parse(call)
