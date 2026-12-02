#!/usr/bin/env python3
"""Small Harbor runtime adapter: inspect actual inputs and finalize result.json.

Stdlib only. It never generates topic content. Missing contract fields remain null
and force a success-like status to partial. Existing real artifacts are linked by
result.artifacts or by an exact field-derived filename.
"""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path


def load_json(path):
    """Read a UTF-8 JSON file (allowing optional BOM) into a Python object."""
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha256(path):
    """Return the lowercase hex SHA-256 digest for the given file path."""
    file_bytes = Path(path).read_bytes()
    return hashlib.sha256(file_bytes).hexdigest()


def contract_fields(contract):
    """Extract declared top-level field names from various output_contract shapes."""
    if contract is None:
        return []
    if isinstance(contract, list):
        return [
            item if isinstance(item, str) else item.get("name")
            for item in contract
            if isinstance(item, str) or isinstance(item, dict) and item.get("name")
        ]
    if not isinstance(contract, dict):
        return []
    for section_key in ("fields", "properties", "outputs"):
        if section_key in contract:
            return contract_fields(contract=contract[section_key])
    for req_key in ("required", "required_fields"):
        if isinstance(contract.get(req_key), list):
            return contract_fields(contract=contract[req_key])
    meta_keys = {"title", "description", "type", "version", "$schema", "additionalProperties"}
    return [field_key for field_key in contract if field_key not in meta_keys]


def inventory(input_dir):
    """Collect relative paths, byte sizes, and SHA-256 hashes under input_dir."""
    source_dir = Path(input_dir)
    entries = []
    if not source_dir.is_dir():
        return entries
    for file_path in sorted(p for p in source_dir.rglob("*") if p.is_file() and not p.is_symlink()):
        try:
            content_bytes = file_path.read_bytes()
        except OSError:
            continue
        entries.append({
            "path": str(file_path),
            "relative_path": file_path.relative_to(source_dir).as_posix(),
            "bytes": len(content_bytes),
            "sha256": hashlib.sha256(content_bytes).hexdigest(),
        })
    return entries


def inspect(case_path, task_path, output_path):
    """Inspect case.json, task.md, and sibling input files, writing context JSON."""
    case_data = load_json(path=case_path)
    task_text = Path(task_path).read_text(encoding="utf-8-sig")
    context_payload = {
        "case": case_data,
        "case_id": str(case_data.get("case_id", case_data.get("id", ""))),
        "task_text": task_text,
        "output_contract_fields": contract_fields(contract=case_data.get("output_contract")),
        "input_files": inventory(input_dir=Path(case_path).parent),
        "case_sha256": sha256(path=case_path),
        "task_sha256": sha256(path=task_path),
        "instruction": "Use actual materials to produce complete task deliverables first; do not treat examples as case answers.",
    }
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(context_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "case_id": context_payload["case_id"],
        "contract_fields": context_payload["output_contract_fields"],
        "input_count": len(context_payload["input_files"]),
    }, ensure_ascii=False))


def artifact_link(result, name, output_dir):
    """Resolve an artifact relative path by result.artifacts lookup or stem match."""
    declared_artifacts = result.get("artifacts")
    if isinstance(declared_artifacts, dict) and name in declared_artifacts:
        artifact_entry = declared_artifacts[name]
        if isinstance(artifact_entry, str):
            return artifact_entry
        if isinstance(artifact_entry, dict):
            for meta_key in ("path", "file", "relative_path"):
                if isinstance(artifact_entry.get(meta_key), str):
                    return artifact_entry[meta_key]
    stem_candidates = [name]
    for suffix in ("_path", "_file", "_output", "_artifact"):
        if name.endswith(suffix):
            stem_candidates.append(name[:-len(suffix)])
    for stem_name in stem_candidates:
        for ext_name in (".md", ".json", ".jsonl", ".txt", ".csv", ".tex", ".bib", ".pdf", ".log"):
            candidate_path = output_dir / (stem_name + ext_name)
            if candidate_path.is_file() and candidate_path.name != "result.json":
                return candidate_path.name
    return None


def finalize(case_path, task_path, output_dir):
    """Bind output artifacts, validate case_id, and report contract completeness."""
    output_root = Path(output_dir)
    case_data = load_json(path=case_path)
    case_identifier = str(case_data.get("case_id", case_data.get("id", "")))
    if not case_identifier:
        raise ValueError("case.json requires case_id or id")
    result_file = output_root / "result.json"
    result_payload = load_json(path=result_file)
    if result_payload.get("case_id") is not None and str(result_payload["case_id"]) != case_identifier:
        raise ValueError("case_id mismatch between result.json and case.json")
    result_payload["case_id"] = case_identifier
    contract_keys = contract_fields(contract=case_data.get("output_contract"))
    missing_fields = []
    for field_name in contract_keys:
        if result_payload.get(field_name) is None:
            linked_val = artifact_link(result=result_payload, name=field_name, output_dir=output_root)
            if linked_val is not None:
                result_payload[field_name] = linked_val
            else:
                result_payload[field_name] = None
                missing_fields.append(field_name)
    output_files = sorted(p for p in output_root.rglob("*") if p.is_file() and not p.is_symlink())
    result_payload["artifacts"] = [
        {"path": out_file.relative_to(output_root).as_posix(), "bytes": out_file.stat().st_size, "sha256": sha256(path=out_file)}
        for out_file in output_files if out_file.name != "result.json"
    ]
    result_payload["output_contract_fields"] = contract_keys
    result_payload["unresolved_contract_fields"] = missing_fields
    result_payload["contract_complete"] = not missing_fields
    result_payload["input_provenance"] = {
        "case_sha256": sha256(path=case_path),
        "task_sha256": sha256(path=task_path),
        "inputs": inventory(input_dir=Path(case_path).parent),
    }
    # Force non-failing statuses to partial whenever official contract fields remain unresolved.
    if missing_fields:
        if str(result_payload.get("status", "")).lower() not in {"fail", "failed", "error"}:
            result_payload["status"] = "partial"
        result_payload["pipeline_status"] = result_payload.get(
            "pipeline_status",
            "topic workflow completed with unresolved official contract fields",
        )
        missing_note = "Unresolved official output_contract fields: " + ", ".join(missing_fields)
        uncertainty_list = result_payload.get("uncertainty")
        if not isinstance(uncertainty_list, list):
            uncertainty_list = [] if uncertainty_list is None else [str(uncertainty_list)]
        if missing_note not in uncertainty_list:
            uncertainty_list.append(missing_note)
        result_payload["uncertainty"] = uncertainty_list
    result_file.write_text(json.dumps(result_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "case_id": case_identifier,
        "contract_complete": not missing_fields,
        "unresolved": missing_fields,
        "artifact_count": len(result_payload["artifacts"]),
    }, ensure_ascii=False))
    return 0 if not missing_fields else 1


def selftest():
    """Run synthetic inspect/finalize checks in an isolated temporary directory."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_root = Path(tmp_dir)
        case_file = tmp_root / "case.json"
        task_file = tmp_root / "task.md"
        case_file.write_text(
            json.dumps({"case_id": "synthetic", "output_contract": ["report_path", "missing_field"]}),
            encoding="utf-8",
        )
        task_file.write_text("synthetic task", encoding="utf-8")
        inspect(case_path=case_file, task_path=task_file, output_path=tmp_root / "context.json")
        assert (tmp_root / "context.json").is_file()
        (tmp_root / "report.md").write_text("synthetic report", encoding="utf-8")
        (tmp_root / "result.json").write_text(json.dumps({"case_id": "synthetic", "status": "passed"}), encoding="utf-8")
        assert finalize(case_path=case_file, task_path=task_file, output_dir=tmp_root) == 1
        res_data = load_json(path=tmp_root / "result.json")
        assert res_data["report_path"] == "report.md"
        assert res_data["missing_field"] is None and res_data["status"] == "partial"
        (tmp_root / "result.json").write_text(json.dumps({"case_id": "wrong"}), encoding="utf-8")
        try:
            finalize(case_path=case_file, task_path=task_file, output_dir=tmp_root)
        except ValueError:
            pass
        else:
            raise AssertionError("case_id mismatch was accepted")
    print("HARBOR CASE SELFTEST PASS: inspect, artifact binding, null/partial, mismatch rejection")


def build_arg_parser():
    """Construct the CLI argument parser for inspect, finalize, and selftest."""
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect")
    inspect_parser.add_argument("--case", required=True)
    inspect_parser.add_argument("--task", required=True)
    inspect_parser.add_argument("--out", required=True)

    finalize_parser = subparsers.add_parser("finalize")
    finalize_parser.add_argument("--case", required=True)
    finalize_parser.add_argument("--task", required=True)
    finalize_parser.add_argument("--output-dir", required=True)

    subparsers.add_parser("selftest")
    return parser


def main():
    """Parse CLI arguments and dispatch inspect, finalize, or selftest."""
    cli_args = build_arg_parser().parse_args()
    if cli_args.command == "inspect":
        inspect(case_path=cli_args.case, task_path=cli_args.task, output_path=cli_args.out)
    elif cli_args.command == "finalize":
        raise SystemExit(finalize(case_path=cli_args.case, task_path=cli_args.task, output_dir=cli_args.output_dir))
    else:
        selftest()


if __name__ == "__main__":
    main()
