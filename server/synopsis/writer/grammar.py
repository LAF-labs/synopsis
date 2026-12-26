"""The form of an answer as a llama.cpp grammar without line breaks and indents.

Told only the schema, llama.cpp lets the model lay its JSON out over many lines. Up to two in five tokens of a note
were then blanks, and writing them took as long as writing words. The single blanks after commas and colons stay:
without them a small model copied the talk and repeated itself.
"""

from __future__ import annotations

import json
from typing import Any

_CHAR = r'([^"\\\x7F\x00-\x1F] | "\\" (["\\bfnrt] | "u" [0-9a-fA-F]{4}))'


def _literal(value: Any) -> str:
    """JSON text that stands in the answer as it is."""
    text = json.dumps(value, ensure_ascii=False)
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _times(low: int, high: int | None) -> str:
    return f"{{{low},{'' if high is None else high}}}"


def _rule(schema: dict[str, Any]) -> str:
    if "enum" in schema:
        return "(" + " | ".join(map(_literal, schema["enum"])) + ")"
    kind = schema["type"]
    if kind == "object":
        fields = [f'{_literal(key)} ": " {_rule(value)}' for key, value in schema["properties"].items()]
        return '"{" ' + ' ", " '.join(fields) + ' "}"'
    if kind == "array":
        item, low, high = _rule(schema["items"]), schema.get("minItems", 0), schema.get("maxItems")
        if high == 0:
            return '"[]"'
        some = f'({item}) (", " ({item})){_times(max(0, low - 1), None if high is None else high - 1)}'
        return f'"[" {some} "]"' if low else f'"[" ({some})? "]"'
    if kind == "string":
        return f'"\\"" {_CHAR}{_times(schema.get("minLength", 0), schema.get("maxLength"))} "\\""'
    if kind == "integer":
        if "maximum" in schema:
            return "(" + " | ".join(f'"{n}"' for n in range(schema.get("minimum", 0), schema["maximum"] + 1)) + ")"
        return '("0" | [1-9] [0-9]{0,8})'
    if kind == "boolean":
        return '("true" | "false")'
    raise ValueError(f"No rule for {kind}")


def grammar(schema: dict[str, Any]) -> str:
    """For the schemas of this program: every field is required and comes in the order given."""
    return f"root ::= {_rule(schema)}\n"
