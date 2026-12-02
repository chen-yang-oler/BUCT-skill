#!/usr/bin/env python3
"""汇总三个校验报告，生成 result.json 的 verification 字段（stdlib only）。

用法：
  python3 build_verification.py \
    --terms-report work/terms.report.json \
    --segments-report work/segments.report.json \
    --literals-report work/literals.report.json \
    --out work/verification.json

输入分别为 check_terms.py、check_segments.py、check_literals.py 的 --json-out 输出。
`verification.term_consistency` 是术语一致率的唯一权威来源；字面量硬失败明细原样带入
`verification.literal_retention.hard_miss_items` 与 `warnings`，使 result.json 自身可定位
"哪段、哪个字面量"失败，不再依赖 work/ 目录。
退出码：0=全部硬校验通过；1=存在术语不一致/结构错误/缺段重段多余段/字面量硬错误；2=参数或解析错误。
"""
import argparse
import json
import sys

HARD_LITERAL_KINDS = ("figures", "citations", "author_year", "relations")


def load_json(path):
    """Load a UTF-8 JSON object from disk."""
    with open(path, "r", encoding="utf-8-sig") as stream:
        parsed_data = json.load(stream)
    if not isinstance(parsed_data, dict):
        raise ValueError(f"{path} 必须是 JSON 对象")
    return parsed_data


def ratio(numerator, denominator):
    """Return 4-decimal pass ratio, or None when no applicable items exist."""
    if not denominator:
        return None
    return round(numerator / denominator, 4)


def human_label(warn_entry):
    """Format a compact Chinese display label for a soft-check warning."""
    warn_kind = warn_entry.get("kind", "")
    literal_text = warn_entry.get("literal", "")
    if warn_kind == "unit":
        return f"单位 {literal_text}"
    if warn_kind == "superscript_number":
        return f"上标数字 {literal_text}"
    return f"{warn_kind} {literal_text}".strip()


def build_arg_parser():
    """Construct the CLI argument parser for building verification summaries."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--terms-report", required=True)
    parser.add_argument("--segments-report", required=True)
    parser.add_argument("--literals-report", required=True)
    parser.add_argument("--relations-report", default=None)
    parser.add_argument("--out", required=True)
    return parser


def main():
    """CLI entrypoint to aggregate check reports into a verification JSON summary."""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    arg_parser = build_arg_parser()
    parsed_args = arg_parser.parse_args()

    try:
        terms_report = load_json(path=parsed_args.terms_report)
        segments_report = load_json(path=parsed_args.segments_report)
        literals_report = load_json(path=parsed_args.literals_report)
        relations_report = load_json(path=parsed_args.relations_report) if parsed_args.relations_report else None
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    term_entries = terms_report.get("terms", [])
    matched_count = sum(int(term_entry.get("matched", 0)) for term_entry in term_entries)
    assigned_count = sum(int(term_entry.get("assigned", 0)) for term_entry in term_entries)
    term_mismatch = sorted(set(terms_report.get("mismatch_seg_ids", [])))
    term_ambiguous = sorted(set(terms_report.get("ambiguous_seg_ids", [])))
    missing_canonical = list(terms_report.get("missing_canonical", []))
    structural_errors = list(terms_report.get("structural_errors", []))
    term_summary = {
        "matched": matched_count,
        "assigned": assigned_count,
        "rate": ratio(numerator=matched_count, denominator=assigned_count),
        "mismatch_segments": term_mismatch,
        "ambiguous_segments": term_ambiguous,
        "missing_canonical": missing_canonical,
        "structural_errors": structural_errors,
    }

    missing_ids = list(segments_report.get("missing", []))
    extra_ids = list(segments_report.get("extra", []))
    duplicated_ids = list(segments_report.get("duplicated", []))
    duplicated_inventory = list(segments_report.get("duplicated_inventory", []))
    inventory_count = int(
        segments_report.get("inventory_unique_count", segments_report.get("inventory_count", 0))
    )
    result_count = int(
        segments_report.get("result_unique_count", segments_report.get("result_count", 0))
    )
    covered_count = max(0, inventory_count - len(set(missing_ids)))
    is_exact = inventory_count > 0 and not (missing_ids or extra_ids or duplicated_ids or duplicated_inventory)
    segment_summary = {
        "covered": covered_count,
        "inventory": inventory_count,
        "result": result_count,
        "rate": ratio(numerator=covered_count, denominator=inventory_count),
        "exact": is_exact,
        "missing": missing_ids,
        "extra": extra_ids,
        "duplicated": duplicated_ids,
        "duplicated_inventory": duplicated_inventory,
    }

    literal_stats = literals_report.get("stats", {})
    literal_hit = 0
    literal_miss = 0
    for check_kind in HARD_LITERAL_KINDS:
        literal_hit += int(literal_stats.get(check_kind, {}).get("hit", 0))
        literal_miss += int(literal_stats.get(check_kind, {}).get("miss", 0))
    literal_checked = literal_hit + literal_miss
    literal_meta = literals_report.get("literal_retention", {})
    hard_miss_items = list(literals_report.get("hard_miss", []))
    soft_warnings = list(literals_report.get("warnings", []))
    hard_miss_count = int(literal_meta.get("hard_miss_count", len(hard_miss_items)))
    unit_warn_count = int(literal_meta.get("unit_warn_count", literal_stats.get("units", {}).get("warn", 0)))
    soft_warn_count = int(literal_meta.get("soft_warn_count", len(soft_warnings)))
    literal_summary = {
        "hit": literal_hit,
        "checked": literal_checked,
        "rate": ratio(numerator=literal_hit, denominator=literal_checked),
        "hard_miss": hard_miss_count,
        "hard_miss_items": hard_miss_items,
        "unit_warn": unit_warn_count,
        "soft_warn": soft_warn_count,
        "warnings": soft_warnings,
    }

    # 关系保留（软校验）：类别级"原文出现、译文是否仍表达"，未命中仅提示。
    relation_warnings = list(relations_report.get("warn_items", [])) if relations_report else []
    relation_meta = relations_report.get("relation_retention", {}) if relations_report else {}
    relation_summary = {
        "checked": int(relation_meta.get("checked", 0)),
        "hit": int(relation_meta.get("hit", 0)),
        "rate": relation_meta.get("rate"),
        "warn_count": int(relation_meta.get("warn_count", len(relation_warnings))),
        "warn_items": relation_warnings,
    }

    # 人工核验项统一为 {seg_id, item, result, note}；软校验未命中 result=warn。
    human_confirm = [
        {
            "seg_id": warn_entry.get("seg_id", ""),
            "item": human_label(warn_entry=warn_entry),
            "result": "warn",
            "note": "软校验未命中，需人工确认",
        }
        for warn_entry in soft_warnings
    ]
    for warn_entry in relation_warnings:
        category_name = warn_entry.get("category", "")
        marker_text = ", ".join(warn_entry.get("markers", []))
        human_confirm.append(
            {
                "seg_id": warn_entry.get("seg_id", ""),
                "item": f"关系[{category_name}] {marker_text}",
                "result": "warn",
                "note": "关系软校验未命中，确认否定/限定/因果/让步/指代是否仍被表达",
            }
        )
    terms_valid = not term_mismatch and not missing_canonical and not structural_errors
    all_hard_checks_pass = terms_valid and is_exact and hard_miss_count == 0
    verification = {
        "term_consistency": term_summary,
        "segment_completeness": segment_summary,
        "literal_retention": literal_summary,
        "relation_retention": relation_summary,
        "relation_checklist": [],
        "human_confirm": human_confirm,
        "all_hard_checks_pass": all_hard_checks_pass,
    }

    try:
        with open(parsed_args.out, "w", encoding="utf-8") as stream:
            json.dump(verification, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 无法写入 {parsed_args.out}: {exc}", file=sys.stderr)
        return 2

    print(
        f"terms: {matched_count}/{assigned_count}, rate={term_summary['rate']}, "
        f"missing_canonical={len(missing_canonical)}, structural_errors={len(structural_errors)}"
    )
    print(
        f"segments: {covered_count}/{inventory_count}, exact={is_exact}, "
        f"dup_inv={len(duplicated_inventory)}"
    )
    print(
        f"literals: {literal_hit}/{literal_checked}, hard_miss={hard_miss_count}, "
        f"unit_warn={unit_warn_count}, soft_warn={soft_warn_count}"
    )
    print(
        f"relations: {relation_summary['hit']}/{relation_summary['checked']}, "
        f"rate={relation_summary['rate']}, warn={relation_summary['warn_count']}"
    )
    print(f"all_hard_checks_pass={all_hard_checks_pass}; wrote {parsed_args.out}")
    return 0 if all_hard_checks_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
