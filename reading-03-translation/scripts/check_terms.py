#!/usr/bin/env python3
"""术语一致性校验（义项级 + 术语表结构预检，stdlib only）。

用法：
  python3 check_terms.py --terms terms.tsv --segments segments.json [--json-out report.json]

- terms.tsv（UTF-8，制表符分隔），表头 8 列：
  source_term<TAB>sense_id<TAB>canonical_translation<TAB>domain<TAB>context_clues<TAB>example<TAB>notes<TAB>retention
- 结构预检（任一违反即非零退出）：
  1) 每个数据行必须正好 8 列；
  2) source_term + sense_id 唯一；
  3) retention 取值为 keep/translate/annotate；
  4) retention=translate 时 canonical_translation 不得为空（不再静默回退成 source）。
- 判定口径（义项级）：
  1) source 中出现 source_term 的段才参与；
  2) 若给定了 context_clues，段 source 至少命中一个 clue 才归属该义项，否则记 ambiguous；
  3) 归属该义项的段，translation 中须出现 canonical_translation 或 source_term。
- 退出码：0=通过；1=存在术语不一致或结构错误；2=参数/文件/JSON 解析错误。
"""
import argparse
import csv
import json
import re
import sys
from collections import defaultdict

VALID_RETENTION = {"keep", "translate", "annotate"}


def _contains(text, sub):
    """Case-insensitive substring check returning False for empty queries."""
    if not sub:
        return False
    return sub.casefold() in text.casefold()


def split_clues(raw):
    """Split semicolon/comma-separated context clues into non-empty tokens."""
    if not raw or not raw.strip():
        return []
    return [clue.strip() for clue in re.split(r"[;,，；]", raw) if clue.strip()]


def load_terms(path):
    """Read 8-column TSV glossary and record structural/validation issues."""
    terms = []
    issues = {
        "bad_columns": [],
        "duplicate_terms": [],
        "invalid_retention": [],
        "missing_canonical": [],
    }
    seen_senses = {}
    total_rows = 0
    with open(path, "r", encoding="utf-8-sig") as stream:
        reader = csv.reader(stream, delimiter="\t")
        header = next(reader, None)
        if not header or header[0].strip() != "source_term":
            raise ValueError("terms.tsv 首行必须为表头 source_term\tsense_id\tcanonical_translation\t...")
        for row in reader:
            if not row or (len(row) == 1 and not row[0].strip()):
                continue  # 空行
            total_rows += 1
            row_no = total_rows + 1  # +1 表头
            if len(row) != 8:
                issues["bad_columns"].append(
                    {
                        "row": row_no,
                        "columns": len(row),
                        "source_term": row[0].strip() if row else "",
                        "message": f"expected 8 columns, got {len(row)}",
                    }
                )
                continue
            source_term = row[0].strip()
            sense_id = row[1].strip()
            canonical_target = row[2].strip()
            domain = row[3].strip()
            clues = split_clues(raw=row[4])
            retention = row[7].strip()
            if not source_term:
                continue

            if retention not in VALID_RETENTION:
                issues["invalid_retention"].append(
                    {
                        "source_term": source_term,
                        "sense_id": sense_id,
                        "retention": retention,
                    }
                )

            skip_entry = False
            skip_reason = ""
            if retention == "translate" and not canonical_target:
                issues["missing_canonical"].append(
                    {
                        "source_term": source_term,
                        "sense_id": sense_id,
                    }
                )
                skip_entry = True
                skip_reason = "missing_canonical"
            elif retention in ("keep", "annotate") and not canonical_target:
                # keep/annotate 保留原文时 canonical 与 source 相同，属合法回退
                canonical_target = source_term

            sense_key = (source_term.casefold(), sense_id)
            if sense_key in seen_senses:
                issues["duplicate_terms"].append(
                    {
                        "source_term": source_term,
                        "sense_id": sense_id,
                        "rows": [seen_senses[sense_key], row_no],
                    }
                )
                continue  # 仅保留首个条目，避免重复计数
            seen_senses[sense_key] = row_no

            terms.append(
                {
                    "source": source_term,
                    "sense_id": sense_id,
                    "canonical": canonical_target,
                    "domain": domain,
                    "clues": clues,
                    "retention": retention,
                    "skip": skip_entry,
                    "skip_reason": skip_reason,
                }
            )
    return terms, issues, total_rows


def load_segments(path):
    """Load source/translation pairs from segments.json."""
    with open(path, "r", encoding="utf-8-sig") as stream:
        records = json.load(stream)
    if not isinstance(records, list):
        raise ValueError("segments.json 必须是数组")
    loaded_segments = []
    for item in records:
        if not isinstance(item, dict):
            raise ValueError("segments.json 数组元素必须是对象")
        loaded_segments.append(
            {
                "seg_id": item.get("seg_id", ""),
                "source": item.get("source", "") or "",
                "translation": item.get("translation", "") or "",
            }
        )
    return loaded_segments


def build_arg_parser():
    """Construct the CLI argument parser for terminology consistency checking."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--terms", required=True)
    parser.add_argument("--segments", required=True)
    parser.add_argument("--json-out", default=None)
    return parser


def main():
    """CLI entrypoint to check glossary structure and sense-level translation consistency."""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    arg_parser = build_arg_parser()
    parsed_args = arg_parser.parse_args()

    try:
        terms, issues, total_rows = load_terms(path=parsed_args.terms)
        segment_rows = load_segments(path=parsed_args.segments)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    report = {
        "total_terms": len(terms),
        "total_rows": total_rows,
        "terms": [],
        "mismatch_seg_ids": [],
        "ambiguous_seg_ids": [],
        "missing_canonical": issues["missing_canonical"],
        "duplicate_terms": issues["duplicate_terms"],
        "invalid_retention": issues["invalid_retention"],
        "bad_columns": issues["bad_columns"],
        "structural_errors": [],
        "homographs": [],
    }
    mismatch_count = 0

    for term in terms:
        source_term, canonical_target, clues = term["source"], term["canonical"], term["clues"]
        if term["skip"]:
            report["terms"].append(
                {
                    "source_term": source_term,
                    "sense_id": term["sense_id"],
                    "canonical_translation": canonical_target,
                    "domain": term["domain"],
                    "retention": term["retention"],
                    "context_clues": clues,
                    "skipped": True,
                    "skip_reason": term["skip_reason"],
                    "occurrences": 0,
                    "assigned": 0,
                    "matched": 0,
                    "missed": 0,
                    "ambiguous": 0,
                    "missed_seg_ids": [],
                    "ambiguous_seg_ids": [],
                    "consistency": None,
                }
            )
            print(
                f"[term] {source_term!r} (sense={term['sense_id'] or '-'}) "
                f"SKIP: {term['skip_reason']}"
            )
            continue

        hit_segs = [
            seg_entry for seg_entry in segment_rows if _contains(text=seg_entry["source"], sub=source_term)
        ]
        matched_ids, missed_ids, ambiguous_ids = [], [], []
        for seg_entry in hit_segs:
            # 义项判定：有 clues 时须命中至少一个 clue 才归属本义项
            if clues and not any(_contains(text=seg_entry["source"], sub=clue_text) for clue_text in clues):
                ambiguous_ids.append(seg_entry["seg_id"])
                continue
            if _contains(text=seg_entry["translation"], sub=canonical_target) or _contains(
                text=seg_entry["translation"], sub=source_term
            ):
                matched_ids.append(seg_entry["seg_id"])
            else:
                missed_ids.append(seg_entry["seg_id"])
        if missed_ids:
            mismatch_count += len(missed_ids)
            report["mismatch_seg_ids"].extend(missed_ids)
        if ambiguous_ids:
            report["ambiguous_seg_ids"].extend(ambiguous_ids)

        assigned_count = len(matched_ids) + len(missed_ids)
        entry = {
            "source_term": source_term,
            "sense_id": term["sense_id"],
            "canonical_translation": canonical_target,
            "domain": term["domain"],
            "retention": term["retention"],
            "context_clues": clues,
            "occurrences": len(hit_segs),
            "assigned": assigned_count,
            "matched": len(matched_ids),
            "missed": len(missed_ids),
            "ambiguous": len(ambiguous_ids),
            "missed_seg_ids": missed_ids,
            "ambiguous_seg_ids": ambiguous_ids,
        }
        entry["consistency"] = (len(matched_ids) / assigned_count) if assigned_count else None
        report["terms"].append(entry)

        print(
            f"[term] {source_term!r} (sense={term['sense_id'] or '-'}) -> {canonical_target!r}: "
            f"{len(matched_ids)}/{assigned_count} matched"
            + (f" MISS: {missed_ids}" if missed_ids else "")
            + (f" AMBIG: {ambiguous_ids}" if ambiguous_ids else "")
        )
        if not hit_segs:
            print("  (术语未在 source 中出现)")

    # 同形异义词清单：同一 source_term 有多个义项时提示复核 sense 归属
    sense_groups = defaultdict(list)
    for term in terms:
        sense_groups[term["source"].casefold()].append(term)
    for group_key in sorted(sense_groups):
        group_entries = sense_groups[group_key]
        if len(group_entries) > 1:
            report["homographs"].append(
                {
                    "source_term": group_entries[0]["source"],
                    "senses": [
                        {
                            "sense_id": sense_entry["sense_id"],
                            "domain": sense_entry["domain"],
                            "retention": sense_entry["retention"],
                        }
                        for sense_entry in group_entries
                    ],
                }
            )

    # 展平结构错误（不含 missing_canonical，后者单独成表）
    for item in issues["bad_columns"]:
        report["structural_errors"].append({"code": "bad_columns", **item})
    for item in issues["duplicate_terms"]:
        report["structural_errors"].append({"code": "duplicate_terms", **item})
    for item in issues["invalid_retention"]:
        report["structural_errors"].append({"code": "invalid_retention", **item})

    has_errors = bool(report["structural_errors"] or issues["missing_canonical"])
    print(
        f"\nTOTAL: {len(terms)} terms, {mismatch_count} mismatch segments, "
        f"{len(set(report['ambiguous_seg_ids']))} ambiguous segments, "
        f"{len(report['structural_errors'])} structural errors, "
        f"{len(issues['missing_canonical'])} missing canonical"
    )
    if has_errors:
        for err_entry in report["structural_errors"]:
            print(f"  STRUCT: {err_entry}")
        for err_entry in issues["missing_canonical"]:
            print(f"  MISSING-CANONICAL: {err_entry}")
    if parsed_args.json_out:
        with open(parsed_args.json_out, "w", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)

    return 1 if (mismatch_count or has_errors) else 0


if __name__ == "__main__":
    raise SystemExit(main())
