#!/usr/bin/env python3
"""段落完整性校验（stdlib only，无第三方依赖）。

用法：
  python3 check_segments.py --inventory inventory.json --result result.json [--json-out report.json]

- inventory.json：数组 [{"seg_id": "S001", ...}]，为翻译前建立的段号清单。
- result.json：数组 [{"seg_id": "S007", ...}]，为译文段。
- 校验：每个 inventory 段在 result 中恰好出现一次；无缺段、无重段、无多余段。
  · duplicated：result 侧重复段号。
  · duplicated_inventory：inventory 侧重复段号。
  · inventory 侧重复段会抬高完整率并掩盖缺段，因此一并判错；完整率用去重后的
    inventory 计算。
- 退出码：0=完整；1=缺段/重段/多余段；2=参数/解析错误。
"""
import argparse
import json
import sys


def load_ids(path):
    """Extract string segment IDs in sequence from an inventory or translation JSON array."""
    with open(path, "r", encoding="utf-8-sig") as stream:
        records = json.load(stream)
    if not isinstance(records, list):
        raise ValueError(f"{path} 必须是数组")
    seg_ids = []
    for entry in records:
        if not isinstance(entry, dict) or "seg_id" not in entry:
            raise ValueError(f"{path} 数组元素必须含 seg_id")
        seg_ids.append(str(entry["seg_id"]))
    return seg_ids


def duplicates(seq):
    """Return sorted IDs occurring more than once in seq."""
    return sorted({seg_id for seg_id in set(seq) if seq.count(seg_id) > 1})


def build_arg_parser():
    """Construct the CLI argument parser for segment completeness verification."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--json-out", default=None)
    return parser


def main():
    """CLI entrypoint to compare inventory and result segment IDs for 1:1 completeness."""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    arg_parser = build_arg_parser()
    parsed_args = arg_parser.parse_args()

    try:
        inventory_ids = load_ids(path=parsed_args.inventory)
        result_ids = load_ids(path=parsed_args.result)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    inv_unique = sorted(set(inventory_ids))
    res_unique = sorted(set(result_ids))
    inv_set = set(inv_unique)
    res_set = set(res_unique)

    missing_ids = [seg_id for seg_id in inv_unique if seg_id not in res_set]
    extra_ids = [seg_id for seg_id in res_unique if seg_id not in inv_set]
    duplicated_inventory = duplicates(seq=inventory_ids)
    duplicated_result = duplicates(seq=result_ids)

    report = {
        "inventory_count": len(inventory_ids),
        "inventory_unique_count": len(inv_unique),
        "result_count": len(result_ids),
        "result_unique_count": len(res_unique),
        "missing": missing_ids,
        "extra": extra_ids,
        "duplicated": duplicated_result,
        "duplicated_inventory": duplicated_inventory,
    }
    print(
        f"inventory={len(inventory_ids)} (unique={len(inv_unique)}) "
        f"result={len(result_ids)} (unique={len(res_unique)})"
    )
    print(f"missing={len(missing_ids)} {missing_ids}")
    print(f"extra={len(extra_ids)} {extra_ids}")
    print(f"duplicated(result)={len(duplicated_result)} {duplicated_result}")
    print(f"duplicated(inventory)={len(duplicated_inventory)} {duplicated_inventory}")

    if parsed_args.json_out:
        with open(parsed_args.json_out, "w", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)

    return 1 if (missing_ids or extra_ids or duplicated_result or duplicated_inventory) else 0


if __name__ == "__main__":
    raise SystemExit(main())
