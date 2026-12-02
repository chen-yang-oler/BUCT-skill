#!/usr/bin/env python3
"""Deterministic provenance and invariant audit for academic language polishing.

Depends solely on the Python standard library. A passing audit complements—but
never replaces—sentence-by-sentence human semantic review.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


# Numeric values and common scientific/Chinese measurement unit patterns.
NUMBER_BODY = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
NUMBER_PREFIX = r"(?<![A-Za-z0-9_.])(?:[-+±−]\s*)?"
NUMBER_RE = re.compile(NUMBER_PREFIX + NUMBER_BODY)

UNITS = [
    "mol%", "wt%", "vol%", "at%", "ppm", "ppb", "ppt",
    "mmol", "μmol", "µmol", "umol", "nmol", "pmol", "mol",
    "kHz", "MHz", "GHz", "Hz", "keV", "MeV", "GeV", "eV",
    "kPa", "MPa", "GPa", "mbar", "bar", "atm", "Pa",
    "kcal", "kJ", "cal", "J", "kW", "W", "mV", "V", "mA", "A",
    "mg", "μg", "µg", "ug", "ng", "pg", "kg", "g",
    "mL", "μL", "µL", "uL", "nL", "L",
    "mM", "μM", "µM", "uM", "nM", "pM", "M",
    "km", "cm", "mm", "μm", "µm", "um", "nm", "pm", "m",
    "min", "ms", "μs", "µs", "us", "ns", "ps", "h", "s", "K",
    "rpm", "℃", "°C", "°F", "%", "‰",
    "小时", "分钟", "秒", "天", "周", "月", "年", "倍", "个", "只", "例", "名",
]
UNIT_PATTERN = "(?:" + "|".join(re.escape(unit) for unit in UNITS) + ")"
MEASUREMENT_RE = re.compile(
    NUMBER_PREFIX + NUMBER_BODY + r"\s*" + UNIT_PATTERN + r"(?![A-Za-z])"
)

# Protected inline/display math delimiters and standard LaTeX math environments.
MATH_RES = [
    re.compile(r"\$\$.*?\$\$", re.DOTALL),
    re.compile(r"(?<!\$)\$(?!\$)(?:\\.|[^$])*?(?<!\$)\$(?!\$)", re.DOTALL),
    re.compile(r"\\\(.*?\\\)", re.DOTALL),
    re.compile(r"\\\[.*?\\\]", re.DOTALL),
    re.compile(
        r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|eqnarray\*?)\}.*?"
        r"\\end\{\1\}",
        re.DOTALL,
    ),
]

# Citation commands (LaTeX, Bohr, numeric brackets) and cross-reference anchors.
LATEX_CITE_RE = re.compile(
    r"\\(?P<command>(?:cite\w*|parencite|textcite|autocite|footcite|nocite)\*?)"
    r"(?P<options>(?:\s*\[[^\]]*\]){0,2})\s*\{(?P<keys>[^{}]+)\}"
)
BOHR_CITE_RE = re.compile(r"\[\[cite:([^\]|]+)(?:\|[^\]]*)?\]\]")
NUMERIC_CITE_RE = re.compile(
    r"\[\s*\d+(?:\s*[-–—,，;；]\s*\d+)*\s*\]"
)

LATEX_REF_RE = re.compile(
    r"\\(?:ref|eqref|autoref|cref|Cref|label)\s*\{([^{}]+)\}"
)
BOHR_REF_RE = re.compile(r"\[\[ref:([^\]|]+)(?:\|[^\]]*)?\]\]")
TEXT_REF_RE = re.compile(
    r"(?:\b(?:Fig(?:ure)?s?|Tables?|Tabs?|Eq(?:uation)?s?)\.?|图|表|式)"
    r"\s*\(?[A-Za-z]?\d+(?:[.–—-]\d+)*(?:\([A-Za-z]\)|[A-Za-z](?![A-Za-z0-9]))?\)?",
    re.IGNORECASE,
)

# Longer expressions are listed first; overlaps are resolved deterministically during scanning.
QUALIFIER_RES = [
    ("hedge_preliminary_ch", re.compile(r"初步表明")),
    ("show_ch", re.compile(r"表明|显示")),
    ("confirm_ch", re.compile(r"证实|验证")),
    ("prove_ch", re.compile(r"证明")),
    ("suggest_ch", re.compile(r"提示")),
    ("possibility_ch", re.compile(r"可能")),
    ("prospect_ch", re.compile(r"有望")),
    ("conjecture_ch", re.compile(r"推测|假设")),
    ("approximation_ch", re.compile(r"大约|约|近")),
    ("lower_bound_ch", re.compile(r"至少|不少于")),
    ("upper_bound_ch", re.compile(r"至多|不超过")),
    ("exceed_ch", re.compile(r"超过|大于")),
    ("restriction_ch", re.compile(r"仅|只|主要|部分")),
    ("suggest_en", re.compile(r"\bsuggest(?:s|ed|ing)?\b", re.IGNORECASE)),
    ("indicate_en", re.compile(r"\bindicat(?:e|es|ed|ing)\b", re.IGNORECASE)),
    ("demonstrate_en", re.compile(r"\bdemonstrat(?:e|es|ed|ing)\b", re.IGNORECASE)),
    ("confirm_en", re.compile(r"\bconfirm(?:s|ed|ing)?\b", re.IGNORECASE)),
    ("prove_en", re.compile(r"\bprov(?:e|es|ed|en|ing)\b", re.IGNORECASE)),
    ("establish_en", re.compile(r"\bestablish(?:es|ed|ing)?\b", re.IGNORECASE)),
    ("may_en", re.compile(r"\bmay\b", re.IGNORECASE)),
    ("might_en", re.compile(r"\bmight\b", re.IGNORECASE)),
    ("could_en", re.compile(r"\bcould\b", re.IGNORECASE)),
    ("potential_en", re.compile(r"\bpotential(?:ly)?\b", re.IGNORECASE)),
    ("likely_en", re.compile(r"\b(?:likely|probably)\b", re.IGNORECASE)),
    ("preliminary_en", re.compile(r"\bpreliminary\b", re.IGNORECASE)),
    ("approximation_en", re.compile(r"\b(?:approximately|about|around|nearly)\b", re.IGNORECASE)),
    ("lower_bound_en", re.compile(r"\b(?:at least|no less than)\b", re.IGNORECASE)),
    ("upper_bound_en", re.compile(r"\b(?:at most|no more than)\b", re.IGNORECASE)),
    ("restriction_en", re.compile(r"\b(?:only|solely|mainly|primarily|partially)\b", re.IGNORECASE)),
]

NEGATION_RES = [
    ("not_observed_ch", re.compile(r"未观察到|未发现|未检测到")),
    ("not_able_ch", re.compile(r"未能|不能|无法")),
    ("negation_ch", re.compile(r"没有|并无|并非|不再|不支持|不显著|无显著|无明显")),
    ("no_en", re.compile(r"\b(?:no|not|none|neither|nor|without)\b", re.IGNORECASE)),
    ("fail_en", re.compile(r"\bfail(?:s|ed)?\s+to\b", re.IGNORECASE)),
    ("not_detected_en", re.compile(r"\bnot\s+(?:observed|detected|found)\b", re.IGNORECASE)),
]

CLAIM_RELATION_RES = [
    ("association_en", re.compile(r"\b(?:associat(?:e|es|ed|ion)|correlat(?:e|es|ed|ion))\b", re.I)),
    ("causal_en", re.compile(r"\b(?:caus(?:e|es|ed|ing)|led to|lead(?:s|ing)? to|result(?:s|ed|ing)? in)\b", re.I)),
    ("increase_en", re.compile(r"\b(?:increas(?:e|es|ed|ing)|ris(?:e|es|ing)|rose|higher|greater)\b", re.I)),
    ("decrease_en", re.compile(r"\b(?:decreas(?:e|es|ed|ing)|reduc(?:e|es|ed|ing|tion)|lower|less)\b", re.I)),
    ("non_significant_en", re.compile(r"\b(?:not\s+statistically\s+significant|no\s+(?:statistically\s+)?significant\s+difference)\b", re.I)),
    ("association_ch", re.compile(r"相关|关联")),
    ("causal_ch", re.compile(r"导致|引起|造成")),
    ("increase_ch", re.compile(r"升高|增加|高于|大于|上升")),
    ("decrease_ch", re.compile(r"降低|减少|低于|小于|下降")),
    ("non_significant_ch", re.compile(r"无显著差异|差异不显著|未达统计学显著")),
]

# Allowed JSONL edit schema fields and change category vocabulary.
ALLOWED_CATEGORIES = {
    "grammar", "syntax", "spelling", "collocation", "punctuation",
    "terminology", "style", "concision", "cohesion", "formatting",
    "translation", "none",
}
REQUIRED_EDIT_FIELDS = {
    "id", "source_ref", "source", "polished", "action", "categories",
    "reason", "uncertainty",
}
TOOL_VERSION = "1.2.0"


def normalize_newlines(text: str) -> str:
    """Normalize CRLF and lone CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def compact_token(token: str) -> str:
    """Normalize Unicode NFC form, Unicode minus signs, and whitespace runs."""
    normalized_text = unicodedata.normalize("NFC", normalize_newlines(text=token))
    normalized_text = normalized_text.replace("−", "-")
    return re.sub(r"\s+", " ", normalized_text.strip())


def compact_measurement(token: str) -> str:
    """Normalize a numeric-unit pair by stripping internal spacing."""
    return compact_token(token=token).replace(" ", "")


def counter_for(pattern: re.Pattern[str], text: str, normalizer=compact_token) -> Counter[str]:
    """Count occurrences of normalized pattern matches within text."""
    return Counter(normalizer(match_obj.group(0)) for match_obj in pattern.finditer(text))


def nonoverlapping_math(text: str) -> list[str]:
    """Extract math blocks in document order, keeping longest spans on overlap."""
    candidate_spans = []
    for math_pattern in MATH_RES:
        candidate_spans.extend(
            (match_obj.start(), match_obj.end(), match_obj.group(0))
            for match_obj in math_pattern.finditer(text)
        )
    # Sort by start offset ascending, then span length descending to prefer outer blocks.
    candidate_spans.sort(key=lambda span_item: (span_item[0], -(span_item[1] - span_item[0])))
    selected_blocks = []
    last_end = -1
    for start_pos, end_pos, raw_block in candidate_spans:
        if start_pos >= last_end:
            selected_blocks.append(normalize_newlines(text=raw_block))
            last_end = end_pos
    return selected_blocks


def labeled_events(text: str, kind: str) -> list[str]:
    """Collect ordered citation or cross-reference events tagged by notation."""
    ordered_events: list[tuple[int, str]] = []
    if kind == "citations":
        for match_obj in LATEX_CITE_RE.finditer(text):
            cite_keys = ",".join(key_item.strip() for key_item in match_obj["keys"].split(","))
            cite_options = re.sub(r"\]\s+\[", "][", compact_token(token=match_obj["options"]))
            ordered_events.append((match_obj.start(), "latex:" + match_obj["command"] + cite_options + ":" + cite_keys))
        for match_obj in BOHR_CITE_RE.finditer(text):
            ordered_events.append((match_obj.start(), "bohr:" + match_obj.group(1).strip()))
        for match_obj in NUMERIC_CITE_RE.finditer(text):
            compact_cite = re.sub(r"\s+", "", match_obj.group(0)).replace("–", "-").replace("—", "-")
            compact_cite = compact_cite.replace("，", ",").replace("；", ";")
            ordered_events.append((match_obj.start(), "numeric:" + compact_cite))
    elif kind == "crossrefs":
        for match_obj in LATEX_REF_RE.finditer(text):
            ordered_events.append((match_obj.start(), "latex:" + match_obj.group(1).strip()))
        for match_obj in BOHR_REF_RE.finditer(text):
            ordered_events.append((match_obj.start(), "bohr:" + match_obj.group(1).strip()))
        for match_obj in TEXT_REF_RE.finditer(text):
            ordered_events.append((match_obj.start(), "text:" + compact_token(token=match_obj.group(0))))
    else:
        raise ValueError(kind)
    ordered_events.sort(key=lambda event_item: event_item[0])
    return [event_label for _, event_label in ordered_events]


def qualifier_counts(text: str, patterns: list[tuple[str, re.Pattern[str]]]) -> Counter[str]:
    """Count non-overlapping lexical matches ordered by span length and rule priority."""
    matched_spans = []
    for priority_idx, (rule_label, compiled_pattern) in enumerate(patterns):
        matched_spans.extend(
            (match_obj.start(), match_obj.end(), priority_idx, rule_label)
            for match_obj in compiled_pattern.finditer(text)
        )
    # Prefer longer expressions, then the declared order, and discard overlaps.
    matched_spans.sort(key=lambda span_item: (span_item[0], -(span_item[1] - span_item[0]), span_item[2]))
    selected_labels: list[str] = []
    last_end = -1
    for start_pos, end_pos, _, rule_label in matched_spans:
        if start_pos >= last_end:
            selected_labels.append(rule_label)
            last_end = end_pos
    return Counter(selected_labels)


def invariants(text: str) -> dict[str, Any]:
    """Extract protected token multisets and ordered marker lists from text."""
    return {
        "numbers": counter_for(pattern=NUMBER_RE, text=text),
        "measurements": counter_for(pattern=MEASUREMENT_RE, text=text, normalizer=compact_measurement),
        "math": nonoverlapping_math(text=text),
        "citations": labeled_events(text=text, kind="citations"),
        "crossrefs": labeled_events(text=text, kind="crossrefs"),
        "qualifiers": qualifier_counts(text=text, patterns=QUALIFIER_RES),
        "negations": qualifier_counts(text=text, patterns=NEGATION_RES),
        "claim_relations": qualifier_counts(text=text, patterns=CLAIM_RELATION_RES),
    }


def serializable(value: Any) -> Any:
    """Recursively convert Counter instances into key-sorted dictionaries."""
    if isinstance(value, Counter):
        return dict(sorted(value.items()))
    if isinstance(value, dict):
        return {entry_key: serializable(value=entry_val) for entry_key, entry_val in value.items()}
    if isinstance(value, (list, tuple)):
        return [serializable(value=item) for item in value]
    return value


def counter_diff(before: Counter[str], after: Counter[str]) -> list[dict[str, Any]]:
    """Compute sorted token count differences between source and target multisets."""
    return [
        {"token": token_key, "source": before.get(token_key, 0), "target": after.get(token_key, 0)}
        for token_key in sorted(set(before) | set(after))
        if before.get(token_key, 0) != after.get(token_key, 0)
    ]


def read_utf8(path: Path) -> str:
    """Read UTF-8 (or UTF-8 BOM) text strictly while rejecting embedded NUL bytes."""
    file_bytes = path.read_bytes()
    decoded_content = file_bytes.decode("utf-8-sig", errors="strict")
    if "\x00" in decoded_content:
        raise ValueError(f"NUL byte found in {path}")
    return normalize_newlines(text=decoded_content)


def load_json(path: Path) -> Any:
    """Read a UTF-8 JSON file with strict key uniqueness and constant checks."""
    return strict_json(text=read_utf8(path=path))


def strict_json(text: str) -> Any:
    """Parse JSON while rejecting duplicate keys and non-finite numeric constants."""
    def reject_duplicate_keys(pairs):
        parsed_dict = {}
        for item_key, item_val in pairs:
            if item_key in parsed_dict:
                raise ValueError(f"duplicate JSON key: {item_key}")
            parsed_dict[item_key] = item_val
        return parsed_dict

    def reject_nonfinite(constant_token):
        raise ValueError(f"non-finite JSON constant: {constant_token}")

    return json.loads(text, object_pairs_hook=reject_duplicate_keys, parse_constant=reject_nonfinite)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Load non-empty JSONL lines as dicts tagged with 1-based line numbers."""
    record_rows = []
    for line_num, raw_line in enumerate(read_utf8(path=path).split("\n"), start=1):
        if not raw_line.strip():
            continue
        try:
            parsed_row = strict_json(text=raw_line)
        except ValueError as exc:
            raise ValueError(f"{path}:{line_num}: invalid JSON: {exc}") from exc
        if not isinstance(parsed_row, dict):
            raise ValueError(f"{path}:{line_num}: each record must be a JSON object")
        parsed_row["__line__"] = line_num
        record_rows.append(parsed_row)
    return record_rows


def all_occurrences(haystack: str, needle: str) -> list[int]:
    """Return all non-overlapping start indices of needle within haystack."""
    positions = []
    search_pos = 0
    while True:
        hit_index = haystack.find(needle, search_pos)
        if hit_index < 0:
            return positions
        positions.append(hit_index)
        search_pos = hit_index + max(1, len(needle))


def locate_spans(
    records: list[dict[str, Any]],
    field: str,
    full_text: str,
    occurrence_field: str,
    errors: list[dict[str, Any]],
) -> tuple[list[tuple[int, int]], list[bool]]:
    """Locate each record's unit in full_text without reusing already claimed spans."""
    located_spans: list[tuple[int, int]] = []
    in_order = True
    highest_start = -1
    next_search_offset = 0
    used_spans: list[tuple[int, int]] = []

    def overlaps_used(span_start: int, span_end: int) -> bool:
        return any(span_start < old_end and span_end > old_start for old_start, old_end in used_spans)

    for record in records:
        unit_text = record[field]
        record_id = record["id"]
        occurrence_num = record.get(occurrence_field)
        if occurrence_num is not None:
            all_hits = all_occurrences(haystack=full_text, needle=unit_text)
            # Check exact int type to reject booleans (which subclass int in Python).
            if type(occurrence_num) is not int or occurrence_num < 1 or occurrence_num > len(all_hits):
                errors.append({
                    "check": "edit_provenance",
                    "id": record_id,
                    "message": f"invalid {occurrence_field}; available occurrences: {len(all_hits)}",
                })
                located_spans.append((-1, -1))
                continue
            candidate_starts = [all_hits[occurrence_num - 1]]
        else:
            forward_hit = full_text.find(unit_text, next_search_offset)
            candidate_starts = (
                [forward_hit]
                if forward_hit >= 0
                else all_occurrences(haystack=full_text, needle=unit_text)
            )
        chosen_start = None
        for cand_start in candidate_starts:
            cand_end = cand_start + len(unit_text)
            if cand_start >= next_search_offset or not overlaps_used(span_start=cand_start, span_end=cand_end):
                chosen_start = cand_start
                break
        if chosen_start is None:
            errors.append({
                "check": "edit_provenance",
                "id": record_id,
                "message": f"{field} text was not found as a unique unused occurrence in the corresponding full text",
            })
            located_spans.append((-1, -1))
            continue
        chosen_end = chosen_start + len(unit_text)
        located_spans.append((chosen_start, chosen_end))
        used_spans.append((chosen_start, chosen_end))
        if chosen_start < highest_start:
            in_order = False
        highest_start = max(highest_start, chosen_start)
        next_search_offset = max(next_search_offset, chosen_end)
    return located_spans, [in_order]


def nonwhitespace_coverage(text: str, spans: Iterable[tuple[int, int]]) -> dict[str, Any]:
    """Calculate merged non-whitespace character coverage across matched spans."""
    positive_spans = sorted((start_idx, end_idx) for start_idx, end_idx in spans if start_idx >= 0 and end_idx > start_idx)
    union_spans: list[list[int]] = []
    for start_idx, end_idx in positive_spans:
        if union_spans and start_idx <= union_spans[-1][1]:
            union_spans[-1][1] = max(union_spans[-1][1], end_idx)
        else:
            union_spans.append([start_idx, end_idx])
    nonws_prefix = [0] * (len(text) + 1)
    for char_idx, char_val in enumerate(text):
        nonws_prefix[char_idx + 1] = nonws_prefix[char_idx] + (0 if char_val.isspace() else 1)
    covered_count = sum(nonws_prefix[end_idx] - nonws_prefix[start_idx] for start_idx, end_idx in union_spans)
    total_count = nonws_prefix[-1]
    coverage_ratio = 1.0 if total_count == 0 else covered_count / total_count
    return {
        "covered_nonwhitespace": covered_count,
        "total_nonwhitespace": total_count,
        "percent": round(coverage_ratio * 100, 6),
        "complete": covered_count == total_count,
    }


def validate_edit_records(
    records: list[dict[str, Any]],
    source: str,
    target: str,
    require_full_coverage: bool,
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Validate sentence-level edit records for schema, provenance, coverage, and local invariants."""
    seen_ids = set()
    valid_records = []
    for record in records:
        record_id = str(record.get("id", f"line {record['__line__']}"))
        missing_keys = sorted(REQUIRED_EDIT_FIELDS - set(record))
        if missing_keys:
            errors.append({"check": "edit_schema", "id": record_id, "message": f"missing fields: {missing_keys}"})
            continue
        if not isinstance(record["id"], str) or not record["id"].strip():
            errors.append({"check": "edit_schema", "id": record_id, "message": "id must be a nonempty string"})
            continue
        if record["id"] in seen_ids:
            errors.append({"check": "edit_schema", "id": record_id, "message": "duplicate id"})
            continue
        seen_ids.add(record["id"])
        text_field_names = ["source_ref", "source", "polished", "action", "reason", "uncertainty"]
        if any(not isinstance(record[field_name], str) for field_name in text_field_names):
            errors.append({"check": "edit_schema", "id": record_id, "message": "text fields must be strings"})
            continue
        if not record["source_ref"].strip() or not record["source"] or not record["polished"]:
            errors.append({"check": "edit_schema", "id": record_id, "message": "source_ref, source and polished must be nonempty"})
            continue
        if record["action"] not in {"edit", "keep"}:
            errors.append({"check": "edit_schema", "id": record_id, "message": "action must be edit or keep"})
            continue
        record_categories = record["categories"]
        if (
            not isinstance(record_categories, list)
            or not record_categories
            or any(not isinstance(cat_item, str) for cat_item in record_categories)
            or any(cat_item not in ALLOWED_CATEGORIES for cat_item in record_categories)
        ):
            errors.append({"check": "edit_schema", "id": record_id, "message": "invalid categories"})
            continue
        if record["action"] == "keep":
            if record["source"] != record["polished"] or record_categories != ["none"]:
                errors.append({"check": "edit_schema", "id": record_id, "message": "keep requires identical source/polished and categories [none]"})
                continue
        else:
            if record["source"] == record["polished"] or "none" in record_categories or not record["reason"].strip():
                errors.append({"check": "edit_schema", "id": record_id, "message": "edit requires changed text, a concrete reason and non-none categories"})
                continue
        valid_records.append(record)

    src_spans, src_order_flags = locate_spans(
        records=valid_records,
        field="source",
        full_text=source,
        occurrence_field="source_occurrence",
        errors=errors,
    )
    tgt_spans, tgt_order_flags = locate_spans(
        records=valid_records,
        field="polished",
        full_text=target,
        occurrence_field="target_occurrence",
        errors=errors,
    )
    if not src_order_flags[0] or not tgt_order_flags[0]:
        warnings.append({"check": "edit_order", "message": "edit records do not follow document order"})

    src_cov_stats = nonwhitespace_coverage(text=source, spans=src_spans)
    tgt_cov_stats = nonwhitespace_coverage(text=target, spans=tgt_spans)
    if require_full_coverage:
        if not src_cov_stats["complete"]:
            errors.append({"check": "source_coverage", "message": "edit records omit source content", "details": src_cov_stats})
        if not tgt_cov_stats["complete"]:
            errors.append({"check": "target_coverage", "message": "edit records omit target content or target contains unrecorded content", "details": tgt_cov_stats})

    # Inspect per-record invariants so balanced swaps across sentences do not mask shifts.
    local_errors = []
    local_warnings = []
    for record in valid_records:
        if record["source"] == record["polished"]:
            continue
        unit_src_inv = invariants(text=record["source"])
        unit_tgt_inv = invariants(text=record["polished"])
        record_diff: dict[str, Any] = {"id": record["id"], "differences": {}}
        for inv_key in ("numbers", "measurements"):
            count_deltas = counter_diff(before=unit_src_inv[inv_key], after=unit_tgt_inv[inv_key])
            if count_deltas:
                record_diff["differences"][inv_key] = count_deltas
        for inv_key in ("math", "citations", "crossrefs"):
            if unit_src_inv[inv_key] != unit_tgt_inv[inv_key]:
                record_diff["differences"][inv_key] = {"source": unit_src_inv[inv_key], "target": unit_tgt_inv[inv_key]}
        if record_diff["differences"]:
            local_errors.append(record_diff)
        claim_scope_diffs = {}
        for inv_key in ("qualifiers", "negations", "claim_relations"):
            count_deltas = counter_diff(before=unit_src_inv[inv_key], after=unit_tgt_inv[inv_key])
            if count_deltas:
                claim_scope_diffs[inv_key] = count_deltas
        if claim_scope_diffs:
            local_warnings.append({"id": record["id"], "source_ref": record["source_ref"], "differences": claim_scope_diffs})
    if local_errors:
        errors.append({
            "check": "edit_invariants",
            "message": "one or more edit records change protected tokens locally",
            "details": local_errors[:100],
            "truncated": len(local_errors) > 100,
        })
    if local_warnings:
        warnings.append({
            "check": "edit_claim_scope",
            "message": "Review changes in qualifiers, negation or claim relations per edit.",
            "details": local_warnings[:100],
            "truncated": len(local_warnings) > 100,
        })

    return {
        "record_count": len(records),
        "valid_record_count": len(valid_records),
        "source_coverage": src_cov_stats,
        "target_coverage": tgt_cov_stats,
        "local_issue_count": len(local_errors),
        "local_claim_warning_count": len(local_warnings),
    }


def assemble_target(source: str, records: list[dict[str, Any]]) -> str:
    """Build the editable text in original order, preserving inter-unit whitespace."""
    if not source.strip() or not records:
        raise ValueError("assembly requires nonempty source and at least one edit record")
    cursor_pos = 0
    output_segments = []
    for record in records:
        src_unit = record.get("source")
        polished_unit = record.get("polished")
        if not isinstance(src_unit, str) or not src_unit.strip() or not isinstance(polished_unit, str) or not polished_unit.strip():
            raise ValueError(f"edit line {record['__line__']} requires nonempty source and polished text")
        hit_offset = source.find(src_unit, cursor_pos)
        if hit_offset < 0 or source[cursor_pos:hit_offset].strip():
            approx_line = source.count("\n", 0, cursor_pos) + 1
            raise ValueError(f"edit line {record['__line__']} omits or reorders source starting near line {approx_line}")
        if "source_occurrence" in record:
            all_hits = all_occurrences(haystack=source, needle=src_unit)
            expected_occ = record["source_occurrence"]
            if type(expected_occ) is not int or not 1 <= expected_occ <= len(all_hits) or all_hits[expected_occ - 1] != hit_offset:
                raise ValueError(f"edit line {record['__line__']} identifies the wrong source_occurrence")
        output_segments.extend((source[cursor_pos:hit_offset], polished_unit))
        cursor_pos = hit_offset + len(src_unit)
    if source[cursor_pos:].strip():
        raise ValueError("edit records omit the end of the source")
    output_segments.append(source[cursor_pos:])
    return "".join(output_segments)


def term_present(text: str, term: str) -> bool:
    """Match ASCII terms at token boundaries and other scripts literally."""
    if re.match(r"^[A-Za-z0-9]", term) or re.search(r"[A-Za-z0-9]$", term):
        word_boundary_re = re.compile(
            r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])"
        )
        return bool(word_boundary_re.search(text))
    return term in text


def audit_termbase(path: Path, target: str, errors: list[dict[str, Any]],
                   source: str = "", records: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Audit terminology consistency, internal termbase conflicts, and first-use definitions."""
    termbase_doc = load_json(path=path)
    if not isinstance(termbase_doc, dict) or not isinstance(termbase_doc.get("terms"), list):
        raise ValueError("termbase must be an object containing a terms array")
    term_entries = termbase_doc["terms"]
    for entry_idx, entry_obj in enumerate(term_entries):
        if not isinstance(entry_obj, dict) or not isinstance(entry_obj.get("canonical"), str) or not entry_obj["canonical"]:
            raise ValueError(f"termbase term {entry_idx} requires a nonempty canonical string")
        entry_aliases = entry_obj.get("aliases", [])
        if not isinstance(entry_aliases, list) or any(not isinstance(alias_str, str) for alias_str in entry_aliases):
            raise ValueError(f"termbase term {entry_idx} aliases must be strings")
        full_form_str = entry_obj.get("full_form")
        abbr_str = entry_obj.get("abbreviation")
        if full_form_str or abbr_str:
            if not isinstance(full_form_str, str) or not full_form_str or not isinstance(abbr_str, str) or not abbr_str:
                raise ValueError(f"termbase term {entry_idx} requires both full_form and abbreviation")

    alias_to_canonicals: dict[str, set[str]] = {}
    canonical_to_defs: dict[str, set[tuple[Any, Any]]] = {}
    abbr_to_full_forms: dict[str, set[str]] = {}
    for entry_obj in term_entries:
        canonical_term = entry_obj["canonical"]
        for alias_str in set(entry_obj.get("aliases", [])):
            if alias_str and alias_str != canonical_term:
                alias_to_canonicals.setdefault(alias_str, set()).add(canonical_term)
        canonical_to_defs.setdefault(canonical_term, set()).add(
            (entry_obj.get("full_form"), entry_obj.get("abbreviation"))
        )
        if entry_obj.get("abbreviation"):
            abbr_to_full_forms.setdefault(entry_obj["abbreviation"], set()).add(entry_obj["full_form"])

    # Detect structural conflicts inside the termbase before enforcing term rules.
    conflicts: list[dict[str, Any]] = []
    for alias_str, owner_canonicals in sorted(alias_to_canonicals.items()):
        if len(owner_canonicals) > 1:
            conflicts.append({"kind": "alias_has_multiple_canonicals", "alias": alias_str, "canonicals": sorted(owner_canonicals)})
    for canonical_term, def_variants in sorted(canonical_to_defs.items()):
        competing_owners = sorted(alias_to_canonicals.get(canonical_term, set()) - {canonical_term})
        if competing_owners:
            conflicts.append({"kind": "canonical_is_another_terms_alias", "canonical": canonical_term, "other_canonicals": competing_owners})
        if len(def_variants) > 1:
            conflicts.append({
                "kind": "canonical_has_multiple_definitions",
                "canonical": canonical_term,
                "definitions": sorted(
                    [list(def_pair) for def_pair in def_variants],
                    key=lambda def_pair: json.dumps(def_pair, ensure_ascii=False),
                ),
            })
    for abbr_str, mapped_full_forms in sorted(abbr_to_full_forms.items()):
        if len(mapped_full_forms) > 1:
            conflicts.append({"kind": "abbreviation_has_multiple_full_forms", "abbreviation": abbr_str, "full_forms": sorted(mapped_full_forms)})
    if conflicts:
        errors.append({
            "check": "termbase_conflict",
            "message": "termbase contains conflicting canonical, alias or abbreviation mappings",
            "details": conflicts,
        })

    term_summaries = []
    for entry_obj in term_entries:
        canonical_term = entry_obj["canonical"]
        entry_aliases = entry_obj.get("aliases", [])
        remaining_aliases = sorted({
            alias_str for alias_str in entry_aliases
            if alias_str and alias_str != canonical_term and term_present(text=target, term=alias_str)
        })
        if remaining_aliases:
            errors.append({
                "check": "terminology",
                "message": f"noncanonical aliases remain for {canonical_term}",
                "details": remaining_aliases,
            })
        # A valid abbreviation may preserve the term after its full definition.
        recognized_src_forms = [form for form in [canonical_term, *entry_aliases, entry_obj.get("abbreviation")] if form]
        allowed_tgt_forms = [form for form in [canonical_term, entry_obj.get("abbreviation")] if form]
        dropped_unit_ids = []
        for record in records or []:
            src_unit = record.get("source")
            tgt_unit = record.get("polished")
            if isinstance(src_unit, str) and isinstance(tgt_unit, str) and src_unit != tgt_unit:
                has_src_form = any(term_present(text=src_unit, term=form) for form in recognized_src_forms)
                has_tgt_form = any(term_present(text=tgt_unit, term=form) for form in allowed_tgt_forms)
                if has_src_form and not has_tgt_form:
                    dropped_unit_ids.append(record.get("id"))
        if dropped_unit_ids:
            errors.append({
                "check": "terminology_scope",
                "message": f"{canonical_term} disappeared from original units",
                "details": dropped_unit_ids,
            })
        elif not records and any(term_present(text=source, term=form) for form in recognized_src_forms) and not any(term_present(text=target, term=form) for form in allowed_tgt_forms):
            errors.append({"check": "terminology_scope", "message": f"{canonical_term} disappeared from the draft"})
        abbr_check_status = "not_requested"
        full_form_str = entry_obj.get("full_form")
        abbr_str = entry_obj.get("abbreviation")
        if full_form_str and abbr_str:
            if len(abbr_to_full_forms.get(abbr_str, set())) > 1:
                abbr_check_status = "conflict"
            else:
                abbr_token_re = re.compile(r"(?<![A-Za-z0-9])" + re.escape(abbr_str) + r"(?![A-Za-z0-9])")
                first_abbr_hit = abbr_token_re.search(target)
                if first_abbr_hit:
                    def_pattern = re.compile(
                        re.escape(full_form_str) + r"\s*(?:\(\s*(" + re.escape(abbr_str) + r")\s*\)|（\s*("
                        + re.escape(abbr_str) + r")\s*）)"
                    )
                    defined_at_first_use = any(
                        first_abbr_hit.start() in (def_hit.start(1), def_hit.start(2))
                        for def_hit in def_pattern.finditer(target)
                    )
                    abbr_check_status = "pass" if defined_at_first_use else "fail"
                    if not defined_at_first_use:
                        errors.append({
                            "check": "abbreviation_first_use",
                            "message": f"first standalone {abbr_str} is not defined as {full_form_str} ({abbr_str})",
                        })
                else:
                    abbr_check_status = "abbreviation_absent"
        term_summaries.append({
            "canonical": canonical_term,
            "remaining_aliases": remaining_aliases,
            "abbreviation_first_use": abbr_check_status,
            "unmatched_edit_ids": dropped_unit_ids,
        })
    return {
        "path": str(path),
        "term_count": len(term_summaries),
        "conflict_count": len(conflicts),
        "conflicts": conflicts,
        "terms": term_summaries,
    }


def audit_result_fields(case_path: Path, result_path: Path, errors: list[dict[str, Any]]) -> dict[str, Any]:
    """Check the runtime identifier and declared top-level fields."""
    case_doc = load_json(path=case_path)
    result_doc = load_json(path=result_path)
    if not isinstance(case_doc, dict) or not isinstance(result_doc, dict) or "case_id" not in case_doc:
        raise ValueError("case and result must be objects and the case must supply case_id")
    contract_spec = case_doc.get("output_contract")
    if isinstance(contract_spec, dict) and isinstance(contract_spec.get("schema"), dict):
        contract_spec = contract_spec["schema"]
    if not isinstance(contract_spec, (dict, list)):
        raise ValueError("output_contract requires manual interpretation")
    fields_container = (
        contract_spec.get("properties", contract_spec.get("fields", contract_spec))
        if isinstance(contract_spec, dict)
        else contract_spec
    )
    schema_keywords = {"title", "description", "type", "required", "additionalProperties", "$schema"}
    if isinstance(fields_container, list):
        declared_fields = []
        for field_entry in fields_container:
            field_name = (
                field_entry
                if isinstance(field_entry, str)
                else field_entry.get("name", field_entry.get("key"))
                if isinstance(field_entry, dict)
                else None
            )
            if not isinstance(field_name, str) or not field_name.strip():
                raise ValueError("output_contract field entries require a name")
            declared_fields.append(field_name)
    elif isinstance(fields_container, dict):
        declared_fields = [
            field_key
            for field_key in fields_container
            if fields_container is not contract_spec or field_key not in schema_keywords
        ]
    else:
        raise ValueError("unsupported output_contract fields")
    if isinstance(contract_spec, dict) and isinstance(contract_spec.get("required"), list):
        declared_fields.extend(req_key for req_key in contract_spec["required"] if isinstance(req_key, str))
    if not declared_fields:
        raise ValueError("no result fields recognized in output_contract")
    if ("case_id" not in result_doc or type(result_doc["case_id"]) is not type(case_doc["case_id"])
            or result_doc["case_id"] != case_doc["case_id"]):
        errors.append({"check": "result_contract", "message": "case_id must match the case value and JSON type"})
    missing_fields = sorted(set(declared_fields) - set(result_doc))
    if missing_fields:
        errors.append({"check": "result_contract", "message": "result lacks declared contract fields", "details": missing_fields})
    if isinstance(contract_spec, dict) and contract_spec.get("additionalProperties") is False:
        allowed_fields = set(declared_fields) | {"case_id"}
        extra_fields = sorted(set(result_doc) - allowed_fields)
        if extra_fields:
            errors.append({"check": "result_contract", "message": "result contains extra fields forbidden by the contract", "details": extra_fields})
    return {
        "declared_fields": sorted(set(declared_fields)),
        "missing_fields": missing_fields,
        "scope": "case identifier and top-level field presence; review types and nested constraints against original contract",
    }


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for fidelity auditing and assembly."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="UTF-8 original text")
    parser.add_argument("--target", required=True, type=Path, help="UTF-8 polished full text")
    parser.add_argument("--report", required=True, type=Path, help="JSON report to write")
    parser.add_argument("--edits", type=Path, help="UTF-8 JSONL sentence-level change log")
    parser.add_argument("--assemble", action="store_true",
                        help="Build and audit --target from a complete edit log; write only on pass")
    parser.add_argument("--termbase", type=Path, help="optional UTF-8 terminology JSON")
    parser.add_argument("--case", type=Path, help="optional original Harness case.json, paired with --result")
    parser.add_argument("--result", type=Path, help="optional finished result.json, paired with --case")
    parser.add_argument("--require-full-coverage", action="store_true",
                        help="require edit records to cover all nonwhitespace source and target characters")
    parser.add_argument("--strict-warnings", action="store_true", help="return exit code 1 when warnings remain")
    return parser


def write_report(path: Path, report: dict[str, Any]) -> None:
    """Serialize the audit report as formatted UTF-8 JSON with a trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Execute invariant, edit-log, termbase, and contract audits and assemble report data."""
    source_content = read_utf8(path=args.source)
    if not source_content.strip():
        raise ValueError("source contains no editable text")
    records = load_jsonl(path=args.edits) if args.edits else None
    if args.assemble:
        if records is None:
            raise ValueError("--assemble requires --edits")
        if args.target.exists():
            raise ValueError("--assemble requires a new target path")
        target_content = assemble_target(source=source_content, records=records)
    else:
        target_content = read_utf8(path=args.target)
    source_inv = invariants(text=source_content)
    target_inv = invariants(text=target_content)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    checks: dict[str, Any] = {}
    for key in ("numbers", "measurements"):
        token_diffs = counter_diff(before=source_inv[key], after=target_inv[key])
        checks[key] = {
            "pass": not token_diffs,
            "source": serializable(value=source_inv[key]),
            "target": serializable(value=target_inv[key]),
            "differences": token_diffs,
        }
        if token_diffs:
            errors.append({"check": key, "message": f"{key} differ between source and target", "details": token_diffs})

    for key in ("math", "citations", "crossrefs"):
        sequence_matched = source_inv[key] == target_inv[key]
        checks[key] = {
            "pass": sequence_matched,
            "source": source_inv[key],
            "target": target_inv[key],
        }
        if not sequence_matched:
            errors.append({"check": key, "message": f"ordered {key} differ between source and target"})

    for key in ("qualifiers", "negations", "claim_relations"):
        token_diffs = counter_diff(before=source_inv[key], after=target_inv[key])
        checks[key] = {
            "pass": not token_diffs,
            "source": serializable(value=source_inv[key]),
            "target": serializable(value=target_inv[key]),
            "differences": token_diffs,
        }
        if token_diffs:
            warnings.append({
                "check": key,
                "message": f"review possible {key} changes; automated lexical counts are not a semantic proof",
                "details": token_diffs,
            })

    edit_summary = None
    if records is not None:
        edit_summary = validate_edit_records(
            records=records,
            source=source_content,
            target=target_content,
            require_full_coverage=args.require_full_coverage or args.assemble,
            errors=errors,
            warnings=warnings,
        )
    elif args.require_full_coverage:
        errors.append({"check": "edit_schema", "message": "--require-full-coverage requires --edits"})
    else:
        warnings.append({"check": "edit_schema", "message": "no sentence-level edit log was supplied"})

    termbase_summary = (
        audit_termbase(path=args.termbase, target=target_content, errors=errors, source=source_content, records=records)
        if args.termbase
        else None
    )
    result_summary = (
        audit_result_fields(case_path=args.case, result_path=args.result, errors=errors)
        if args.case
        else None
    )
    final_status = "fail" if errors or (args.strict_warnings and warnings) else "pass"
    # Persist assembled output exclusively after every required check passes.
    if args.assemble and final_status == "pass":
        args.target.parent.mkdir(parents=True, exist_ok=True)
        with args.target.open("x", encoding="utf-8", newline="\n") as assembled_file:
            assembled_file.write(target_content)
    report = {
        "status": final_status,
        "tool": {"name": "fidelity_audit.py", "version": TOOL_VERSION},
        "summary": {
            "errors": len(errors),
            "warnings": len(warnings),
            "strict_warnings": args.strict_warnings,
            "automatic_checks_only": True,
            "semantic_reread_still_required": True,
        },
        "inputs": {
            "source": {
                "path": str(args.source),
                "sha256": hashlib.sha256(source_content.encode("utf-8")).hexdigest(),
                "original_bytes_sha256": hashlib.sha256(args.source.read_bytes()).hexdigest(),
            },
            "target": {"path": str(args.target), "sha256": hashlib.sha256(target_content.encode("utf-8")).hexdigest()},
            "edits": str(args.edits) if args.edits else None,
            "edits_sha256": hashlib.sha256(args.edits.read_bytes()).hexdigest() if args.edits else None,
        },
        "assembly": {"requested": args.assemble, "target_written": args.assemble and final_status == "pass"},
        "checks": checks,
        "edit_log": edit_summary,
        "termbase": termbase_summary,
        "result_contract": result_summary,
        "errors": errors,
        "warnings": warnings,
    }
    exit_code = 1 if final_status == "fail" else 0
    return report, exit_code


def main() -> int:
    """CLI entry point: validate paths, run audit checks, write report, and exit."""
    args = build_parser().parse_args()
    if bool(args.case) != bool(args.result):
        print("fidelity_audit: --case and --result must be supplied together", file=sys.stderr)
        return 2
    # Prevent report output or assembly from overwriting any input artifact.
    protected_inputs = [args.source, args.target, args.edits, args.termbase, args.case, args.result]
    if any(item_path is not None and args.report.resolve() == item_path.resolve() for item_path in protected_inputs):
        print("fidelity_audit: --report must not overwrite source, target, edits or termbase", file=sys.stderr)
        return 2
    if args.assemble and any(
        item_path is not None and args.target.resolve() == item_path.resolve()
        for item_path in (args.source, args.edits, args.termbase, args.case, args.result)
    ):
        print("fidelity_audit: --target assembly path must be distinct from inputs", file=sys.stderr)
        return 2
    try:
        report, exit_code = run(args=args)
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        report = {
            "status": "error",
            "tool": {"name": "fidelity_audit.py", "version": TOOL_VERSION},
            "summary": {"errors": 1, "warnings": 0, "semantic_reread_still_required": True},
            "errors": [{"check": "execution", "message": str(exc)}],
            "warnings": [],
        }
        exit_code = 2
    try:
        write_report(path=args.report, report=report)
    except OSError as exc:
        print(f"failed to write report: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"status": report["status"], "report": str(args.report), "summary": report["summary"]}, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
