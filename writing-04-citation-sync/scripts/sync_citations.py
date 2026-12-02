#!/usr/bin/env python3
"""Resolve citation keys, deduplicate compatible CSL records, and renumber a draft."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import unquote


KEY = r"[A-Za-z0-9_][A-Za-z0-9_:./+\-]*"
KEY_ITEM = re.compile(rf"@({KEY})(?:\s*,\s*(\S.*))?")
BRACKETS = re.compile(r"(?<![\\!\[])\[([^\[\]\r\n]+)\](?![\[(:])")
NUMERIC_GROUP = re.compile(r"\d+(?:\s*[–−-]\s*\d+)?(?:\s*[,;]\s*\d+(?:\s*[–−-]\s*\d+)?)*")
DOI = re.compile(r"10\.\d{4,9}/[^\s<>]+", re.IGNORECASE)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)")
INLINE = re.compile(r"(?<!`)(`+)(?!`)[\s\S]+?(?<!`)\1(?!`)")
MATH = re.compile(r"\$\$[\s\S]+?\$\$|(?<![\\$])\$(?!\$)[^\r\n$]+?(?<!\\)\$"
                  r"|\\\([\s\S]+?\\\)|\\\[[\s\S]+?\\\]")
CRITICAL_FIELDS = ("title", "author", "issued", "container-title", "volume", "issue", "page")


def normalized(value):
    """Return NFKC-casefolded word tokens joined by single spaces for comparison."""
    folded_text = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"\w+", folded_text))


def blank(value):
    """Replace non-newline characters with spaces so original line/column offsets remain aligned."""
    return "".join(ch if ch in "\r\n" else " " for ch in value)


def masked(source):
    """Mask fenced code blocks, inline code spans, and math delimiters before bracket scanning."""
    output_lines = []
    open_fence = None
    for line_text in source.splitlines(keepends=True):
        fence_hit = FENCE.match(line_text)
        if open_fence:
            output_lines.append(blank(value=line_text))
            if (
                fence_hit
                and fence_hit[1][0] == open_fence[0]
                and len(fence_hit[1]) >= len(open_fence)
                and not fence_hit[2].strip()
            ):
                open_fence = None
        elif fence_hit:
            open_fence = fence_hit[1]
            output_lines.append(blank(value=line_text))
        else:
            output_lines.append(line_text)
    inline_masked = INLINE.sub(lambda hit: blank(value=hit[0]), "".join(output_lines))
    return MATH.sub(lambda hit: blank(value=hit[0]), inline_masked)


def canonical_doi(raw):
    """Validate and normalize a DOI string or resolver URL into lowercase canonical form."""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValueError("DOI must be a string")
    cleaned = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", raw.strip(), flags=re.IGNORECASE)
    decoded_doi = unquote(cleaned).strip()
    if not DOI.fullmatch(decoded_doi):
        raise ValueError(f"Malformed DOI: {raw}")
    return decoded_doi.casefold()


def authors(record):
    """Validate CSL author entries and return display names."""
    author_entries = record.get("author") or []
    if not isinstance(author_entries, list) or any(not isinstance(entry, dict) for entry in author_entries):
        raise ValueError("CSL author must be an array of name objects")
    if any(
        any(author_entry.get(name_key) is not None and not isinstance(author_entry[name_key], str)
            for name_key in ("literal", "given", "family"))
        for author_entry in author_entries
    ):
        raise ValueError("CSL author name fields must be strings")
    return [
        author_entry.get("literal")
        or " ".join(filter(None, (author_entry.get("given"), author_entry.get("family"))))
        for author_entry in author_entries
    ]


def year(record):
    """Validate CSL issued.date-parts and return the 4-digit publication year string."""
    issued_data = record.get("issued") or {}
    if not isinstance(issued_data, dict):
        raise ValueError("CSL issued must be a date object")
    parts = issued_data.get("date-parts") or []
    if not parts:
        return None
    if not isinstance(parts, list) or not isinstance(parts[0], list) or not parts[0]:
        raise ValueError("CSL issued.date-parts must contain a year")
    year_str = str(parts[0][0])
    if not re.fullmatch(r"\d{4}", year_str):
        raise ValueError("CSL year must contain four digits")
    return year_str


def compare_field(record, field):
    """Extract a comparable canonical representation of a bibliographic field."""
    if field == "issued":
        return year(record=record)
    if field == "author":
        return tuple(normalized(value=name) for name in authors(record=record) if name)
    field_val = record.get(field)
    return normalized(value=str(field_val)) if field_val else None


def resolve_library(library):
    """Validate CSL records, merge DOI-compatible duplicates, and flag conflicts/candidates."""
    if not isinstance(library, list) or any(not isinstance(item, dict) for item in library):
        raise ValueError("Library must be a CSL-JSON array")
    records_by_id = {}
    doi_groups = defaultdict(list)
    errors_by_id = {}
    for raw_record in library:
        record_id = raw_record.get("id")
        if not isinstance(record_id, str) or not re.fullmatch(KEY, record_id) or record_id in records_by_id:
            raise ValueError(f"Invalid or duplicate record id: {record_id}")
        copied_record = dict(raw_record)
        records_by_id[record_id] = copied_record
        try:
            norm_doi = canonical_doi(raw=copied_record.get("DOI"))
            authors(record=copied_record)
            year(record=copied_record)
        except (TypeError, ValueError) as exc:
            errors_by_id[record_id] = str(exc)
            continue
        if norm_doi:
            copied_record["DOI"] = norm_doi
            doi_groups[norm_doi].append(record_id)

    canonical_map = {record_id: record_id for record_id in records_by_id}
    merges = []
    conflicts = []
    for norm_doi, group_ids in doi_groups.items():
        if len(group_ids) < 2:
            continue
        mismatched_fields = [
            field_name
            for field_name in CRITICAL_FIELDS
            if len({
                cmp_val
                for record_id in group_ids
                if (cmp_val := compare_field(record=records_by_id[record_id], field=field_name))
            }) > 1
        ]
        if mismatched_fields:
            conflicts.append({"doi": norm_doi, "ids": group_ids, "fields": mismatched_fields})
            errors_by_id.update({
                record_id: f"Conflicting DOI records: {', '.join(mismatched_fields)}"
                for record_id in group_ids
            })
            continue
        kept_id = group_ids[0]
        for duplicate_id in group_ids[1:]:
            canonical_map[duplicate_id] = kept_id
            filled_fields = []
            for attr_key, attr_val in records_by_id[duplicate_id].items():
                if attr_key != "id" and attr_val and not records_by_id[kept_id].get(attr_key):
                    records_by_id[kept_id][attr_key] = attr_val
                    filled_fields.append(attr_key)
            merges.append({
                "from": duplicate_id,
                "to": kept_id,
                "doi": norm_doi,
                "filled_fields": sorted(filled_fields),
                "basis": "same normalized DOI, compatible known bibliographic fields",
            })

    # Collect same-title + same-author pairs lacking a reconciled DOI as manual review candidates.
    title_author_groups = defaultdict(list)
    for record_id, record_obj in records_by_id.items():
        if record_id in errors_by_id or canonical_map[record_id] != record_id:
            continue
        signature = (
            compare_field(record=record_obj, field="title"),
            compare_field(record=record_obj, field="author"),
        )
        if all(signature):
            title_author_groups[signature].append(record_id)
    duplicate_candidates = [
        {"ids": group_ids, "basis": "same normalized title and author list; identifier or version unresolved"}
        for group_ids in title_author_groups.values()
        if len(group_ids) > 1
    ]
    return records_by_id, canonical_map, errors_by_id, merges, conflicts, duplicate_candidates


def parse_marker(raw, legacy):
    """Parse bracket content as keyed citations or mapped legacy numeric ranges."""
    stripped_marker = raw.strip()
    if re.search(rf"(?<![\w.])@{KEY}", stripped_marker):
        key_matches = [KEY_ITEM.fullmatch(segment.strip()) for segment in stripped_marker.split(";")]
        if not all(key_matches):
            raise ValueError("Unsupported keyed citation form; use explicit bracketed keys")
        return [{"input": item_hit[1], "key": item_hit[1], "locator": item_hit[2]} for item_hit in key_matches]
    if not NUMERIC_GROUP.fullmatch(stripped_marker):
        return None
    if legacy is None:
        raise ValueError("Numeric citation has no explicit legacy map")
    parsed_refs = []
    for range_chunk in re.split(r"\s*[,;]\s*", stripped_marker):
        endpoints = [int(token) for token in re.split(r"\s*[–−-]\s*", range_chunk)]
        range_start = endpoints[0]
        range_end = endpoints[-1]
        if range_start < 1 or range_end < range_start or range_end - range_start > 200:
            raise ValueError("Invalid legacy citation range")
        for legacy_num in range(range_start, range_end + 1):
            if str(legacy_num) not in legacy:
                raise ValueError(f"Legacy citation number {legacy_num} is unmapped")
            parsed_refs.append({"input": str(legacy_num), "key": legacy[str(legacy_num)], "locator": None})
    return parsed_refs


def format_entry(number, record):
    """Render a single numbered reference entry from normalized CSL fields."""
    author_text = ", ".join(authors(record=record))
    year_text = year(record=record)
    container_title = str(record.get("container-title") or "")
    vol_text = str(record.get("volume") or "")
    issue_text = str(record.get("issue") or "")
    issue_part = vol_text + (f"({issue_text})" if issue_text else "")
    page_text = str(record.get("page") or "")
    trimmed_title = record["title"].rstrip(".")
    segments = [
        author_text,
        trimmed_title,
        ", ".join(part for part in (container_title, year_text, issue_part, page_text) if part),
    ]
    external_link = f"https://doi.org/{record['DOI']}" if record.get("DOI") else record.get("URL")
    return f"{number}. " + ". ".join(part for part in segments if part) + "." + (f" {external_link}" if external_link else "")


def missing_fields(record):
    """List standard bibliographic display fields absent from a CSL record."""
    field_presence = {
        "author": any(authors(record=record)),
        "issued": bool(year(record=record)),
        "container-title": bool(str(record.get("container-title") or "").strip()),
    }
    return [field_name for field_name, present in field_presence.items() if not present]


def synchronize(manuscript, library, legacy=None):
    """Audit citations in manuscript against library and fail closed on any blocker."""
    if legacy is not None and (not isinstance(legacy, dict) or any(
        not re.fullmatch(r"[1-9]\d*", legacy_num) or not isinstance(target_id, str)
        for legacy_num, target_id in legacy.items()
    )):
        raise ValueError("Legacy map must map positive number strings to stable keys")
    records_by_id, canonical_map, errors_by_id, merges, conflicts, duplicate_candidates = resolve_library(library=library)
    masked_draft = masked(source=manuscript)
    occurrences = []
    unresolved = []
    number_by_id = {}
    replacements = []
    for bracket_hit in BRACKETS.finditer(masked_draft):
        coord_info = {
            "start": bracket_hit.start(),
            "end": bracket_hit.end(),
            "line": manuscript.count("\n", 0, bracket_hit.start()) + 1,
            "column": bracket_hit.start() - manuscript.rfind("\n", 0, bracket_hit.start()),
        }
        original_marker = manuscript[bracket_hit.start():bracket_hit.end()]
        try:
            ref_items = parse_marker(raw=bracket_hit[1], legacy=legacy)
            if ref_items is None:
                continue
            for ref_item in ref_items:
                cited_id = ref_item["key"]
                if cited_id not in records_by_id:
                    raise ValueError(f"Unknown citation key: {cited_id}")
                if cited_id in errors_by_id:
                    raise ValueError(errors_by_id[cited_id])
                canonical_id = canonical_map[cited_id]
                if not isinstance(records_by_id[canonical_id].get("title"), str) or not records_by_id[canonical_id]["title"].strip():
                    raise ValueError(f"Cited record {canonical_id} has no non-empty title field")
                ref_item["canonical"] = canonical_id
        except ValueError as exc:
            unresolved.append({**coord_info, "marker": original_marker, "reason": str(exc)})
            continue
        rendered_items = []
        seen_tags = set()
        for ref_item in ref_items:
            canonical_id = ref_item["canonical"]
            assigned_num = number_by_id.setdefault(canonical_id, len(number_by_id) + 1)
            ref_item["number"] = assigned_num
            locator_text = ref_item["locator"]
            if (assigned_num, locator_text) not in seen_tags:
                rendered_items.append(f"{assigned_num}, {locator_text}" if locator_text else str(assigned_num))
                seen_tags.add((assigned_num, locator_text))
        delimiter = "; " if any(ref_item["locator"] for ref_item in ref_items) else ", "
        new_marker = "[" + delimiter.join(rendered_items) + "]"
        replacements.append((bracket_hit.start(), bracket_hit.end(), new_marker))
        occurrences.append({**coord_info, "before": original_marker, "after": new_marker, "references": ref_items})
    if not occurrences and not unresolved:
        unresolved.append({"reason": "No supported citation markers found"})
    numbered_refs = [
        {
            "number": assigned_num,
            "id": rec_id,
            "record": records_by_id[rec_id],
            "missing_fields": missing_fields(record=records_by_id[rec_id]),
        }
        for rec_id, assigned_num in number_by_id.items()
    ]
    unused_ids = [
        rec_id for rec_id, canon_id in canonical_map.items()
        if rec_id == canon_id and rec_id not in number_by_id
    ]
    report = {
        "status": "blocked" if unresolved else "ready",
        "occurrences": occurrences,
        "numbered_references": numbered_refs,
        "numbering_is_provisional": bool(unresolved),
        "unresolved_citations": unresolved,
        "redirects": canonical_map,
        "merged_records": merges,
        "metadata_conflicts": conflicts,
        "record_errors": errors_by_id,
        "possible_duplicates": duplicate_candidates,
        "unused_ids": unused_ids,
    }
    if unresolved:
        return report, manuscript, None
    # Splice replacements strictly in forward order using original character offsets.
    assembled = []
    scan_cursor = 0
    for span_start, span_end, new_marker in replacements:
        assembled.extend((manuscript[scan_cursor:span_start], new_marker))
        scan_cursor = span_end
    assembled.append(manuscript[scan_cursor:])
    refs_text = "\n".join(format_entry(number=entry["number"], record=entry["record"]) for entry in numbered_refs)
    return report, "".join(assembled), refs_text + "\n"


def build_arg_parser():
    """Build the CLI argument parser for citation synchronization."""
    arg_parser = argparse.ArgumentParser(description=__doc__)
    arg_parser.add_argument("manuscript", type=Path)
    arg_parser.add_argument("library", type=Path)
    arg_parser.add_argument("--legacy-map", type=Path)
    arg_parser.add_argument("--out-dir", type=Path, required=True)
    return arg_parser


def main():
    """Parse CLI arguments, snapshot inputs, run synchronization, and write outputs."""
    args = build_arg_parser().parse_args()
    try:
        input_paths = {"manuscript": args.manuscript, "library": args.library}
        if args.legacy_map:
            input_paths["legacy_map"] = args.legacy_map
        input_bytes = {input_name: path_obj.read_bytes() for input_name, path_obj in input_paths.items()}
        manuscript_text = input_bytes["manuscript"].decode("utf-8-sig")
        library_records = json.loads(input_bytes["library"].decode("utf-8-sig"))
        legacy_mapping = json.loads(input_bytes["legacy_map"].decode("utf-8-sig")) if "legacy_map" in input_bytes else None
        audit_data, updated_body, bibliography_text = synchronize(
            manuscript=manuscript_text,
            library=library_records,
            legacy=legacy_mapping,
        )
        audit_data["inputs"] = {
            input_name: {"file": path_obj.name, "sha256": sha256(input_bytes[input_name]).hexdigest()}
            for input_name, path_obj in input_paths.items()
        }
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "audit.json").write_text(
            json.dumps(audit_data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        full_manuscript = updated_body
        if bibliography_text is not None:
            section_sep = "\n" if updated_body.endswith("\n") else "\n\n"
            full_manuscript += section_sep + "## References\n\n" + bibliography_text
        (args.out_dir / "body.md").write_bytes(updated_body.encode("utf-8"))
        (args.out_dir / "references.md").write_bytes((bibliography_text or "").encode("utf-8"))
        (args.out_dir / "manuscript.md").write_bytes(full_manuscript.encode("utf-8"))
        return int(bool(audit_data["unresolved_citations"]))
    except (OSError, TypeError, ValueError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
