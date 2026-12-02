#!/usr/bin/env python3
"""result.json 结构与 output_contract 完备性校验（stdlib only）。

用法：
  python3 check_contract.py --result result.json [--case case.json] [--json-out report.json]

- --result：最终 /app/output/result.json。
- --case（可选）：/input/case.json，读取 output_contract 逐项断言字段在 result.json 顶层存在并按类型填值。
- 结构校验（总是执行）：
  1) bilingual_segments 每段必填 seg_id/location/page/kind/source/translation；
  2) bilingual_segments 无重复 seg_id；
  3) uncertainty/evidence/protected_entities 的 seg_id 引用指向存在的段（悬空仅 warning）；
  4) status=success 时必须 all_hard_checks_pass=true 且 segment_completeness.exact=true 且无 fail 关系项。
- 退出码：0=通过（含仅 warning）；1=契约或结构错误；2=参数/解析错误。
"""
import argparse
import json
import sys


def load_json(path):
    """Read UTF-8 JSON content from disk."""
    with open(path, "r", encoding="utf-8-sig") as stream:
        return json.load(stream)


def type_matches(value, hint):
    """Check whether value satisfies a declared output_contract type hint."""
    normalized_hint = (hint or "").strip().lower()
    if not normalized_hint or normalized_hint in ("any", "*"):
        return True
    if normalized_hint in ("string", "str", "text"):
        return isinstance(value, str)
    if normalized_hint in ("number", "float", "double"):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if normalized_hint in ("integer", "int"):
        return isinstance(value, int) and not isinstance(value, bool)
    if normalized_hint in ("boolean", "bool"):
        return isinstance(value, bool)
    if normalized_hint in ("array", "list"):
        return isinstance(value, list)
    if normalized_hint in ("object", "dict", "map"):
        return isinstance(value, dict)
    if normalized_hint == "null":
        return value is None
    # 复合类型提示（array<...> / object<...>）只断言容器类型
    if normalized_hint.startswith("array"):
        return isinstance(value, list)
    if normalized_hint.startswith("object"):
        return isinstance(value, dict)
    return True


def extract_contract_fields(contract):
    """返回 (fields, type_hints)，兼容多种 output_contract 形态。"""
    fields = []
    type_hints = {}
    if contract is None:
        return fields, type_hints
    if isinstance(contract, list):
        for entry in contract:
            if isinstance(entry, str):
                fields.append(entry)
            elif isinstance(entry, dict):
                for field_name, field_hint in entry.items():
                    fields.append(field_name)
                    type_hints[field_name] = field_hint
        return fields, type_hints
    if isinstance(contract, dict):
        if "required_fields" in contract and isinstance(contract["required_fields"], list):
            for entry in contract["required_fields"]:
                if isinstance(entry, str):
                    fields.append(entry)
                elif isinstance(entry, dict):
                    for field_name, field_hint in entry.items():
                        fields.append(field_name)
                        type_hints[field_name] = field_hint
            extra_fields = contract.get("fields")
            if isinstance(extra_fields, dict):
                for field_name, field_hint in extra_fields.items():
                    if field_name not in fields:
                        fields.append(field_name)
                    type_hints[field_name] = field_hint
            return fields, type_hints
        if "fields" in contract and isinstance(contract["fields"], dict):
            for field_name, field_hint in contract["fields"].items():
                fields.append(field_name)
                type_hints[field_name] = field_hint
            return fields, type_hints
        for field_name, field_hint in contract.items():
            fields.append(field_name)
            type_hints[field_name] = field_hint
        return fields, type_hints
    return fields, type_hints


def build_arg_parser():
    """Construct the CLI argument parser for contract and structure validation."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", required=True)
    parser.add_argument("--case", default=None)
    parser.add_argument("--json-out", default=None)
    return parser


def main():
    """CLI entrypoint to validate result.json schema structure and output_contract fields."""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    arg_parser = build_arg_parser()
    parsed_args = arg_parser.parse_args()

    try:
        result_doc = load_json(path=parsed_args.result)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 无法读取 result.json: {exc}", file=sys.stderr)
        return 2

    if not isinstance(result_doc, dict):
        print("ERROR: result.json 必须是对象", file=sys.stderr)
        return 2

    report = {
        "contract_checked": False,
        "required_fields": [],
        "contract_missing": [],
        "contract_type_errors": [],
        "structural_errors": [],
        "warnings": [],
        "passed": True,
    }

    # --- output_contract 完备性 ---
    if parsed_args.case:
        try:
            case_doc = load_json(path=parsed_args.case)
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR: 无法读取 case.json: {exc}", file=sys.stderr)
            return 2
        contract_spec = case_doc.get("output_contract") if isinstance(case_doc, dict) else None
        fields, type_hints = extract_contract_fields(contract=contract_spec)
        report["contract_checked"] = True
        report["required_fields"] = fields
        for field_name in fields:
            if field_name not in result_doc:
                report["contract_missing"].append(field_name)
                continue
            if field_name in type_hints and not type_matches(value=result_doc[field_name], hint=type_hints[field_name]):
                report["contract_type_errors"].append(
                    {
                        "field": field_name,
                        "expected": type_hints[field_name],
                        "actual": type(result_doc[field_name]).__name__,
                    }
                )

    # --- 结构校验 ---
    core_fields = (
        "case_id",
        "scope",
        "source_language",
        "target_language",
        "status",
        "summary",
        "bilingual_segments",
        "verification",
    )
    for field_name in core_fields:
        if field_name not in result_doc:
            report["structural_errors"].append({"code": "missing_core_field", "field": field_name})

    segment_rows = result_doc.get("bilingual_segments", [])
    seen_seg_ids = []
    if not isinstance(segment_rows, list):
        report["structural_errors"].append({"code": "bilingual_segments_not_array"})
    else:
        for idx, seg_entry in enumerate(segment_rows):
            if not isinstance(seg_entry, dict):
                report["structural_errors"].append({"code": "segment_not_object", "index": idx})
                continue
            for field_name in ("seg_id", "location", "page", "kind", "source", "translation"):
                field_val = seg_entry.get(field_name)
                if field_val is None or (isinstance(field_val, str) and not field_val.strip()):
                    report["structural_errors"].append(
                        {
                            "code": "segment_missing_field",
                            "seg_id": seg_entry.get("seg_id", ""),
                            "field": field_name,
                            "index": idx,
                        }
                    )
            seg_id_str = str(seg_entry.get("seg_id", ""))
            if seg_id_str in seen_seg_ids:
                report["structural_errors"].append({"code": "duplicate_seg_id", "seg_id": seg_id_str})
            seen_seg_ids.append(seg_id_str)

    valid_seg_id_set = set(seen_seg_ids)

    # seg_id 引用校验（悬空仅 warning，不阻断）
    for ref_key in ("uncertainty", "evidence", "protected_entities"):
        ref_entries = result_doc.get(ref_key, [])
        if not isinstance(ref_entries, list):
            continue
        for ref_entry in ref_entries:
            if isinstance(ref_entry, dict) and ref_entry.get("seg_id"):
                seg_id_str = str(ref_entry["seg_id"])
                if seg_id_str and seg_id_str not in valid_seg_id_set:
                    report["warnings"].append(
                        {
                            "code": "dangling_seg_id",
                            "field": ref_key,
                            "seg_id": seg_id_str,
                        }
                    )

    # status=success 一致性
    overall_status = result_doc.get("status", "")
    verification_obj = result_doc.get("verification")
    if isinstance(verification_obj, dict):
        all_hard_pass = verification_obj.get("all_hard_checks_pass")
        seg_comp = verification_obj.get("segment_completeness")
        is_exact = seg_comp.get("exact") if isinstance(seg_comp, dict) else None
        rel_checklist = verification_obj.get("relation_checklist", [])
        has_fail = any(
            isinstance(rel_item, dict) and rel_item.get("result") == "fail"
            for rel_item in rel_checklist
        )
        if overall_status == "success":
            if all_hard_pass is not True or is_exact is not True or has_fail:
                report["structural_errors"].append(
                    {
                        "code": "success_status_inconsistent",
                        "all_hard_checks_pass": all_hard_pass,
                        "segment_completeness_exact": is_exact,
                        "has_fail_relation": has_fail,
                    }
                )

    has_errors = bool(
        report["contract_missing"] or report["contract_type_errors"] or report["structural_errors"]
    )
    report["passed"] = not has_errors

    print(f"contract_checked={report['contract_checked']}")
    print(f"contract_missing={len(report['contract_missing'])} {report['contract_missing']}")
    print(f"contract_type_errors={len(report['contract_type_errors'])}")
    print(f"structural_errors={len(report['structural_errors'])}")
    for err_entry in report["structural_errors"][:40]:
        print(f"  - {err_entry}")
    print(f"warnings={len(report['warnings'])}")
    for warn_entry in report["warnings"][:40]:
        print(f"  - {warn_entry}")
    print(f"passed={report['passed']}")

    if parsed_args.json_out:
        with open(parsed_args.json_out, "w", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)

    return 1 if has_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
