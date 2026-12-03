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
    a list of required names, and no names beyond the properties. A property may also be a
    bounded array of such values, or a nested object following the same rules.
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
        self._check_object("arguments", arguments, schema)
        return dict(arguments)

    @classmethod
    def _check_object(cls, name: str, value: Mapping[str, Any], schema: Mapping[str, Any]) -> None:
        """Check an object against its schema's properties and required names.

        Args:
            name: Where the object sits, for the message.
            value: The object.
            schema: The object's schema.

        Raises:
            ValueError: If a name is missing or unexpected, or a value breaks its rule.
        """
        properties = schema.get("properties", {})
        missing = [key for key in schema.get("required", []) if key not in value]
        if missing:
            prefix = "" if name == "arguments" else f"{name}: "
            raise ValueError(f"{prefix}missing required arguments: {', '.join(missing)}")
        extra = [key for key in value if key not in properties]
        if extra:
            prefix = "" if name == "arguments" else f"{name}: "
            raise ValueError(f"{prefix}unexpected arguments: {', '.join(extra)}")
        for key, item in value.items():
            label = key if name == "arguments" else f"{name}.{key}"
            cls._check(label, item, properties[key])

    @classmethod
    def _check(cls, name: str, value: Any, rule: Mapping[str, Any]) -> None:
        """Check one value against its schema.

        Args:
            name: Argument name, with its path inside lists and objects.
            value: Argument value.
            rule: The value's schema.

        Raises:
            ValueError: If the value breaks the rule.
        """
        if rule["type"] == "array":
            if not isinstance(value, list):
                raise ValueError(f"{name} must be an array")
            if "minItems" in rule and len(value) < rule["minItems"]:
                raise ValueError(f"{name} must have at least {rule['minItems']} items")
            if "maxItems" in rule and len(value) > rule["maxItems"]:
                raise ValueError(f"{name} must have at most {rule['maxItems']} items")
            for index, item in enumerate(value):
                cls._check(f"{name}[{index}]", item, rule["items"])
            return
        if rule["type"] == "object":
            if not isinstance(value, Mapping):
                raise ValueError(f"{name} must be an object")
            cls._check_object(name, value, rule)
            return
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
        if "maxLength" in rule and len(value) > rule["maxLength"]:
            raise ValueError(f"{name} must be at most {rule['maxLength']} characters")
