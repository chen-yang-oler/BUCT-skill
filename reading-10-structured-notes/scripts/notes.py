"""Search source blocks, verify a claim ledger and render reusable linked notes."""
import argparse
import csv
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


KINDS = {"question", "data", "method", "finding", "interpretation", "limitation", "recommendation"}
STATES = {"supported", "inference", "not_reported", "inaccessible", "conflicting"}
RELATIONS = {"supports", "qualifies", "contrasts", "depends_on", "uses"}


def load(path):
    """Read UTF-8 (with optional BOM) JSON from disk."""
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def norm(text):
    """Normalize Unicode NFC, strip soft hyphens, and collapse whitespace."""
    return " ".join(unicodedata.normalize("NFC", str(text)).replace("\u00ad", "").split())


SCALAR = re.compile(r"(?<![\d.])(?:[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+−-]?\.\d+)(?:[eE][+−-]?\d+)?[%％]?")


def tokens(text):
    """Extract normalized numeric/percentage tokens from text."""
    return {match.group().replace("−", "-").replace("％", "%").replace(",", "") for match in SCALAR.finditer(str(text))}


def bound_value(literal, quoted):
    """Check whether literal matches a bound scalar token or exact token substring in quoted."""
    if SCALAR.fullmatch(literal):
        return bool(tokens(text=literal) & tokens(text=quoted))
    return bool(literal and re.search(r"(?<![\w.])" + re.escape(literal) + r"(?!\w|\.\d)", quoted))


def check(book, index):
    """Validate note cards, verbatim anchor quotes, measurements, links, and reader questions."""
    errors, warnings, seen = [], [], set()
    anchors = {block["id"]: block for block in index["blocks"]}
    provenance_errors = {
        doc["filename"]: doc["transcription_error"]
        for doc in index.get("sources", [])
        if doc.get("transcription_error")
    }
    if not str(book.get("case_id", "")).strip():
        errors.append("Missing case_id")
    if not book.get("notes"):
        errors.append("Empty note ledger; record missing materials explicitly")
    for row_num, note_entry in enumerate(book.get("notes", []), 1):
        if not isinstance(note_entry, dict):
            errors.append(f"Row {row_num}: expected an object")
            continue
        note_id = note_entry.get("id", "")
        prefix = f"Row {row_num} ({note_id})"
        if not note_id or note_id in seen:
            errors.append(f"{prefix}: missing or duplicate id")
        seen.add(note_id)
        status_val = note_entry.get("status")
        if status_val not in STATES or note_entry.get("kind") not in KINDS or not str(note_entry.get("claim", "")).strip():
            errors.append(f"{prefix}: invalid status, kind, or empty claim")
        evidence_items = note_entry.get("evidence", [])
        if status_val in {"supported", "inference", "conflicting"} and not evidence_items:
            errors.append(f"{prefix}: evidence required")
        distinct_evidence = {(ev_item.get("anchor"), norm(text=ev_item.get("quote", ""))) for ev_item in evidence_items}
        if status_val == "conflicting" and len(distinct_evidence) < 2:
            errors.append(f"{prefix}: retain both conflicting passages")
        if status_val in {"not_reported", "inaccessible", "inference", "conflicting"} and not note_entry.get("boundary"):
            errors.append(f"{prefix}: explain search scope, inference, conflict or access limit")
        valid_quotes = []
        cited_sections = []
        for ev_item in evidence_items:
            anchor_block = anchors.get(ev_item.get("anchor"))
            quote_text = norm(text=ev_item.get("quote", ""))
            if not anchor_block or not quote_text or quote_text not in norm(text=anchor_block["text"]):
                errors.append(f"{prefix}: quote not found at {ev_item.get('anchor')}")
                continue
            if anchor_block["source"] in provenance_errors:
                errors.append(f"{prefix}: {provenance_errors[anchor_block['source']]}")
            if anchor_block.get("origin_error"):
                errors.append(f"{prefix}: {anchor_block['origin_error']}")
            if len(quote_text) < 4:
                warnings.append(f"{prefix}: short quote; include row or qualifier context")
            cited_sections.append(anchor_block["section"])
            valid_quotes.append(quote_text)
        if cited_sections and note_entry.get("section") not in cited_sections:
            warnings.append(f"{prefix}: primary section differs from all cited section paths")
        joined_quotes = " ".join(valid_quotes)
        for measurement in note_entry.get("measurements", []):
            for value_key, ref_key in (("value", "value_anchor"), ("denominator", "denominator_anchor")):
                measure_val = str(measurement.get(value_key, "")).strip()
                if not measure_val and value_key == "denominator":
                    continue
                target_anchor = measurement.get(ref_key)
                bound_quotes = " ".join(
                    norm(text=ev_item.get("quote", ""))
                    for ev_item in evidence_items
                    if ev_item.get("anchor") == target_anchor
                )
                if not bound_quotes or not bound_value(literal=measure_val, quoted=bound_quotes):
                    errors.append(f"{prefix}: {value_key} '{measure_val}' not in its designated evidence ({target_anchor})")
            if not measurement.get("unit") or not measurement.get("population"):
                errors.append(f"{prefix}: specify measurement unit and population")
        unbacked_numbers = tokens(text=note_entry.get("claim", "")) - tokens(text=joined_quotes)
        if unbacked_numbers and status_val in {"supported", "conflicting"}:
            warnings.append(
                f"{prefix}: numbers absent from cited snippets: {sorted(unbacked_numbers)}. Check units, conversions and derived values."
            )
        if note_entry.get("kind") == "finding" and not note_entry.get("conditions"):
            warnings.append(f"{prefix}: identify population, comparison or study conditions")
    for link_entry in book.get("links", []):
        if not isinstance(link_entry, dict) or link_entry.get("from") not in seen or link_entry.get("to") not in seen:
            errors.append("A cross-section link does not identify two existing note cards")
            continue
        if link_entry["from"] == link_entry["to"] or link_entry.get("relation") not in RELATIONS or not str(link_entry.get("reason", "")).strip():
            errors.append("A cross-section link needs distinct notes, a supported relation and a reason")
    for question_entry in book.get("reader_questions", []):
        if (
            not isinstance(question_entry, dict)
            or not str(question_entry.get("question", "")).strip()
            or not question_entry.get("notes")
            or not isinstance(question_entry["notes"], list)
        ):
            errors.append("A saved reading question requires wording and a list of note IDs")
        elif any(note_ref not in seen for note_ref in question_entry["notes"]):
            errors.append("A reading question points to a missing card")
    return {
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "note_count": len(seen),
        "status_counts": dict(Counter(note_item.get("status") for note_item in book.get("notes", []) if isinstance(note_item, dict))),
    }


def render(book, index):
    """Render verified structured notes into section-ordered linked Markdown."""
    anchors = {block["id"]: block for block in index["blocks"]}
    passage_anchors = {key: f"passage-{idx}" for idx, key in enumerate(anchors, 1)}

    def passage_link(key):
        return f"[{key}](#{passage_anchors[key]})"

    emitted_passages = set()
    card_map = {note_item["id"]: note_item for note_item in book["notes"]}
    note_anchors = {key: "note-" + str(idx) for idx, key in enumerate(card_map, 1)}
    is_chinese = str(book.get("lang", "")).lower().startswith("zh") or bool(re.search(r"[\u3400-\u9fff]", book.get("title", "")))
    grouped_sections = {}
    for note_entry in book["notes"]:
        grouped_sections.setdefault(tuple(note_entry.get("section", [])), []).append(note_entry)
    section_order = {tuple(block["section"]): idx for idx, block in reversed(list(enumerate(index["blocks"])))}
    lines_out = [f"# {book.get('title') or book['case_id']}", "", book.get("overview", ""), ""]
    if book.get("reader_questions"):
        lines_out.extend(["## " + ("阅读问题" if is_chinese else "Reading questions"), ""])
        for question_entry in book["reader_questions"]:
            lines_out.extend(["**" + question_entry["question"] + "**", ""])
            for ref_id in question_entry["notes"]:
                ref_card = card_map[ref_id]
                lines_out.append(f"- [{ref_id}](#{note_anchors[ref_id]}) · {ref_card['status']} · {ref_card['claim']}")
            lines_out.append("")
    for section_key in sorted(grouped_sections, key=lambda sec: section_order.get(sec, len(section_order) + len(index["blocks"]))):
        lines_out.extend(["## " + (" › ".join(section_key) or "Document-wide"), ""])
        for note_entry in grouped_sections[section_key]:
            lines_out.append(f'<a id="{note_anchors[note_entry["id"]]}"></a>')
            lines_out += [f"**{note_entry['id']} · {note_entry['kind']} · {note_entry['status']}**  ", note_entry["claim"], ""]
            for field_name in ("conditions", "boundary"):
                if note_entry.get(field_name):
                    lines_out.extend([f"{field_name}: {note_entry[field_name]}", ""])
            for measurement in note_entry.get("measurements", []):
                origin_link = passage_link(key=measurement["value_anchor"])
                lines_out.append(f"- {measurement['value']} {measurement['unit']} ({measurement['population']}) {origin_link}")
                if measurement.get("denominator") not in (None, ""):
                    denom_link = passage_link(key=measurement["denominator_anchor"])
                    lines_out.append(f"  - denominator: {measurement['denominator']} {denom_link}")
            if note_entry.get("measurements"):
                lines_out.append("")
            for ev_item in note_entry.get("evidence", []):
                anchor_block = anchors[ev_item["anchor"]]
                if anchor_block["id"] not in emitted_passages:
                    lines_out.append(f'<a id="{passage_anchors[anchor_block["id"]]}"></a>')
                    emitted_passages.add(anchor_block["id"])
                parent_info = anchor_block.get("original") or {}
                origin_prefix = f"{parent_info['filename']} · physical p.{parent_info.get('page', '?')} · " if parent_info else ""
                lines_out.extend(
                    [f"> {ev_item['quote']}", f"> {origin_prefix}{anchor_block['source']} · {anchor_block['locator']} · {anchor_block['id']}", ""]
                )
            if note_entry.get("tags"):
                lines_out.extend(["Tags: " + ", ".join(note_entry["tags"]), ""])
            for link_entry in book.get("links", []):
                if link_entry["from"] == note_entry["id"]:
                    target_id = link_entry["to"]
                    lines_out.extend([f"- {link_entry['relation']} → [{target_id}](#{note_anchors[target_id]}) · {link_entry['reason']}", ""])
    return "\n".join(lines_out)


def recall(book, index, question, kind=None):
    """Rank and retrieve verified note cards and source provenance matching question."""
    def extract_terms(raw_text):
        normalized_lower = norm(text=raw_text).casefold()
        stopwords = {"which", "what", "the", "with", "that", "were", "from", "was", "how", "does", "did", "of", "on", "is", "in", "and"}
        latin_terms = {word for word in re.findall(r"[a-z0-9]+", normalized_lower) if word not in stopwords}
        cjk_bigrams = {
            run[idx : idx + 2]
            for run in re.findall(r"[\u3400-\u9fff]+", normalized_lower)
            for idx in range(len(run) - 1)
        }
        return latin_terms | cjk_bigrams

    query_terms = extract_terms(raw_text=question)
    anchor_map = {block["id"]: block for block in index["blocks"]}
    scored_notes = []
    for note_entry in book["notes"]:
        if kind and note_entry["kind"] != kind:
            continue
        tag_text = " ".join(note_entry.get("tags", []) + note_entry.get("aliases", []))
        body_text = " ".join(
            map(
                str,
                [
                    note_entry["claim"],
                    *note_entry.get("section", []),
                    note_entry.get("conditions", ""),
                    note_entry.get("boundary", ""),
                ],
            )
        )
        score = 3 * len(query_terms & extract_terms(raw_text=tag_text)) + 2 * len(query_terms & extract_terms(raw_text=body_text))
        score += len(query_terms & extract_terms(raw_text=" ".join(ev_item["quote"] for ev_item in note_entry.get("evidence", []))))
        for question_row in book.get("reader_questions", []):
            if note_entry["id"] in question_row["notes"]:
                score += 3 * len(query_terms & extract_terms(raw_text=question_row["question"]))
        if score:
            scored_notes.append((score, note_entry))
    matched_rows = []
    for _, note_entry in sorted(scored_notes, key=lambda pair: -pair[0]):
        evidence_refs = []
        for ev_item in note_entry.get("evidence", []):
            anchor_block = anchor_map[ev_item["anchor"]]
            evidence_refs.append(
                dict(
                    source=anchor_block["source"],
                    original=anchor_block.get("original"),
                    locator=anchor_block["locator"],
                    anchor=ev_item["anchor"],
                    quote=ev_item["quote"],
                )
            )
        linked_edges = [
            link_entry for link_entry in book.get("links", []) if note_entry["id"] in (link_entry["from"], link_entry["to"])
        ]
        matched_rows.append(
            dict(
                id=note_entry["id"],
                claim=note_entry["claim"],
                section=note_entry["section"],
                conditions=note_entry.get("conditions", ""),
                status=note_entry["status"],
                boundary=note_entry.get("boundary", ""),
                evidence=evidence_refs,
                linked_notes=linked_edges,
            )
        )
    return matched_rows


def build_arg_parser():
    """Construct the CLI argument parser for find, ask, and check commands."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="cmd", required=True)
    find_cmd = subparsers.add_parser("find")
    find_cmd.add_argument("index")
    find_cmd.add_argument("query")
    find_cmd.add_argument("--limit", type=int, default=12)
    ask_cmd = subparsers.add_parser("ask", help="Retrieve verified note cards and original evidence for a reader's follow-up")
    ask_cmd.add_argument("index")
    ask_cmd.add_argument("notes")
    ask_cmd.add_argument("question")
    ask_cmd.add_argument("--kind", choices=sorted(KINDS))
    ask_cmd.add_argument("--limit", type=int, default=5)
    check_cmd = subparsers.add_parser("check")
    check_cmd.add_argument("index")
    check_cmd.add_argument("notes")
    check_cmd.add_argument("--markdown", type=Path)
    check_cmd.add_argument("--report", type=Path)
    check_cmd.add_argument("--tsv", type=Path)
    return parser


def main():
    """CLI entrypoint for searching source blocks, checking note ledgers, and querying notes."""
    parser = build_arg_parser()
    parsed_args = parser.parse_args()
    index_data = load(path=parsed_args.index)
    if parsed_args.cmd == "find":
        query_terms = norm(text=parsed_args.query).casefold().split()
        matched_blocks = []
        for block in index_data["blocks"]:
            block_text_lower = norm(text=block["text"]).casefold()
            section_lower = " ".join(block["section"]).casefold()
            score = sum(2 * (term in block_text_lower) + (term in section_lower) for term in query_terms)
            if score:
                hit_positions = [block_text_lower.find(term) for term in query_terms if term in block_text_lower]
                snippet_start = max(0, min(hit_positions, default=0) - 90)
                matched_blocks.append((score, block, snippet_start))
        for _, block, snippet_start in sorted(matched_blocks, key=lambda entry: -entry[0])[: max(0, parsed_args.limit)]:
            print(json.dumps({**block, "text": block["text"][snippet_start : snippet_start + 600]}, ensure_ascii=False))
        return 0
    notes_book = load(path=parsed_args.notes)
    report = check(book=notes_book, index=index_data)
    if parsed_args.cmd == "ask":
        if not report["passed"]:
            print(json.dumps(report, ensure_ascii=False))
            return 2
        matched_rows = recall(book=notes_book, index=index_data, question=parsed_args.question, kind=parsed_args.kind)[
            : max(0, parsed_args.limit)
        ]
        print(
            json.dumps(
                {"question": parsed_args.question, "results": matched_rows, "status": "matches" if matched_rows else "no matching note"},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    report_text = json.dumps(report, ensure_ascii=False, indent=2)
    print(report_text)
    if parsed_args.report:
        parsed_args.report.parent.mkdir(parents=True, exist_ok=True)
        parsed_args.report.write_text(report_text, encoding="utf-8")
    if report["passed"] and parsed_args.markdown:
        parsed_args.markdown.parent.mkdir(parents=True, exist_ok=True)
        parsed_args.markdown.write_text(render(book=notes_book, index=index_data), encoding="utf-8")
    if report["passed"] and parsed_args.tsv:
        parsed_args.tsv.parent.mkdir(parents=True, exist_ok=True)
        with parsed_args.tsv.open("w", encoding="utf-8", newline="") as stream:
            tsv_writer = csv.writer(stream, delimiter="\t")
            tsv_writer.writerow(["case_id", "note_id", "section", "kind", "status", "claim", "conditions", "tags", "evidence"])
            for note_entry in notes_book["notes"]:
                tsv_writer.writerow(
                    [
                        notes_book["case_id"],
                        note_entry["id"],
                        " / ".join(note_entry.get("section", [])),
                        note_entry["kind"],
                        note_entry["status"],
                        note_entry["claim"],
                        note_entry.get("conditions", ""),
                        " | ".join(note_entry.get("tags", [])),
                        " | ".join(ev_item["anchor"] for ev_item in note_entry.get("evidence", [])),
                    ]
                )
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
