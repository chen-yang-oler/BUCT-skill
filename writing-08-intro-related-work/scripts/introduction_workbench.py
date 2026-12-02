#!/usr/bin/env python3
"""Validate and render an evidence-backed introduction, related work, gap, and contribution package."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
from typing import Any

import audit_evidence

SECTIONS = ("background", "related_work", "research_gap", "contributions")


def load(path: Path) -> Any:
    """Load a UTF-8 JSON file while ignoring an optional UTF-8 BOM."""
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump(path: Path, value: Any) -> None:
    """Serialize value as formatted UTF-8 JSON with a trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fields(case: dict) -> list[str]:
    """Extract required top-level output field names from the case contract."""
    contract_spec = case.get("output_contract", {})
    if isinstance(contract_spec, list):
        return [entry for entry in contract_spec if isinstance(entry, str)]
    if not isinstance(contract_spec, dict):
        return []
    if isinstance(contract_spec.get("required_fields"), list):
        return contract_spec["required_fields"]
    if isinstance(contract_spec.get("properties"), dict):
        return list(contract_spec["properties"])
    return [field_name for field_name in contract_spec if field_name not in {"description", "artifacts", "files", "schema"}]


def schemas(case: dict) -> dict:
    """Return property schema mappings defined inside output_contract."""
    contract_spec = case.get("output_contract", {})
    if isinstance(contract_spec, dict) and isinstance(contract_spec.get("properties"), dict):
        return contract_spec.get("properties", {})
    return {}


def empty(key: str, schema: dict) -> Any:
    """Return a type-appropriate initial placeholder for an unfilled contract field."""
    schema_type = schema.get("type") if isinstance(schema, dict) else None
    if isinstance(schema_type, list):
        schema_type = next((candidate for candidate in schema_type if candidate != "null"), None)
    if schema_type == "array" or key in {"evidence_map", "change_log", "preserved_facts"}:
        return []
    if schema_type == "object":
        return {}
    if schema_type in {"number", "integer"}:
        return 0
    if schema_type == "boolean":
        return False
    return ""


def fit(case: dict, key: str, value: Any) -> Any:
    """Coerce value lightly when the contract schema expects a different container type."""
    target_type = schemas(case=case).get(key, {}).get("type")
    if isinstance(target_type, list):
        target_type = next((candidate for candidate in target_type if candidate != "null"), None)
    if target_type == "string" and not isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if target_type == "object" and isinstance(value, list):
        return {"items": value}
    if target_type == "array" and not isinstance(value, list):
        return [value]
    return value


def contract_errors(case: dict, result: dict) -> list[str]:
    """Validate required contract keys and check JSON value types against schemas."""
    validation_errors = []
    python_types = {
        "array": list,
        "object": dict,
        "string": str,
        "boolean": bool,
        "integer": int,
        "number": (int, float),
    }
    schema_map = schemas(case=case)
    for field_name in fields(case=case):
        if field_name not in result or result[field_name] is None:
            validation_errors.append(f"missing/null contract field: {field_name}")
            continue
        declared_type = schema_map.get(field_name, {}).get("type")
        type_options = declared_type if isinstance(declared_type, list) else [declared_type]
        if declared_type and not any(
            type_name == "null" and result[field_name] is None
            or type_name in python_types
            and isinstance(result[field_name], python_types[type_name])
            and not (type_name in {"integer", "number"} and isinstance(result[field_name], bool))
            for type_name in type_options
        ):
            validation_errors.append(f"wrong contract type for {field_name}: expected {declared_type}")
    return validation_errors


def inventory(root: Path) -> list[dict]:
    """Scan all regular files under root and record size and SHA-256 digests."""
    file_entries = []
    for file_path in sorted(candidate for candidate in root.rglob("*") if candidate.is_file()):
        raw_bytes = file_path.read_bytes()
        file_entries.append({
            "path": file_path.relative_to(root).as_posix(),
            "bytes": len(raw_bytes),
            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        })
    return file_entries


def scaffold(case: dict, root: Path) -> dict:
    """Create an initial partial result payload preserving contract keys and file inventory."""
    schema_map = schemas(case=case)
    payload = {
        field_name: empty(key=field_name, schema=schema_map.get(field_name, {}))
        for field_name in fields(case=case)
    }
    payload.update({
        "case_id": case.get("case_id") or case.get("id", ""),
        "status": "partial",
        "uncertainties": [{"kind": "work_in_progress", "detail": "Early result scaffold."}],
        "sources": inventory(root=root),
        "change_records": [{"action": "scaffold"}],
    })
    return payload


def audit(data: dict, root: Path) -> dict:
    """Audit draft sections, source evidence bindings, gap dependencies, and matrix links."""
    audit_errors, audit_warnings = [], []
    for section_name in SECTIONS:
        if not str(data.get(section_name, "")).strip():
            audit_errors.append(f"missing complete section: {section_name}")

    evidence_list = data.get("evidence", [])
    claim_list = data.get("claims", [])
    evidence_map = {str(entry.get("id")): entry for entry in evidence_list if entry.get("id")}
    claim_map = {str(claim.get("id")): claim for claim in claim_list if claim.get("id")}

    # Delegate base evidence-excerpt and item-level validation to audit_evidence.
    normalized_ledger = {
        "evidence": [
            {
                "id": entry.get("id"),
                "source": entry.get("source"),
                "locator": entry.get("locator"),
                "excerpt": entry.get("excerpt"),
                "text_path": entry.get("text_path") or (
                    entry.get("source")
                    if isinstance(entry.get("source"), str) and (root / entry["source"]).is_file()
                    else None
                ),
            }
            for entry in evidence_list
        ],
        "items": [
            {
                "id": claim.get("id"),
                "statement": claim.get("statement", ""),
                "status": claim.get("status", "supported"),
                "evidence_ids": claim.get("evidence_ids", []),
                "depends_on": claim.get("depends_on", []),
                "reason": claim.get("reason"),
            }
            for claim in claim_list
        ],
    }
    ledger_report = audit_evidence.audit(data=normalized_ledger, root=root)
    audit_errors.extend(ledger_report["errors"])

    known_claim_ids = set(claim_map)
    covered_sections = {str(claim.get("section")) for claim in claim_list if claim.get("statement")}
    for section_name in SECTIONS:
        if section_name not in covered_sections:
            audit_errors.append(f"section lacks claim-evidence mapping: {section_name}")

    cited_sections = {"background", "related_work", "research_gap"}
    for claim_entry in claim_list:
        section_name = claim_entry.get("section")
        claim_label = claim_entry.get("id", "?")
        if section_name not in SECTIONS:
            audit_errors.append(f"{claim_label}: section must be one of {', '.join(SECTIONS)}")
        if section_name in cited_sections and not claim_entry.get("evidence_ids"):
            audit_errors.append(f"{claim_label}: external claim lacks evidence")
        if section_name == "research_gap" and not claim_entry.get("depends_on"):
            audit_errors.append(f"{claim_label}: research gap needs comparison dependencies")
        if section_name == "research_gap" and not claim_entry.get("scope"):
            audit_errors.append(f"{claim_label}: research gap needs an explicit scope")
        if section_name == "research_gap":
            invalid_deps = [
                dep_id for dep_id in claim_entry.get("depends_on", [])
                if claim_map.get(str(dep_id), {}).get("section") != "related_work"
            ]
            if invalid_deps:
                audit_errors.append(f"{claim_label}: gap dependencies must be related-work claims: {invalid_deps}")
        if section_name == "contributions":
            if claim_entry.get("work_status") not in {"completed", "planned"}:
                audit_errors.append(f"{claim_label}: contribution needs completed/planned work_status")
            if not claim_entry.get("evidence_ids"):
                audit_errors.append(f"{claim_label}: contribution needs manuscript evidence")
            elif not any(
                evidence_map.get(str(ev_id), {}).get("source_kind") in {"manuscript", "author_material"}
                for ev_id in claim_entry.get("evidence_ids", [])
            ):
                audit_errors.append(f"{claim_label}: contribution evidence must be marked manuscript/author_material")

    for matrix_row in data.get("comparison_matrix", []):
        row_label = matrix_row.get("id", "?")
        if not matrix_row.get("id") or not matrix_row.get("route") or not matrix_row.get("object") or not matrix_row.get("evidence_ids"):
            audit_errors.append("each comparison row needs id, route, object and evidence_ids")
        if not matrix_row.get("conditions"):
            audit_warnings.append(f"{row_label}: comparison conditions not explicit")
        for ref_id in matrix_row.get("claim_ids", []):
            if str(ref_id) not in known_claim_ids:
                audit_errors.append(f"comparison {row_label} references unknown claim {ref_id}")

    if not data.get("comparison_matrix"):
        audit_warnings.append("related-work comparison matrix is empty")

    matrix_claim_ids = {
        str(ref_id)
        for matrix_row in data.get("comparison_matrix", [])
        for ref_id in matrix_row.get("claim_ids", [])
    }
    for claim_entry in claim_list:
        if claim_entry.get("section") == "research_gap":
            unlinked_deps = [
                str(dep_id) for dep_id in claim_entry.get("depends_on", [])
                if str(dep_id) not in matrix_claim_ids
            ]
            if unlinked_deps:
                audit_errors.append(f"{claim_entry.get('id', '?')}: gap dependencies absent from comparison matrix: {unlinked_deps}")

    declared_sources = {str(entry.get("source")) for entry in evidence_list if entry.get("source")}
    cited_sources = {
        str(src_id)
        for claim_entry in claim_list
        for src_id in claim_entry.get("source_ids", [])
    }
    omitted_sources = sorted(declared_sources - cited_sources)
    if omitted_sources:
        audit_warnings.append(f"sources not represented by claims: {', '.join(omitted_sources)}")

    return {
        "ok": not audit_errors,
        "errors": list(dict.fromkeys(audit_errors)),
        "warnings": list(dict.fromkeys(audit_warnings)),
        "ledger": ledger_report,
        "counts": {
            "claims": len(claim_list),
            "evidence": len(evidence_list),
            "comparison_rows": len(data.get("comparison_matrix", [])),
        },
    }


def render(data: dict) -> str:
    """Render the four introduction subsections into a standalone Markdown document."""
    section_headings = {
        "background": "Research background",
        "related_work": "Related work",
        "research_gap": "Research gap",
        "contributions": "Contributions",
    }
    md_lines = [f"# {data.get('title', 'Introduction and related work')}", ""]
    for section_key in SECTIONS:
        md_lines += [f"## {section_headings[section_key]}", "", str(data.get(section_key, "")).strip(), ""]
    return "\n".join(md_lines).rstrip() + "\n"


def comparison_tsv(rows: list[dict]) -> str:
    """Format related-work comparison entries as an LF-delimited TSV table."""
    tsv_columns = ["id", "group", "route", "object", "conditions", "result", "limitation", "evidence_ids"]
    tsv_buffer = io.StringIO(newline="")
    tsv_writer = csv.DictWriter(
        tsv_buffer,
        fieldnames=tsv_columns,
        delimiter="\t",
        extrasaction="ignore",
        lineterminator="\n",
    )
    tsv_writer.writeheader()
    for raw_row in rows:
        formatted_row = dict(raw_row)
        for col_name in ("conditions", "evidence_ids"):
            if isinstance(formatted_row.get(col_name), list):
                formatted_row[col_name] = "; ".join(map(str, formatted_row[col_name]))
            elif isinstance(formatted_row.get(col_name), dict):
                formatted_row[col_name] = json.dumps(formatted_row[col_name], ensure_ascii=False, sort_keys=True)
        tsv_writer.writerow(formatted_row)
    return tsv_buffer.getvalue()


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for scaffold and finalize subcommands."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    scaffold_parser = subparsers.add_parser("scaffold")
    scaffold_parser.add_argument("case", type=Path)
    scaffold_parser.add_argument("--input-root", type=Path, default=Path("/input"))
    scaffold_parser.add_argument("--out", type=Path, default=Path("/app/output/result.json"))

    finalize_parser = subparsers.add_parser("finalize")
    finalize_parser.add_argument("case", type=Path)
    finalize_parser.add_argument("draft", type=Path)
    finalize_parser.add_argument("--input-root", type=Path, default=Path("/input"))
    finalize_parser.add_argument("--output-root", type=Path, default=Path("/app/output"))
    return parser


def main() -> int:
    """Parse CLI arguments and run scaffold or finalize workflows."""
    parsed_args = build_arg_parser().parse_args()

    case_doc = load(path=parsed_args.case)
    if parsed_args.command == "scaffold":
        dump(path=parsed_args.out, value=scaffold(case=case_doc, root=parsed_args.input_root))
        return 0

    parsed_args.output_root.mkdir(parents=True, exist_ok=True)
    result_doc = scaffold(case=case_doc, root=parsed_args.input_root)
    dump(path=parsed_args.output_root / "result.json", value=result_doc)

    draft_doc = load(path=parsed_args.draft)
    audit_report = audit(data=draft_doc, root=parsed_args.input_root)
    rendered_md = render(data=draft_doc)
    (parsed_args.output_root / "introduction.md").write_text(rendered_md, encoding="utf-8")
    (parsed_args.output_root / "comparison-matrix.tsv").write_text(
        comparison_tsv(rows=draft_doc.get("comparison_matrix", [])),
        encoding="utf-8",
    )
    dump(
        path=parsed_args.output_root / "claim-evidence-map.json",
        value={"claims": draft_doc.get("claims", []), "evidence": draft_doc.get("evidence", [])},
    )
    dump(path=parsed_args.output_root / "intro-audit.json", value=audit_report)

    resolved_evidence_map = []
    evidence_lookup = {entry.get("id"): entry for entry in draft_doc.get("evidence", [])}
    for claim_item in draft_doc.get("claims", []):
        resolved_evidence_map.append({
            **claim_item,
            "evidence": [evidence_lookup.get(ev_id) for ev_id in claim_item.get("evidence_ids", [])],
        })

    preserved_facts_list = [
        {
            "id": entry.get("id"),
            "source": entry.get("source"),
            "locator": entry.get("locator"),
            "excerpt": entry.get("excerpt"),
        }
        for entry in draft_doc.get("evidence", [])
    ]
    default_change_log = [
        {"action": "compose", "sections": list(SECTIONS)},
        {"action": "evidence_audit", **audit_report["counts"]},
    ]
    result_doc.update({
        "status": "success" if audit_report["ok"] and not audit_report["warnings"] else "partial",
        "deliverable": fit(case=case_doc, key="deliverable", value=rendered_md),
        "evidence_map": fit(case=case_doc, key="evidence_map", value=resolved_evidence_map),
        "change_log": fit(case=case_doc, key="change_log", value=draft_doc.get("change_log", default_change_log)),
        "preserved_facts": fit(case=case_doc, key="preserved_facts", value=preserved_facts_list),
        "uncertainties": (
            [{"kind": "validation", "detail": detail} for detail in audit_report["errors"]]
            + [{"kind": "review", "detail": detail} for detail in audit_report["warnings"]]
        ),
        "change_records": [
            {"action": "compose", "artifact": "introduction.md"},
            {"action": "validate_gap_contribution", **audit_report["counts"]},
        ],
    })
    contract_issues = contract_errors(case=case_doc, result=result_doc)
    if contract_issues:
        audit_report["errors"].extend(contract_issues)
        audit_report["ok"] = False
        result_doc["status"] = "partial"
        result_doc["uncertainties"].extend({"kind": "contract", "detail": detail} for detail in contract_issues)
    dump(path=parsed_args.output_root / "result.json", value=result_doc)
    print(json.dumps({"status": result_doc["status"], **audit_report}, ensure_ascii=False, indent=2))
    return 0 if audit_report["ok"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"introduction workbench: {error}", file=sys.stderr)
        raise SystemExit(2)
