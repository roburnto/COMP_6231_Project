"""Checking a model's tool call against the tool's JSON schema."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from bixi_dispatch_agents.domain.tool_call import ToolCall

_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
}


class ToolValidator:
    """Checks arguments against the subset of JSON Schema the tools use.

    That subset is an object with typed properties, which may be bounded or enumerated,
    a list of required names, and no names beyond the properties.
    """

    def __init__(self, definitions: Sequence[Mapping[str, Any]]) -> None:
        """Index the tools by name.

        Args:
            definitions: Tool definitions in the chat API's function format.
        """
        self._schemas = {d["function"]["name"]: d["function"]["parameters"] for d in definitions}

    def parse(self, call: ToolCall) -> dict[str, Any]:
        """Return a call's arguments if they match its tool's schema.

        Args:
            call: The call as the model sent it.

        Returns:
            The arguments.

        Raises:
            ValueError: With a message for the model, if the tool is unknown or an argument
                is missing, unexpected, of the wrong type or out of range.
        """
        schema = self._schemas.get(call.name)
        if schema is None:
            raise ValueError(f"unknown tool {call.name!r}, use one of {sorted(self._schemas)}")
        arguments = call.arguments
        # Some models send the arguments as a JSON string rather than an object.
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except ValueError as error:
                raise ValueError("arguments are not valid JSON") from error
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            raise ValueError("arguments must be an object")
        properties = schema.get("properties", {})
        missing = [name for name in schema.get("required", []) if name not in arguments]
        if missing:
            raise ValueError(f"missing required arguments: {', '.join(missing)}")
        extra = [name for name in arguments if name not in properties]
        if extra:
            raise ValueError(f"unexpected arguments: {', '.join(extra)}")
        for name, value in arguments.items():
            self._check(name, value, properties[name])
        return dict(arguments)

    @staticmethod
    def _check(name: str, value: Any, rule: Mapping[str, Any]) -> None:
        """Check one argument against its property schema.

        Args:
            name: Argument name.
            value: Argument value.
            rule: The property's schema.

        Raises:
            ValueError: If the value breaks the rule.
        """
        expected = _TYPES[rule["type"]]
        # bool is a subclass of int, so it must not pass as a number.
        if not isinstance(value, expected) or (
            isinstance(value, bool) and rule["type"] != "boolean"
        ):
            raise ValueError(f"{name} must be a {rule['type']}")
        if "enum" in rule and value not in rule["enum"]:
            raise ValueError(f"{name} must be one of {rule['enum']}")
        if "minimum" in rule and value < rule["minimum"]:
            raise ValueError(f"{name} must be at least {rule['minimum']}")
        if "maximum" in rule and value > rule["maximum"]:
            raise ValueError(f"{name} must be at most {rule['maximum']}")
        if "minLength" in rule and len(value) < rule["minLength"]:
            raise ValueError(f"{name} must not be empty")
