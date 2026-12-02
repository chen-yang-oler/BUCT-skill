#!/usr/bin/env python3
"""Zero-dependency recursive Harbor output_contract & case_id verifier (V2)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

JSON_TYPES: dict[str, Any] = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "null": type(None),
}

SCHEMA_META_KEYS = {
    "type",
    "description",
    "required",
    "properties",
    "items",
    "enum",
    "oneOf",
    "anyOf",
    "allOf",
    "$ref",
    "$schema",
    "title",
    "format",
    "additionalProperties",
    "required_fields",
    "result_json_fields",
    "fields",
    "result_json",
    "schema",
    "example",
    "examples",
    "notes",
}

REVIEW_ONLY_KEYWORDS = (
    "oneOf",
    "anyOf",
    "allOf",
    "$ref",
    "pattern",
    "minimum",
    "maximum",
    "minLength",
    "minItems",
)


def _check_node(spec: Any, val: Any, path: str, errors: list[str], review: list[str]) -> None:
    """Recursively validate a JSON value node against a subset of JSON Schema rules."""
    if not isinstance(spec, dict):
        review.append(f"{path}: free-form contract directive requires Agent review")
        return

    expected_type = spec.get("type")
    if isinstance(expected_type, str) and expected_type in JSON_TYPES:
        matches_type = isinstance(val, JSON_TYPES[expected_type])
        # Guard against Python's bool subclassing int/number.
        if expected_type in ("integer", "number") and isinstance(val, bool):
            matches_type = False
        if not matches_type:
            errors.append(f"{path}: expected JSON type '{expected_type}', got {type(val).__name__}")
            return

    if isinstance(spec.get("enum"), list) and val not in spec["enum"]:
        errors.append(f"{path}: value {val!r} not in allowed enum {spec['enum']}")

    for keyword in REVIEW_ONLY_KEYWORDS:
        if keyword in spec:
            review.append(f"{path}: verify constraint '{keyword}' against original task.md/case.json")

    if isinstance(val, list) and isinstance(spec.get("items"), dict):
        for item_index, item_value in enumerate(val):
            _check_node(
                spec=spec["items"],
                val=item_value,
                path=f"{path}[{item_index}]",
                errors=errors,
                review=review,
            )

    if isinstance(val, dict):
        required_keys = spec.get("required")
        if isinstance(required_keys, list):
            for required_key in required_keys:
                if isinstance(required_key, str) and required_key not in val:
                    errors.append(f"{path}: missing required key '{required_key}'")
        properties_map = spec.get("properties")
        if isinstance(properties_map, dict):
            for property_key, property_schema in properties_map.items():
                if property_key in val and isinstance(property_schema, dict):
                    _check_node(
                        spec=property_schema,
                        val=val[property_key],
                        path=f"{path}.{property_key}",
                        errors=errors,
                        review=review,
                    )


def verify_contract(case_doc: dict[str, Any], result_doc: Any) -> dict[str, Any]:
    """Validate result.json case_id fidelity and output_contract fields against case.json."""
    errors: list[str] = []
    review: list[str] = []

    if not isinstance(result_doc, dict):
        return {"passed": False, "errors": ["result.json root must be a JSON object"], "review": []}

    if "case_id" not in case_doc or "case_id" not in result_doc:
        errors.append("Both case.json and result.json must contain 'case_id'")
    elif result_doc["case_id"] != case_doc["case_id"] or type(result_doc["case_id"]) is not type(case_doc["case_id"]):
        errors.append(
            f"case_id exact value/type mismatch: expected {case_doc['case_id']!r} ({type(case_doc['case_id']).__name__}), "
            f"got {result_doc['case_id']!r} ({type(result_doc['case_id']).__name__})"
        )

    output_contract = case_doc.get("output_contract")
    if isinstance(output_contract, dict):
        # Support contracts nested under `result_json` or `schema` as well as flat objects.
        if isinstance(output_contract.get("result_json"), dict):
            effective_schema = output_contract["result_json"]
        elif isinstance(output_contract.get("schema"), dict):
            effective_schema = output_contract["schema"]
        else:
            effective_schema = output_contract

        _check_node(spec=effective_schema, val=result_doc, path="result", errors=errors, review=review)

        schema_layers = [output_contract] + ([effective_schema] if effective_schema is not output_contract else [])
        for schema_layer in schema_layers:
            for field_key in ("required_fields", "result_json_fields", "fields"):
                field_spec = schema_layer.get(field_key)
                collected_names: list[str] = []
                if isinstance(field_spec, dict):
                    collected_names = list(field_spec.keys())
                elif isinstance(field_spec, list):
                    for entry in field_spec:
                        if isinstance(entry, str):
                            collected_names.append(entry)
                        elif isinstance(entry, dict) and entry.get("name") and entry.get("required", True):
                            collected_names.append(str(entry["name"]))
                for field_name in collected_names:
                    if field_name not in result_doc:
                        errors.append(f"result: missing contract field '{field_name}'")
            if schema_layer and not (set(schema_layer.keys()) & SCHEMA_META_KEYS):
                for extra_key in sorted(set(schema_layer.keys()) - set(result_doc.keys())):
                    review.append(f"plain contract key absent from result: '{extra_key}'")
    elif isinstance(output_contract, list):
        for entry in output_contract:
            if isinstance(entry, str) and entry.isidentifier():
                if entry not in result_doc:
                    errors.append(f"result: missing contract field '{entry}'")
            else:
                review.append(f"non-identifier contract entry requires manual check: {str(entry)[:100]}")
    else:
        review.append("No structured output_contract object found; verify task.md manually")

    # Deduplicate while preserving insertion order.
    errors = list(dict.fromkeys(errors))
    review = list(dict.fromkeys(review))
    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "review_count": len(review),
        "errors": errors,
        "review": review,
    }


def run_self_test() -> int:
    """Execute built-in positive and negative contract verification tests."""
    sample_case = {
        "case_id": "demo-v2",
        "output_contract": {
            "type": "object",
            "required": ["case_id", "status", "items"],
            "properties": {
                "status": {"type": "string", "enum": ["completed", "partial", "unverifiable", "refused"]},
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["id"],
                        "properties": {"id": {"type": "string"}},
                    },
                },
            },
        },
    }
    sample_valid = {"case_id": "demo-v2", "status": "completed", "items": [{"id": "x1"}]}
    valid_report = verify_contract(case_doc=sample_case, result_doc=sample_valid)
    assert valid_report["passed"], f"Expected pass, got {valid_report}"

    sample_invalid = {"case_id": 123, "status": "bogus", "items": [{}]}
    invalid_report = verify_contract(case_doc=sample_case, result_doc=sample_invalid)
    assert not invalid_report["passed"] and invalid_report["error_count"] >= 3, (
        f"Expected >=3 errors, got {invalid_report}"
    )
    print("verify_contract.py self-test PASSED")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for Harbor contract verification."""
    parser = argparse.ArgumentParser(
        description="Verify /app/output/result.json against /input/case.json output_contract."
    )
    parser.add_argument("case", nargs="?", help="Path to /input/case.json")
    parser.add_argument("result", nargs="?", help="Path to /app/output/result.json")
    parser.add_argument("--self-test", action="store_true", help="Run built-in unit self-test")
    return parser


def main() -> int:
    """CLI entrypoint for Harbor contract verification and self-tests."""
    parser = build_arg_parser()
    parsed_args = parser.parse_args()

    if parsed_args.self_test:
        return run_self_test()
    if not parsed_args.case or not parsed_args.result:
        parser.error("Provide <case.json> <result.json> or --self-test")

    try:
        case_doc = json.loads(Path(parsed_args.case).read_text(encoding="utf-8-sig"))
        result_doc = json.loads(Path(parsed_args.result).read_text(encoding="utf-8-sig"))
        verification_report = verify_contract(case_doc=case_doc, result_doc=result_doc)
    except Exception as exc:
        verification_report = {
            "passed": False,
            "error_count": 1,
            "review_count": 0,
            "errors": [str(exc)],
            "review": [],
        }

    print(json.dumps(verification_report, ensure_ascii=False, indent=2))
    return 0 if verification_report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
