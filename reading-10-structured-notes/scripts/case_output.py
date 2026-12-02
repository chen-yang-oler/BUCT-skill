"""Build or check a case result from the actual output files. No network or model service."""
import argparse
import itertools
import json
import math
from pathlib import Path
import re
import tempfile


def read(path):
    """Read UTF-8 (with optional BOM) JSON from path."""
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    """Atomically write JSON value to path via a sibling temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
        temp_path = Path(handle.name)
    temp_path.replace(path)


def pointer(value, path):
    """Resolve an RFC 6901 JSON Pointer against value."""
    if path and not path.startswith("/"):
        raise ValueError("Expected a JSON pointer: " + path)
    for raw_key in path.split("/")[1:]:
        decoded_key = raw_key.replace("~1", "/").replace("~0", "~")
        value = value[int(decoded_key)] if isinstance(value, list) and decoded_key.isdecimal() else value[decoded_key]
    return value


def file_in(root, name):
    """Verify name resolves to a non-empty file strictly inside root."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Expected a nonempty output file path")
    rel_path = Path(name)
    resolved_path = (root / rel_path).resolve()
    if rel_path.is_absolute() or root not in resolved_path.parents or not resolved_path.is_file() or resolved_path.stat().st_size == 0:
        raise ValueError("Result refers to a missing, empty or external file: " + name)
    return resolved_path


def bind(spec, root):
    """Recursively expand $json, $text, and $artifact bindings relative to root."""
    if isinstance(spec, list):
        return [bind(spec=item, root=root) for item in spec]
    if not isinstance(spec, dict):
        return spec
    if len(spec) == 1 and (directive := next(iter(spec))) in {"$json", "$text", "$artifact"}:
        target_spec = spec[directive]
        if directive == "$json":
            rel_file, _, json_ptr = target_spec.partition("#")
            return pointer(value=read(path=file_in(root=root, name=rel_file)), path=json_ptr)
        resolved_file = file_in(root=root, name=target_spec)
        return resolved_file.read_text(encoding="utf-8-sig") if directive == "$text" else resolved_file.relative_to(root).as_posix()
    return {key: bind(spec=val, root=root) for key, val in spec.items()}


TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "null": type(None),
}


def normalize(contract):
    """Normalize shorthand output_contract specifications into a JSON Schema dictionary."""
    if isinstance(contract, list):
        return descriptors(fields=contract)
    if not isinstance(contract, dict):
        return {}
    if any(key in contract for key in ("properties", "$ref", "allOf", "anyOf", "oneOf", "additionalProperties")):
        return contract
    for container_key in ("fields", "required_fields"):
        if container_key in contract and isinstance(contract[container_key], (list, dict)):
            normalized_schema = descriptors(fields=contract[container_key])
            if isinstance(contract.get("required"), list):
                normalized_schema["required"] = contract["required"]
            return normalized_schema
    if "type" in contract or isinstance(contract.get("required"), list) or "$schema" in contract:
        return contract
    return (
        descriptors(fields=contract)
        if contract and not set(contract) & {"description", "example", "artifacts", "instructions", "format"}
        else {}
    )


def descriptors(fields):
    """Convert field lists or mappings into an object JSON Schema."""
    properties = {}
    required = []
    if isinstance(fields, dict):
        field_entries = [(field_key, field_val) for field_key, field_val in fields.items()]
    else:
        field_entries = [
            (entry if isinstance(entry, str) else entry.get("name") or entry.get("field") or entry.get("key"), entry)
            for entry in fields
            if isinstance(entry, (dict, str))
        ]
    for field_name, field_spec in field_entries:
        if not isinstance(field_name, str) or not field_name:
            continue
        if isinstance(field_spec, dict):
            prop_schema = {
                key: val
                for key, val in field_spec.items()
                if key not in {"name", "field", "key"} and (key != "required" or isinstance(val, list))
            }
            if "fields" in prop_schema or "required_fields" in prop_schema:
                prop_schema = normalize(contract=prop_schema)
            properties[field_name] = prop_schema
        else:
            properties[field_name] = {"type": field_spec} if isinstance(field_spec, str) and field_spec in TYPES else {}
        if not isinstance(field_spec, dict) or field_spec.get("required") is not False:
            required.append(field_name)
    return {"type": "object", "properties": properties, "required": required}


def equal(a, b):
    """Compare JSON values with strict bool vs int distinction."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equal(a=left, b=right) for left, right in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equal(a=a[key], b=b[key]) for key in a)
    return a == b


def typed(x, name):
    """Check whether JSON value x matches JSON Schema primitive type name."""
    if name == "integer":
        return type(x) is int or type(x) is float and math.isfinite(x) and x.is_integer()
    if name == "number":
        return type(x) in {int, float} and (type(x) is int or math.isfinite(x))
    return name in TYPES and isinstance(x, TYPES[name])


def portable_check(value, rule, root, place="$", depth=0):
    """Offline fallback JSON Schema validator supporting refs, combinators, conditionals, and bounds."""
    if rule is False:
        return [place + ": value is prohibited"]
    if not isinstance(rule, dict) or depth > 70:
        return [place + ": nesting exceeds local validator"] if depth > 70 else []
    validation_errors = []

    def check_sub(sub_val, sub_rule, where=place):
        return portable_check(value=sub_val, rule=sub_rule, root=root, place=where, depth=depth + 1)

    if "$ref" in rule:
        ref_uri = rule["$ref"]
        if isinstance(ref_uri, str) and ref_uri.startswith("#"):
            validation_errors += check_sub(sub_val=value, sub_rule=pointer(value=root, path=ref_uri[1:]))
        else:
            validation_errors.append(place + ": external schema reference unavailable offline")
    expected_type = rule.get("type")
    if expected_type and not any(typed(x=value, name=type_name) for type_name in ([expected_type] if isinstance(expected_type, str) else expected_type)):
        return validation_errors + [place + ": expected " + str(expected_type)]
    if "enum" in rule and not any(equal(a=value, b=candidate) for candidate in rule["enum"]):
        validation_errors.append(place + ": value is outside enum")
    if "const" in rule and not equal(a=value, b=rule["const"]):
        validation_errors.append(place + ": value differs from const")
    for group_key in ("allOf", "anyOf", "oneOf"):
        if group_key in rule:
            matched_count = sum(not check_sub(sub_val=value, sub_rule=sub_rule) for sub_rule in rule[group_key])
            if (
                (group_key == "allOf" and matched_count != len(rule[group_key]))
                or (group_key == "anyOf" and not matched_count)
                or (group_key == "oneOf" and matched_count != 1)
            ):
                validation_errors.append(place + ": incompatible " + group_key)
    if "not" in rule and not check_sub(sub_val=value, sub_rule=rule["not"]):
        validation_errors.append(place + ": matched a prohibited schema")
    if "if" in rule:
        branch_key = "then" if not check_sub(sub_val=value, sub_rule=rule["if"]) else "else"
        validation_errors += check_sub(sub_val=value, sub_rule=rule.get(branch_key, {}))
    if isinstance(value, dict):
        properties = rule.get("properties", {})
        validation_errors.extend(place + ": missing " + req_key for req_key in rule.get("required", []) if req_key not in value)
        for prop_key, prop_val in value.items():
            matched_schemas = [
                pat_schema for pat_regex, pat_schema in rule.get("patternProperties", {}).items() if re.search(pat_regex, prop_key)
            ]
            if prop_key in properties:
                matched_schemas.append(properties[prop_key])
            for sub_schema in matched_schemas or [rule.get("additionalProperties", True)]:
                validation_errors += check_sub(sub_val=prop_val, sub_rule=sub_schema, where=place + "/" + prop_key)
    if isinstance(value, list):
        if rule.get("uniqueItems") and any(equal(a=left, b=right) for left, right in itertools.combinations(value, 2)):
            validation_errors.append(place + ": duplicate items")
        prefix_schemas = rule.get("prefixItems", [])
        for idx, item_val in enumerate(value):
            item_schema = prefix_schemas[idx] if idx < len(prefix_schemas) else rule.get("items", {})
            validation_errors += check_sub(sub_val=item_val, sub_rule=item_schema, where=place + "/" + str(idx))
    if isinstance(value, str) and "pattern" in rule and not re.search(rule["pattern"], value):
        validation_errors.append(place + ": pattern mismatch")
    if typed(x=value, name="number"):
        bound_ops = [
            ("minimum", lambda a, b: a < b),
            ("maximum", lambda a, b: a > b),
            ("exclusiveMinimum", lambda a, b: a <= b),
            ("exclusiveMaximum", lambda a, b: a >= b),
        ]
        for bound_key, comparator in bound_ops:
            if bound_key in rule and comparator(value, rule[bound_key]):
                validation_errors.append(place + ": fails " + bound_key)
    for target_type, min_key, max_key in [(str, "minLength", "maxLength"), (list, "minItems", "maxItems"), (dict, "minProperties", "maxProperties")]:
        if isinstance(value, target_type) and (len(value) < rule.get(min_key, 0) or len(value) > rule.get(max_key, float("inf"))):
            validation_errors.append(place + ": size outside declared bounds")
    return validation_errors


def selected_paths(value, parts):
    """Traverse JSON segments with wildcard '*' support to yield referenced path values."""
    if not parts:
        yield value
        return
    current_part, *remaining_parts = parts
    if current_part == "*":
        if not isinstance(value, (list, dict)):
            raise ValueError("Artifact wildcard requires an array or object")
        for child_val in (value.values() if isinstance(value, dict) else value):
            yield from selected_paths(value=child_val, parts=remaining_parts)
    else:
        yield from selected_paths(value=pointer(value=value, path="/" + current_part), parts=remaining_parts)


def inspect(case, result, root, path_fields=()):
    """Validate result against case_id, output_contract, and referenced artifact files inside root."""
    errors = []
    if not isinstance(result, dict) or "case_id" not in case or not equal(a=result.get("case_id"), b=case["case_id"]):
        errors.append("case_id missing or differs from the original case")
    schema = normalize(contract=case.get("output_contract", {}))
    engine = "local constraints"
    try:
        from jsonschema.validators import validator_for
        from referencing import Registry
    except ImportError:
        errors += portable_check(value=result, rule=schema, root=schema)
    else:
        validator_cls = validator_for(schema)
        validator_cls.check_schema(schema)
        errors.extend(f"{err.json_path}: {err.message}" for err in validator_cls(schema, registry=Registry()).iter_errors(result))
        engine = "JSON Schema"
    inferred_path_fields = []
    if isinstance(result, dict):
        for list_key in ("deliverables", "artifacts"):
            rows = result.get(list_key)
            if isinstance(rows, list):
                inferred_path_fields.extend(
                    f"/{list_key}/{idx}/path"
                    for idx, row in enumerate(rows)
                    if isinstance(row, dict) and isinstance(row.get("path"), str)
                )
    for field_pointer in dict.fromkeys([*path_fields, *inferred_path_fields]):
        try:
            if not field_pointer.startswith("/"):
                raise ValueError("Use a JSON pointer for an artifact field")
            for artifact_name in selected_paths(value=result, parts=field_pointer[1:].split("/")):
                file_in(root=root, name=artifact_name)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            errors.append(field_pointer + ": " + str(exc))
    return dict(
        passed=not errors,
        engine=engine,
        case_id=case.get("case_id"),
        errors=errors,
        manual_review="Check original prose requirements, scientific support and actual document rendering.",
    )


def build_arg_parser():
    """Construct the CLI argument parser for case result assembly and verification."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--map", type=Path, help="Optional field map using $text, $json or $artifact; direct values are also allowed.")
    parser.add_argument("--path-field", action="append", default=[], help="Check a file path in the result, e.g. /artifacts/*/path")
    parser.add_argument("--report", type=Path)
    return parser


def main():
    """CLI entrypoint for binding fields and inspecting a result against case output_contract."""
    cli_parser = build_arg_parser()
    parsed_args = cli_parser.parse_args()
    output_root = parsed_args.result.parent.resolve()
    try:
        case_doc = read(path=parsed_args.case)
        if parsed_args.map:
            result_doc = bind(spec=read(path=parsed_args.map), root=output_root)
            if "case_id" in result_doc and not equal(a=result_doc["case_id"], b=case_doc["case_id"]):
                raise ValueError("Field map contains a conflicting case_id")
            result_doc["case_id"] = case_doc["case_id"]
        else:
            result_doc = read(path=parsed_args.result)
        report = inspect(case=case_doc, result=result_doc, root=output_root, path_fields=parsed_args.path_field)
        if parsed_args.map and report["passed"]:
            write(path=parsed_args.result, value=result_doc)
    except Exception as exc:
        report = dict(passed=False, errors=[str(exc)])
    if parsed_args.report:
        write(path=parsed_args.report, value=report)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
