#!/usr/bin/env python3
"""Validate evidence ledgers and audit claims, dependency links, or conflicting values."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
import unicodedata


def fold(value):
    """Normalize Unicode compatibility forms and collapse runs of whitespace."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip()


def audit(data, root):
    """Verify source evidence records, claim linkages, dependencies, and value consistency."""
    validation_errors = []
    review_warnings = []
    evidence_index = {}

    # 1. Index evidence entries and confirm excerpts exist inside referenced files.
    for evidence_entry in data.get("evidence", []):
        evidence_id = evidence_entry["id"]
        if evidence_id in evidence_index:
            validation_errors.append(f"duplicate evidence: {evidence_id}")
        evidence_index[evidence_id] = evidence_entry
        if not evidence_entry.get("source") or not evidence_entry.get("locator") or not evidence_entry.get("excerpt"):
            validation_errors.append(f"{evidence_id}: needs source, locator and excerpt")
        if evidence_entry.get("text_path") and evidence_entry.get("excerpt"):
            source_file = (root / evidence_entry["text_path"]).resolve()
            if not source_file.is_relative_to(root.resolve()) or not source_file.is_file():
                validation_errors.append(f"{evidence_id}: unreadable text_path")
            elif fold(value=evidence_entry["excerpt"]) not in fold(value=source_file.read_text(encoding="utf-8-sig")):
                validation_errors.append(f"{evidence_id}: excerpt absent from indicated extracted source")

    # 2. Check claim evidentiary backing, statuses, and explanation fields.
    item_ids = set()
    for claim_record in data.get("items", []):
        item_id = claim_record["id"]
        if item_id in item_ids:
            validation_errors.append(f"duplicate item: {item_id}")
        item_ids.add(item_id)
        evidence_refs = claim_record.get("evidence_ids", [])
        claim_status = claim_record.get("status", "supported")
        if claim_status in {"supported", "inference", "conflict"} and not evidence_refs:
            validation_errors.append(f"{item_id}: {claim_status} requires evidence")
        if claim_status == "conflict" and len(set(evidence_refs)) < 2:
            validation_errors.append(f"{item_id}: conflict requires two independently located records")
        if claim_status in {"inference", "conflict", "missing", "not_reported"} and not claim_record.get("reason"):
            validation_errors.append(f"{item_id}: {claim_status} requires reason")
        for referenced_id in evidence_refs:
            if referenced_id not in evidence_index:
                validation_errors.append(f"{item_id}: unknown evidence {referenced_id}")

    # 3. Ensure declared item dependencies refer to distinct valid item identifiers.
    for claim_record in data.get("items", []):
        for referenced_id in claim_record.get("depends_on", []):
            if referenced_id == claim_record["id"] or referenced_id not in item_ids:
                validation_errors.append(f"{claim_record['id']}: invalid dependency {referenced_id}")

    # 4. Flag parameter measurements within the same context that report diverging values.
    grouped_claims = defaultdict(list)
    for claim_record in data.get("items", []):
        if claim_record.get("parameter") and "value" in claim_record:
            group_key = tuple(
                fold(value=str(claim_record.get(part, ""))).casefold()
                for part in ("scope", "run", "parameter")
            )
            grouped_claims[group_key].append(claim_record)
    for (scope, run, parameter), group_entries in grouped_claims.items():
        observed_values = {
            (fold(value=str(entry["value"])), fold(value=str(entry.get("unit", ""))))
            for entry in group_entries
        }
        if len(observed_values) > 1:
            review_warnings.append({
                "kind": "same-context alternatives",
                "scope": scope,
                "run": run,
                "parameter": parameter,
                "items": [entry["id"] for entry in group_entries],
            })

    return {
        "ok": not validation_errors,
        "evidence_count": len(evidence_index),
        "item_count": len(item_ids),
        "errors": validation_errors,
        "review": review_warnings,
    }


def build_arg_parser():
    """Construct the CLI argument parser for standalone evidence auditing."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--source-root", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path)
    return parser


def main():
    """CLI entry point for standalone evidence ledger auditing."""
    parsed_args = build_arg_parser().parse_args()
    ledger_payload = json.loads(parsed_args.ledger.read_text(encoding="utf-8-sig"))
    audit_report = audit(data=ledger_payload, root=parsed_args.source_root)
    formatted_json = json.dumps(audit_report, ensure_ascii=False, indent=2)
    if parsed_args.out:
        parsed_args.out.write_text(formatted_json + "\n", encoding="utf-8")
    else:
        print(formatted_json)
    return 0 if audit_report["ok"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, ValueError, TypeError) as error:
        print(f"evidence ledger: {error}", file=sys.stderr)
        sys.exit(2)
