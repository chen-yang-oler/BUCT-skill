#!/usr/bin/env python3
"""Inspect case output contracts and validate generated result JSON and artifact files."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import sys


def read(path):
    """Parse a UTF-8 JSON document (tolerating an optional BOM)."""
    return json.loads(path.read_text(encoding="utf-8-sig"))


def names(value):
    """Extract required field names from a list or dict schema specification."""
    if isinstance(value, list):
        return [
            entry if isinstance(entry, str) else entry.get("name") or entry.get("field")
            for entry in value if isinstance(entry, (str, dict))
        ]
    if isinstance(value, dict):
        return [
            field_key for field_key, entry in value.items()
            if not isinstance(entry, dict) or entry.get("required", True)
        ]
    return []


def required_fields(contract):
    """Collect deduplicated top-level or nested contract field names."""
    if isinstance(contract, list):
        collected_fields = names(value=contract)
    elif isinstance(contract, dict):
        if isinstance(contract.get("required"), list):
            collected_fields = names(value=contract["required"])
        else:
            collected_fields = []
            for schema_key in ("required_fields", "required_keys", "required_top_level_fields", "required_json_keys", "fields"):
                collected_fields.extend(names(value=contract.get(schema_key)))
            for schema_key in ("result_json", "result.json", "schema", "json_schema"):
                if schema_key in contract:
                    collected_fields.extend(required_fields(contract=contract[schema_key]))
    else:
        collected_fields = []
    return list(dict.fromkeys(
        candidate_name for candidate_name in collected_fields
        if isinstance(candidate_name, str) and re.fullmatch(r"[\w.-]+", candidate_name)
    ))


def inventory(root):
    """List regular, non-symlink files under root with their POSIX paths and byte sizes."""
    return [
        {"path": file_path.relative_to(root).as_posix(), "bytes": file_path.stat().st_size}
        for file_path in sorted(root.rglob("*"))
        if file_path.is_file() and not file_path.is_symlink()
    ]


def safe_artifact(root, relative):
    """Confirm relative stays within root as a safe non-empty regular file."""
    posix_path = PurePosixPath(relative)
    if posix_path.is_absolute() or ".." in posix_path.parts or "\\" in relative or ":" in relative:
        return False
    resolved_file = (root / relative).resolve()
    return resolved_file.is_relative_to(root.resolve()) and resolved_file.is_file() and resolved_file.stat().st_size > 0


def build_arg_parser():
    """Construct the CLI argument parser for case contract inspection and verification."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("--result", type=Path)
    parser.add_argument("--require", action="append", default=[])
    parser.add_argument("--artifact", action="append", default=[])
    return parser


def main():
    """CLI entry point for inspecting contracts or checking final deliverables."""
    parsed_args = build_arg_parser().parse_args()

    case_payload = read(path=parsed_args.case)
    contract_spec = case_payload.get("output_contract")
    expected_fields = list(dict.fromkeys([*required_fields(contract=contract_spec), *parsed_args.require]))
    if parsed_args.result is None:
        print(json.dumps({
            "case_id": case_payload.get("case_id", case_payload.get("id")),
            "required_fields": expected_fields,
            "output_contract": contract_spec,
            "case_keys": list(case_payload),
            "files": inventory(root=parsed_args.case.parent),
        }, ensure_ascii=False, indent=2))
        return 0

    result_payload = read(path=parsed_args.result)
    if not isinstance(result_payload, dict):
        raise ValueError("result must be a JSON object")

    validation_errors = []
    expected_case_id = case_payload.get("case_id", case_payload.get("id"))
    if "case_id" not in result_payload or (expected_case_id is not None and result_payload["case_id"] != expected_case_id):
        validation_errors.append("case_id missing or differs from the supplied case")

    # Verify each expected contract field exists directly or along a dotted key path.
    for field_name in expected_fields:
        if field_name in result_payload:
            continue
        cursor = result_payload
        for segment in field_name.split("."):
            if not isinstance(cursor, dict) or segment not in cursor:
                validation_errors.append(f"missing field: {field_name}")
                break
            cursor = cursor[segment]

    for artifact_path in parsed_args.artifact:
        if not safe_artifact(root=parsed_args.result.parent, relative=artifact_path):
            validation_errors.append(f"artifact missing, empty, or unsafe: {artifact_path}")

    print(json.dumps({"ok": not validation_errors, "errors": validation_errors}, ensure_ascii=False, indent=2))
    return 2 if validation_errors else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, AttributeError) as error:
        print(f"case gate: {error}", file=sys.stderr)
        sys.exit(2)
