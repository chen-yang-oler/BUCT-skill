#!/usr/bin/env python3
"""关系保留软校验（关系准 · 语义关系部分，stdlib only）。

用法：
  python3 check_relations.py --segments segments.json [--json-out report.json]

- segments.json：数组 [{"seg_id","source","translation"}]，UTF-8。
- 检查五类高风险语义关系在译文中是否仍被表达（类别级，不要求逐词对应）：
  1) negation 否定：not / never / without / cannot / absence 等；
  2) quantification 限定与数量：only / all / at least / approximately / respectively 等；
  3) causality 因果：because / therefore / leads to / due to / induced by 等；
  4) concession 让步与转折：although / however / whereas / despite / but 等；
  5) reference 指代与指示：this / these / the former / respectively / above 等。

设计原则：关系表达方式多样，无法机械判定对错，因此只做"原文出现、译文是否出现
对应中文关系词"的软校验；未命中仅进入 warning（人工核验），不阻断 success。数字、
单位、公式、图表编号、引用标记的硬保留由 check_literals.py 负责，此处不重复。
"""
import argparse
import json
import re
import sys

# 每个类别：单词语料用词边界匹配，短语语料用子串匹配（小写）。
RELATION_CATEGORIES = {
    "negation": {
        "tokens": [
            "not", "never", "none", "neither", "nor", "without", "cannot",
            "unable", "absence", "lacks", "absent", "rarely", "seldom",
            "hardly", "unlikely", "failed", "fails",
        ],
        "phrases": [
            "does not", "did not", "do not", "is not", "are not", "was not",
            "were not", "free of", "fails to", "failed to",
        ],
        "zh": [
            "不", "无", "未", "没", "非", "缺", "否", "免", "罕", "极少",
            "罕见", "不能", "无法", "未能", "难以",
        ],
    },
    "quantification": {
        "tokens": [
            "only", "solely", "exclusively", "merely", "all", "every",
            "each", "most", "several", "approximately", "nearly", "almost",
            "significantly", "markedly", "mainly", "primarily", "respectively",
            "both", "either",
        ],
        "phrases": [
            "at least", "at most", "up to", "no more than", "no less than",
        ],
        "zh": [
            "仅", "只", "唯一", "所有", "全部", "每", "任何", "大多数", "多数",
            "若干", "少数", "至少", "至多", "最多", "高达", "不超过", "不低于",
            "约", "大约", "近似", "几乎", "接近", "显著", "明显", "主要",
            "首要", "分别", "两者", "均", "各", "任一",
        ],
    },
    "causality": {
        "tokens": [
            "because", "since", "therefore", "thus", "hence", "consequently",
            "thereby",
        ],
        "phrases": [
            "due to", "owing to", "as a result", "resulting in", "resulted in",
            "leads to", "leading to", "led to", "induced by", "driven by",
            "attributed to", "in order to", "so that",
        ],
        "zh": [
            "因为", "由于", "因此", "所以", "从而", "因而", "导致", "引起",
            "使得", "归因", "以便", "进而", "由此", "故而", "诱导", "驱动",
            "引发", "促成", "所致", "源于",
        ],
    },
    "concession": {
        "tokens": [
            "although", "though", "whereas", "while", "however", "nevertheless",
            "nonetheless", "despite", "unlike", "but", "yet", "instead",
            "conversely",
        ],
        "phrases": [
            "even though", "in spite of", "in contrast", "rather than",
            "on the other hand",
        ],
        "zh": [
            "虽然", "尽管", "然而", "但是", "但", "不过", "相反", "而非",
            "而不是", "另一方面", "反而", "相较", "反之", "相比之下", "不同于",
        ],
    },
    "reference": {
        "tokens": [
            "this", "these", "that", "those", "respectively", "above", "below",
            "aforementioned",
        ],
        "phrases": [
            "the former", "the latter", "the same",
        ],
        "zh": [
            "该", "这", "那", "此", "其", "前者", "后者", "分别", "上述",
            "以下", "以上", "前述", "同一", "相同",
        ],
    },
}

# 单词语料预编译：词边界 + 忽略大小写（仅单字母风险词已排除）。
_COMPILED = {}
for _cat, _spec in RELATION_CATEGORIES.items():
    _COMPILED[_cat] = {
        "tokens": [re.compile(r"\b" + re.escape(t) + r"\b", re.IGNORECASE) for t in _spec["tokens"]],
        "phrases": [p.casefold() for p in _spec["phrases"]],
        "zh": _spec["zh"],
    }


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


def _category_markers(category_name, src_lower):
    """Collect English trigger markers for a relation category, preferring multi-word phrases."""
    category_spec = _COMPILED[category_name]
    matched_phrases = [phrase for phrase in category_spec["phrases"] if phrase in src_lower]
    matched_tokens = [
        token_re.pattern.replace(r"\b", "")
        for token_re in category_spec["tokens"]
        if token_re.search(src_lower)
    ]
    # 短语命中时，其中单词不再单独列出（如 "failed to" 命中即不再列 "failed"）
    matched_tokens = [
        token for token in matched_tokens if not any(token in phrase for phrase in matched_phrases)
    ]
    return sorted(set(matched_tokens + matched_phrases))


def build_arg_parser():
    """Construct the CLI argument parser for semantic relation soft checks."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", required=True)
    parser.add_argument("--json-out", default=None)
    return parser


def main():
    """CLI entrypoint to run category-level semantic relation soft checks."""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    arg_parser = build_arg_parser()
    parsed_args = arg_parser.parse_args()

    try:
        segment_rows = load_segments(path=parsed_args.segments)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    warn_items = []
    checked_count = 0
    warn_segments = 0
    per_category_stats = {cat_key: {"checked": 0, "warn": 0} for cat_key in RELATION_CATEGORIES}

    for seg_entry in segment_rows:
        src_lower = seg_entry["source"].casefold()
        seg_categories = {
            cat_key: _category_markers(category_name=cat_key, src_lower=src_lower)
            for cat_key in RELATION_CATEGORIES
        }
        seg_categories = {cat_key: markers for cat_key, markers in seg_categories.items() if markers}
        if not seg_categories:
            continue
        checked_count += 1
        translation_text = seg_entry["translation"]
        seg_warnings = []
        for cat_key, markers in seg_categories.items():
            per_category_stats[cat_key]["checked"] += 1
            if not any(zh_cue in translation_text for zh_cue in _COMPILED[cat_key]["zh"]):
                per_category_stats[cat_key]["warn"] += 1
                seg_warnings.append({"category": cat_key, "markers": markers})
        for warn_entry in seg_warnings:
            warn_items.append(
                {
                    "seg_id": seg_entry["seg_id"],
                    "category": warn_entry["category"],
                    "markers": warn_entry["markers"],
                    "hint": "检查该关系是否在译文中表达（否定/限定/因果/让步/指代）",
                }
            )
        if seg_warnings:
            warn_segments += 1

    hit_count = checked_count - warn_segments
    pass_rate = round(hit_count / checked_count, 4) if checked_count else None

    print("== 关系保留软校验 ==")
    for cat_key in RELATION_CATEGORIES:
        cat_stats = per_category_stats[cat_key]
        print(f"{cat_key}: checked={cat_stats['checked']} warn={cat_stats['warn']}")
    print(f"\nsegments checked={checked_count} hit={hit_count} rate={pass_rate}")
    for warn_item in warn_items[:40]:
        print(f"  - {warn_item['seg_id']} [{warn_item['category']}] {warn_item['markers']}")

    report = {
        "stats": per_category_stats,
        "warn_items": warn_items,
        "relation_retention": {
            "checked": checked_count,
            "hit": hit_count,
            "rate": pass_rate,
            "warn_count": len(warn_items),
        },
    }
    if parsed_args.json_out:
        with open(parsed_args.json_out, "w", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)

    # 软校验：始终不因未命中而失败；仅在输入不可读时返回 2。
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
