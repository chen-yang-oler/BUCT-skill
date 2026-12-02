#!/usr/bin/env python3
"""Initialize early result.json checkpoints and validate parsed PDF deliveries.

Standard library only. Supports:
  - init: inventory PDFs in --input with SHA-256 and write a non-overwriting early partial result.json.
  - check: validate strict JSON, case_id, original output_contract fields (--harness-contract),
           artifact path containment/existence, and physical PDF page bounds against document.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
from typing import Any


PATH_KEYS = {
    "path", "file", "file_path", "artifact_path", "document_path",
    "output_path", "report_path", "parsed_path", "markdown_path", "main_artifact", "preview",
}
PAGE_KEYS = {"pdf_page", "page", "page_number"}


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file via 1 MiB streaming reads."""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def read_strict_json(path: Path) -> Any:
    """Load strict JSON while rejecting duplicate keys and non-finite numeric constants."""
    def _ensure_unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        unique_map: dict[str, Any] = {}
        for k, v in pairs:
            if k in unique_map:
                raise ValueError(f"Duplicate JSON key: {k}")
            unique_map[k] = v
        return unique_map

    def _reject_nonfinite(literal: str) -> Any:
        raise ValueError(f"Non-finite JSON constant: {literal}")

    def _parse_finite_float(literal: str) -> float:
        num = float(literal)
        if not math.isfinite(num):
            raise ValueError(f"Non-finite JSON number: {literal}")
        return num

    with path.open("r", encoding="utf-8-sig") as fh:
        return json.load(
            fh,
            object_pairs_hook=_ensure_unique_keys,
            parse_constant=_reject_nonfinite,
            parse_float=_parse_finite_float,
        )


def write_json_atomic(path: Path, data: Any) -> None:
    """Atomically write formatted UTF-8 JSON through a sibling staging file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staging_path = path.with_name(path.name + ".tmp")
    staging_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(staging_path), str(path))


def extract_schema(contract: Any) -> dict[str, Any]:
    """Normalize supported output_contract representations into an object schema dict."""
    if isinstance(contract, dict) and isinstance(contract.get("schema"), dict):
        return extract_schema(contract=contract["schema"])
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        return contract
    spec_node = contract.get("fields", contract) if isinstance(contract, dict) else contract
    prop_map: dict[str, Any] = {}
    req_keys: list[str] = []
    if isinstance(spec_node, list):
        for entry in spec_node:
            if isinstance(entry, str):
                prop_map[entry] = {}
                req_keys.append(entry)
            elif isinstance(entry, dict) and isinstance(entry.get("name"), str):
                field_key = entry["name"]
                prop_map[field_key] = {k: v for k, v in entry.items() if k not in {"name", "required"}}
                if entry.get("required", True):
                    req_keys.append(field_key)
    elif isinstance(spec_node, dict):
        if isinstance(spec_node.get("required"), list):
            req_keys = list(spec_node["required"])
            prop_map = {field_key: {} for field_key in req_keys}
        else:
            prop_map = dict(spec_node)
            req_keys = list(spec_node.keys())
    return {
        "type": "object",
        "properties": prop_map,
        "required": req_keys,
        "additionalProperties": contract.get("additionalProperties", True) if isinstance(contract, dict) else True,
    }


def placeholder_for_prop(key: str, prop: Any) -> Any:
    """Select a schema-compliant conservative initial placeholder for a declared property."""
    if key == "status":
        enum_vals = prop.get("enum") if isinstance(prop, dict) else None
        if isinstance(enum_vals, list) and enum_vals:
            return next((candidate for candidate in ("partial", "in_progress", "pending") if candidate in enum_vals), None)
        return "partial"
    if not isinstance(prop, dict):
        return None
    raw_type = prop.get("type")
    types_seq = raw_type if isinstance(raw_type, list) else ([raw_type] if isinstance(raw_type, str) else [])
    if "null" in types_seq:
        return None
    if "array" in types_seq:
        return []
    if "object" in types_seq:
        return {}
    if "string" in types_seq:
        if isinstance(prop.get("enum"), list) and prop["enum"]:
            return None
        return ""
    return None


def cmd_init(args: argparse.Namespace) -> int:
    """Inventory source PDFs and emit a non-overwriting initial partial result.json."""
    case_obj = read_strict_json(path=args.case)
    if not isinstance(case_obj, dict):
        raise ValueError("case.json must contain a JSON object")
    case_cid = case_obj.get("case_id", case_obj.get("id"))
    in_root = args.input.expanduser().resolve()
    out_root = args.output.expanduser().resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    pdf_entries = []
    if in_root.is_dir():
        for pdf_item in sorted(in_root.rglob("*")):
            if pdf_item.suffix.lower() == ".pdf" and pdf_item.is_file() and not pdf_item.is_symlink():
                pdf_entries.append({
                    "path": str(pdf_item),
                    "relative_path": pdf_item.relative_to(in_root).as_posix(),
                    "size_bytes": pdf_item.stat().st_size,
                    "sha256": sha256_file(path=pdf_item),
                })

    schema = extract_schema(contract=case_obj.get("output_contract"))
    seed_payload: dict[str, Any] = {}
    if case_cid is not None:
        seed_payload["case_id"] = case_cid
    for prop_key, prop_meta in schema.get("properties", {}).items():
        if prop_key != "case_id":
            seed_payload[prop_key] = placeholder_for_prop(key=prop_key, prop=prop_meta)
    for req_key in schema.get("required", []):
        if req_key not in seed_payload:
            seed_payload[req_key] = "partial" if req_key == "status" else None
    if schema.get("additionalProperties") is not False:
        seed_payload.setdefault("status", "partial")
        seed_payload.setdefault("sources", [{"file_name": Path(entry["path"]).name, "sha256": entry["sha256"]} for entry in pdf_entries])
        seed_payload.setdefault("uncertainty", ["Initial checkpoint created before PDF parsing and visual review."])

    result_file = out_root / "result.json"
    if result_file.exists():
        checkpoint_status = "preserved_existing"
    else:
        write_json_atomic(path=result_file, data=seed_payload)
        checkpoint_status = "created_partial"

    init_report = {
        "case_id": case_cid,
        "pdf_count": len(pdf_entries),
        "pdfs": pdf_entries,
        "contract_fields": list(schema.get("properties", {}).keys()),
        "result_checkpoint": checkpoint_status,
    }
    print(json.dumps(init_report, ensure_ascii=False, indent=2))
    return 0


def walk_check(value: Any, output_dir: Path, valid_pages: set[int] | None, errors: list[str], checked_paths: list[str], checked_pages: list[int], prefix: str = "$") -> None:
    """Recursively verify output artifact containment/existence and 1-based physical page bounds."""
    if isinstance(value, dict):
        for k, v in value.items():
            node_path = f"{prefix}.{k}"
            if k in PATH_KEYS and isinstance(v, str) and v.strip():
                # Input/source references are exempt from output-directory containment checks.
                if not any(tag in node_path.lower() for tag in ("source", "input", "original")):
                    raw_path = Path(v.strip())
                    abs_path = raw_path.resolve() if raw_path.is_absolute() else (output_dir / raw_path).resolve()
                    checked_paths.append(v.strip())
                    try:
                        abs_path.relative_to(output_dir)
                    except ValueError:
                        errors.append(f"{node_path}: artifact path escapes output directory: {v}")
                        continue
                    if not abs_path.exists():
                        errors.append(f"{node_path}: referenced artifact does not exist: {v}")
            elif k in PAGE_KEYS and v is not None:
                if type(v) is not int:
                    errors.append(f"{node_path}: PDF physical page must be an integer")
                    continue
                checked_pages.append(v)
                if v < 1:
                    errors.append(f"{node_path}: PDF physical page must be >= 1, got {v}")
                elif valid_pages is not None and v not in valid_pages:
                    errors.append(f"{node_path}: PDF page {v} is outside parsed document pages {sorted(valid_pages)[:10]}")
            else:
                walk_check(
                    value=v,
                    output_dir=output_dir,
                    valid_pages=valid_pages,
                    errors=errors,
                    checked_paths=checked_paths,
                    checked_pages=checked_pages,
                    prefix=node_path,
                )
    elif isinstance(value, list):
        for idx, elem in enumerate(value):
            walk_check(
                value=elem,
                output_dir=output_dir,
                valid_pages=valid_pages,
                errors=errors,
                checked_paths=checked_paths,
                checked_pages=checked_pages,
                prefix=f"{prefix}[{idx}]",
            )


def cmd_check(args: argparse.Namespace) -> int:
    """Validate result.json against case contract, file containment, and document page bounds."""
    case_obj = read_strict_json(path=args.case)
    result_obj = read_strict_json(path=args.result)
    if not isinstance(case_obj, dict) or not isinstance(result_obj, dict):
        raise ValueError("case.json and result.json must be JSON objects")

    out_root = args.output_dir.expanduser().resolve()
    errors: list[str] = []
    warnings: list[str] = []

    case_cid = case_obj.get("case_id", case_obj.get("id"))
    result_cid = result_obj.get("case_id")
    if case_cid is not None and (type(result_cid) is not type(case_cid) or result_cid != case_cid):
        errors.append(f"case_id mismatch: expected {case_cid!r}, got {result_cid!r}")

    schema = extract_schema(contract=case_obj.get("output_contract"))
    req_keys = list(schema.get("required", []))
    if args.harness_contract:
        # Harness evaluation enforces all declared top-level contract properties alongside required[].
        req_keys = list(dict.fromkeys(req_keys + list(schema.get("properties", {}).keys())))
    missing_keys = [key_name for key_name in req_keys if key_name not in result_obj]
    if missing_keys:
        errors.append(f"Missing required contract fields: {missing_keys}")

    if schema.get("additionalProperties") is False:
        permitted_keys = set(schema.get("properties", {}).keys()) | {"case_id"}
        extra_keys = sorted(set(result_obj.keys()) - permitted_keys)
        if extra_keys:
            errors.append(f"Unexpected fields forbidden by closed contract: {extra_keys}")

    valid_pages: set[int] | None = None
    if args.document:
        doc_index = read_strict_json(path=args.document)
        if not isinstance(doc_index, dict) or not isinstance(doc_index.get("pages"), list) or not doc_index["pages"]:
            raise ValueError("--document must contain a nonempty parsed page list")
        doc_pages = [pg.get("page") for pg in doc_index["pages"] if isinstance(pg, dict)]
        if len(doc_pages) != len(doc_index["pages"]) or any(type(p) is not int or p < 1 for p in doc_pages) or len(set(doc_pages)) != len(doc_pages):
            raise ValueError("parsed page IDs must be distinct positive integers")
        valid_pages = set(doc_pages)
        if args.source_pdf and doc_index.get("source", {}).get("sha256") != sha256_file(path=args.source_pdf):
            errors.append("source PDF SHA-256 differs from the parsed document index")
    elif args.source_pdf:
        raise ValueError("--source-pdf needs --document")

    checked_paths: list[str] = []
    checked_pages: list[int] = []
    walk_check(
        value=result_obj,
        output_dir=out_root,
        valid_pages=valid_pages,
        errors=errors,
        checked_paths=checked_paths,
        checked_pages=checked_pages,
    )

    if not checked_pages and valid_pages is not None:
        warnings.append("No integer pdf_page/page fields found in result.json; verify evidence page anchors manually.")

    audit_report = {
        "schema_version": "1.0",
        "valid": len(errors) == 0,
        "status": "passed" if not errors else "failed",
        "case_id": result_cid,
        "required_fields": req_keys,
        "missing_fields": missing_keys,
        "checked_artifact_count": len(checked_paths),
        "checked_page_count": len(checked_pages),
        "errors": errors,
        "warnings": warnings,
    }
    if args.report:
        report_file = args.report.expanduser().resolve()
        protected_inputs = {p.resolve() for p in (args.case, args.result, args.document, args.source_pdf) if p is not None}
        if report_file in protected_inputs:
            raise ValueError("--report must not overwrite an input")
        write_json_atomic(path=report_file, data=audit_report)
    print(json.dumps(audit_report, ensure_ascii=False, indent=2))
    return 0 if audit_report["valid"] else 1


def build_arg_parser() -> argparse.ArgumentParser:
    """Build the CLI parser for init and check subcommands."""
    cli_parser = argparse.ArgumentParser(description=__doc__)
    subparsers = cli_parser.add_subparsers(dest="command", required=True)

    init_cmd = subparsers.add_parser("init", help="Inventory PDFs and write non-overwriting early partial result.json")
    init_cmd.add_argument("--case", required=True, type=Path)
    init_cmd.add_argument("--input", required=True, type=Path)
    init_cmd.add_argument("--output", required=True, type=Path)
    init_cmd.set_defaults(func=cmd_init)

    check_cmd = subparsers.add_parser("check", help="Validate result.json contract, artifacts, and PDF page bounds")
    check_cmd.add_argument("--case", required=True, type=Path)
    check_cmd.add_argument("--result", required=True, type=Path)
    check_cmd.add_argument("--output-dir", required=True, type=Path)
    check_cmd.add_argument("--document", type=Path, help="Optional parsed document.json to verify physical page bounds")
    check_cmd.add_argument("--source-pdf", type=Path, help="Verify document.json belongs to this original PDF")
    check_cmd.add_argument("--report", type=Path, help="Optional path to save JSON validation report")
    check_cmd.add_argument("--harness-contract", action="store_true", help="Require every declared top-level contract field")
    check_cmd.set_defaults(func=cmd_check)
    return cli_parser


def main(argv: list[str] | None = None) -> int:
    cli_parser = build_arg_parser()
    cli_args = cli_parser.parse_args(argv)
    try:
        return cli_args.func(cli_args)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"validate_result error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
