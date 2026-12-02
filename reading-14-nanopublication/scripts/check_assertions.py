"""Verify an atomic-assertion ledger against exact inline or file-anchored passages."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET


ALLOWED_JATS_TAGS = {"p", "td", "th", "caption", "fn"}
XML_ID_ATTR = "{http://www.w3.org/XML/1998/namespace}id"


def require_nonempty_text(raw_value):
    """Validate nonempty string input and normalize Unicode NFC + collapsed spaces."""
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise ValueError("expected nonempty text")
    return " ".join(unicodedata.normalize("NFC", raw_value).split())


def _is_ascii_word_char(char):
    """Return True if char is an ASCII letter, digit, or underscore."""
    return ("A" <= char <= "Z") or ("a" <= char <= "z") or ("0" <= char <= "9") or char == "_"


def _is_ascii_digit(char):
    """Return True if char is an ASCII decimal digit."""
    return "0" <= char <= "9"


def _quote_boundaries_valid(passage_text, quote_str, start_pos, end_pos):
    """Enforce ASCII identifier/word boundaries and decimal/sign digit isolation."""
    if _is_ascii_word_char(char=quote_str[0]) and start_pos > 0 and _is_ascii_word_char(char=passage_text[start_pos - 1]):
        return False
    if _is_ascii_word_char(char=quote_str[-1]) and end_pos < len(passage_text) and _is_ascii_word_char(char=passage_text[end_pos]):
        return False
    # Prevent matching a positive or truncated decimal substring inside a signed or decimal literal.
    if quote_str[0].isascii() and _is_ascii_digit(char=quote_str[0]) and start_pos > 0:
        prev_char = passage_text[start_pos - 1]
        if prev_char in "+−-":
            return False
        if start_pos >= 2 and _is_ascii_digit(char=passage_text[start_pos - 2]) and prev_char in ".,":
            return False
    if quote_str[-1].isascii() and _is_ascii_digit(char=quote_str[-1]) and end_pos + 1 < len(passage_text):
        if passage_text[end_pos] in ".," and _is_ascii_digit(char=passage_text[end_pos + 1]):
            return False
    return True


def verify_quote_in_passage(passage_text, quote_str):
    """Scan passage occurrences of quote_str and check boundary constraints on each span."""
    search_offset = 0
    quote_len = len(quote_str)
    while True:
        match_index = passage_text.find(quote_str, search_offset)
        if match_index == -1:
            return False
        if _quote_boundaries_valid(
            passage_text=passage_text,
            quote_str=quote_str,
            start_pos=match_index,
            end_pos=match_index + quote_len,
        ):
            return True
        search_offset = match_index + 1


def resolve_jats_table_cell(wrapper_elem, coords):
    """Extract text from a 1-based [row, column] cell inside a JATS table-wrap element."""
    if wrapper_elem is None or wrapper_elem.tag.rsplit("}", 1)[-1] != "table-wrap":
        raise ValueError("table ID must name one JATS table-wrap")
    if not isinstance(coords, list) or len(coords) != 2 or not all(
        type(coord_val) is int and coord_val >= 1 for coord_val in coords
    ):
        raise ValueError("cell requires one-based row and cell positions")
    tables = wrapper_elem.findall(".//{*}table")
    if len(tables) != 1:
        raise ValueError("expected one XML table in wrapper")
    row_elems = tables[0].findall(".//{*}tr")
    row_idx, col_idx = coords
    row_cells = (
        [cell_elem for cell_elem in row_elems[row_idx - 1] if cell_elem.tag.rsplit("}", 1)[-1] in {"td", "th"}]
        if row_idx <= len(row_elems)
        else []
    )
    if col_idx > len(row_cells):
        raise ValueError("cell is outside the selected table")
    return "".join(row_cells[col_idx - 1].itertext())


def resolve_jats_path(xml_root, path_expr):
    """Traverse a 1-based indexed JATS child path expression such as body[1]/sec[2]/p[3]."""
    current_node = xml_root
    for path_segment in require_nonempty_text(raw_value=path_expr).split("/"):
        segment_match = re.fullmatch(r"([A-Za-z][A-Za-z0-9_-]*)\[([1-9][0-9]*)\]", path_segment)
        if not segment_match:
            raise ValueError("JATS path requires one-based, indexed child names")
        matching_children = current_node.findall(f"./{{*}}{segment_match[1]}")
        child_ordinal = int(segment_match[2])
        if child_ordinal > len(matching_children):
            raise ValueError("JATS path does not resolve in the source")
        current_node = matching_children[child_ordinal - 1]
    return current_node


def _resolve_json_pointer(parsed_doc, pointer_str):
    """Resolve an RFC 6901 JSON Pointer inside parsed_doc."""
    if not isinstance(pointer_str, str) or not pointer_str.startswith("/") or re.search(r"~(?![01])", pointer_str):
        raise ValueError("invalid JSON pointer")
    current_value = parsed_doc
    for raw_token in pointer_str[1:].split("/"):
        decoded_token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(current_value, dict) and decoded_token in current_value:
            current_value = current_value[decoded_token]
        elif isinstance(current_value, list) and re.fullmatch(r"0|[1-9][0-9]*", decoded_token) and int(decoded_token) < len(current_value):
            current_value = current_value[int(decoded_token)]
        else:
            raise ValueError("JSON pointer does not resolve")
    return current_value


def _resolve_line_span(source_lines, span_spec):
    """Join a 1-based inclusive [start, end] line slice from source_lines."""
    if not isinstance(span_spec, list) or len(span_spec) != 2 or not all(type(line_num) is int for line_num in span_spec):
        raise ValueError("line range must contain two integer line numbers")
    start_line, end_line = span_spec
    if not 1 <= start_line <= end_line <= len(source_lines):
        raise ValueError("line range is outside the source")
    return "\n".join(source_lines[start_line - 1 : end_line])


def _extract_jats_node_text(target_elem):
    """Extract concatenated text from an allowed JATS target element."""
    local_tag = target_elem.tag.rsplit("}", 1)[-1] if target_elem is not None else ""
    if target_elem is None or local_tag not in ALLOWED_JATS_TAGS:
        raise ValueError("JATS selector must name one unambiguous paragraph, cell, caption, or footnote")
    if local_tag == "fn" and target_elem.findall("./{*}p"):
        return " ".join("".join(paragraph.itertext()) for paragraph in target_elem.findall("./{*}p"))
    return "".join(target_elem.itertext())


class _LazySourceView:
    """Lazy parser cache for XML, JSON, and line views of one verified source file."""

    def __init__(self, raw_bytes):
        """Store raw source bytes and initialize lazy format caches."""
        self.raw_bytes = raw_bytes
        self._xml_root = None
        self._xml_id_map = None
        self._json_doc = None
        self._text_lines = None

    def ensure_xml(self):
        """Parse XML bytes once and build a unique-ID lookup index."""
        if self._xml_root is None:
            self._xml_root = ET.fromstring(self.raw_bytes)
            id_index = {}
            for elem in self._xml_root.iter():
                xml_id = elem.get("id") or elem.get(XML_ID_ATTR)
                if xml_id:
                    # Mark duplicate XML IDs as None so selector resolution rejects ambiguity.
                    id_index[xml_id] = None if xml_id in id_index else elem
            self._xml_id_map = id_index
        return self._xml_root, self._xml_id_map

    def json_doc(self):
        """Parse and cache JSON content from raw_bytes."""
        if self._json_doc is None:
            self._json_doc = json.loads(self.raw_bytes)
        return self._json_doc

    def lines(self):
        """Decode UTF-8 (with optional BOM) text and cache line splits."""
        if self._text_lines is None:
            self._text_lines = self.raw_bytes.decode("utf-8-sig").splitlines()
        return self._text_lines


def _resolve_selector_text(selector_spec, source_view):
    """Resolve one supported selector dictionary against source_view."""
    if not isinstance(selector_spec, dict):
        raise ValueError("expected jats_id, jats_path, table_id, json_pointer, or inclusive lines")
    selector_keys = set(selector_spec)
    if selector_keys in ({"jats_id"}, {"jats_path"}):
        xml_root, id_map = source_view.ensure_xml()
        target_elem = (
            id_map.get(require_nonempty_text(raw_value=selector_spec["jats_id"]))
            if "jats_id" in selector_spec
            else resolve_jats_path(xml_root=xml_root, path_expr=selector_spec["jats_path"])
        )
        return _extract_jats_node_text(target_elem=target_elem)
    if selector_keys == {"table_id", "cell"}:
        _, id_map = source_view.ensure_xml()
        wrapper_elem = id_map.get(require_nonempty_text(raw_value=selector_spec["table_id"]))
        return resolve_jats_table_cell(wrapper_elem=wrapper_elem, coords=selector_spec["cell"])
    if selector_keys == {"json_pointer"}:
        return _resolve_json_pointer(parsed_doc=source_view.json_doc(), pointer_str=selector_spec["json_pointer"])
    if selector_keys == {"lines"}:
        return _resolve_line_span(source_lines=source_view.lines(), span_spec=selector_spec["lines"])
    raise ValueError("expected jats_id, jats_path, table_id, json_pointer, or inclusive lines")


def load_file_passages(source_root, source_spec, collected_issues):
    """Read and hash a single source file, then resolve every defined selector into normalized text."""
    source_id = require_nonempty_text(raw_value=source_spec["id"])
    rel_filename = source_spec["path"]
    if not isinstance(rel_filename, str) or not rel_filename.strip():
        raise ValueError("expected a relative source file path")
    rel_path = Path(rel_filename)
    abs_path = (source_root / rel_path).resolve()
    if rel_path.is_absolute() or not abs_path.is_relative_to(source_root):
        raise ValueError("source path escapes its root")

    raw_bytes = abs_path.read_bytes()
    actual_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    if "sha256" in source_spec and require_nonempty_text(raw_value=source_spec["sha256"]).casefold() != actual_sha256:
        raise ValueError("source SHA-256 does not match the expected version")

    selectors_map = source_spec["passages"]
    if not isinstance(selectors_map, dict) or not selectors_map:
        raise ValueError("provide a nonempty map of source selectors")
    normalized_locators = [require_nonempty_text(raw_value=raw_locator) for raw_locator in selectors_map]
    if len(set(normalized_locators)) != len(normalized_locators):
        raise ValueError("duplicate locator after normalization")

    source_view = _LazySourceView(raw_bytes=raw_bytes)
    if any(
        isinstance(selector_item, dict) and {"jats_id", "jats_path", "table_id"}.intersection(selector_item)
        for selector_item in selectors_map.values()
    ):
        source_view.ensure_xml()

    resolved_passages = {}
    for locator_key, selector_spec in zip(normalized_locators, selectors_map.values()):
        try:
            raw_passage = _resolve_selector_text(selector_spec=selector_spec, source_view=source_view)
            resolved_passages[locator_key] = require_nonempty_text(raw_value=raw_passage)
        except ValueError as exc:
            collected_issues.append(
                {
                    "kind": "invalid_source_anchor",
                    "source_id": source_id,
                    "locator": locator_key,
                    "reason": str(exc),
                }
            )
    return resolved_passages, {"source_id": source_id, "path": rel_path.as_posix(), "sha256": actual_sha256}


def _audit_assertion_entry(claim_spec, passage_bank, seen_signatures, source_root, collected_issues):
    """Validate duplicate signatures, evidence quotes, and required_quotes for one assertion."""
    claim_id = require_nonempty_text(raw_value=claim_spec["id"])
    spo_triple = tuple(require_nonempty_text(raw_value=claim_spec[part]) for part in ("subject", "predicate", "object"))
    scope_str = require_nonempty_text(raw_value=claim_spec["scope"]) if claim_spec.get("scope") else ""
    evidence_items = claim_spec["evidence"]
    cited_sources = tuple(sorted({require_nonempty_text(raw_value=ev_item["source_id"]) for ev_item in evidence_items}))
    dedup_signature = (*spo_triple, scope_str, cited_sources)
    if dedup_signature in seen_signatures:
        collected_issues.append({"id": claim_id, "kind": "duplicate_assertion"})
    seen_signatures.add(dedup_signature)

    if not evidence_items:
        collected_issues.append({"id": claim_id, "kind": "missing_evidence"})

    valid_quotes = []
    quote_checks = 0
    for ev_item in evidence_items:
        src_id = require_nonempty_text(raw_value=ev_item["source_id"])
        locator_key = require_nonempty_text(raw_value=ev_item["locator"])
        quote_str = require_nonempty_text(raw_value=ev_item["quote"])
        passage_text = passage_bank.get(src_id, {}).get(locator_key)
        if passage_text is None:
            collected_issues.append(
                {"id": claim_id, "kind": "unresolved_locator", "source_id": src_id, "locator": locator_key}
            )
        elif not verify_quote_in_passage(passage_text=passage_text, quote_str=quote_str):
            collected_issues.append(
                {"id": claim_id, "kind": "quote_mismatch", "source_id": src_id, "locator": locator_key}
            )
        else:
            quote_checks += 1
            valid_quotes.append(quote_str)

    if source_root is not None and "required_quotes" in claim_spec:
        req_quotes = claim_spec["required_quotes"]
        if not isinstance(req_quotes, list) or any(
            not isinstance(req_item, str) or not req_item.strip() for req_item in req_quotes
        ):
            raise ValueError("required_quotes must be a list of nonempty strings")
        for req_fragment in req_quotes:
            normalized_req = require_nonempty_text(raw_value=req_fragment)
            if not any(verify_quote_in_passage(passage_text=valid_quote, quote_str=normalized_req) for valid_quote in valid_quotes):
                collected_issues.append({"id": claim_id, "kind": "required_quote_missing", "quote": req_fragment})

    return quote_checks


def verify_assertion_ledger(ledger_data, source_root=None):
    """Validate source files/passages and verify all atomic assertions and required qualifiers."""
    passage_bank = {}
    collected_issues = []
    verified_files = []

    if source_root is not None:
        source_root = source_root.resolve(strict=True)
        if not source_root.is_dir():
            raise ValueError("source root must be a directory")

    for source_spec in ledger_data["sources"]:
        src_id = require_nonempty_text(raw_value=source_spec["id"])
        if src_id in passage_bank:
            raise ValueError(f"duplicate source ID: {src_id}")
        require_nonempty_text(raw_value=source_spec["title"])
        if source_root is None:
            passage_bank[src_id] = {
                locator_key: require_nonempty_text(raw_value=passage_val)
                for locator_key, passage_val in source_spec["passages"].items()
            }
            continue
        try:
            passage_bank[src_id], file_meta = load_file_passages(
                source_root=source_root,
                source_spec=source_spec,
                collected_issues=collected_issues,
            )
            verified_files.append(file_meta)
        except (OSError, ValueError, RuntimeError, KeyError, ET.ParseError) as exc:
            passage_bank[src_id] = {}
            detail = exc.strerror if isinstance(exc, OSError) else str(exc)
            collected_issues.append({"kind": "source_unavailable", "source_id": src_id, "reason": detail})

    if not passage_bank or not ledger_data["assertions"]:
        raise ValueError("provide sources and at least one assertion")

    seen_claim_ids = set()
    seen_signatures = set()
    total_checked_quotes = 0
    for claim_spec in ledger_data["assertions"]:
        claim_id = require_nonempty_text(raw_value=claim_spec["id"])
        if claim_id in seen_claim_ids:
            raise ValueError(f"duplicate assertion ID: {claim_id}")
        seen_claim_ids.add(claim_id)
        total_checked_quotes += _audit_assertion_entry(
            claim_spec=claim_spec,
            passage_bank=passage_bank,
            seen_signatures=seen_signatures,
            source_root=source_root,
            collected_issues=collected_issues,
        )

    output = {
        "assertions": len(seen_claim_ids),
        "checked_quotes": total_checked_quotes,
        "issues": collected_issues,
    }
    if source_root is not None:
        output["source_files"] = verified_files
    return output


def build_arg_parser():
    """Create the CLI argument parser for assertion ledger verification."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--source-root", type=Path, help="verify selectors against files under this directory")
    return parser


def main():
    """CLI entrypoint for validating an assertion ledger JSON file."""
    cli_parser = build_arg_parser()
    parsed_args = cli_parser.parse_args()
    try:
        ledger_payload = json.loads(parsed_args.ledger.read_text(encoding="utf-8-sig"))
        report = verify_assertion_ledger(
            ledger_data=ledger_payload,
            source_root=parsed_args.source_root,
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        cli_parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return bool(report["issues"])


if __name__ == "__main__":
    raise SystemExit(main())
