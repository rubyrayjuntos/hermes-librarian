"""Run with Python 3 and jsonschema[format] 4.x. No host or database needed."""
import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

root = Path(__file__).parent
schema = json.loads((root / "exchange.schema.json").read_text(encoding="utf-8"))
cases = json.loads((root / "examples.json").read_text(encoding="utf-8"))
Draft202012Validator.check_schema(schema)
formats = FormatChecker()


@formats.checks("date-time", raises=ValueError)
def timestamp(value):
    if not isinstance(value, str):
        return True
    return "T" in value and datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None


validator = Draft202012Validator(schema, format_checker=formats)
for case in cases:
    validator.validate(case)

mutations = [
    (1, "request", "owner", ""),
    (2, "request", "at", "not a timestamp"),
    (2, "response", "ref", "too-early"),
    (3, "response", "ref", ""),
    (5, "request", "owner", "override"),
    (5, "request", "max_items", 0),
    (5, "response", "items", []),
    (6, "response", "items", []),
    (10, "response", "item", cases[9]["response"]["item"]),
    (12, "response", "pending", []),
]
for index, side, key, value in mutations:
    invalid = deepcopy(cases[index])
    invalid[side][key] = value
    if validator.is_valid(invalid):
        raise ValueError(f"unexpectedly accepted {index} {side}.{key}")
print(f"{len(cases)} valid exchanges, {len(mutations)} invalid variants rejected")
