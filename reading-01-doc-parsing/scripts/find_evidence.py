#!/usr/bin/env python3
"""Search parsed PDF blocks for literal or typographic text excerpts and emit page/line anchors."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata


PRINT_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})


def find_quotes(document, quote, first_page=1, last_page=None, limit=25, text_layer="active", match_mode="literal"):
    """Search parsed page blocks for literal or typographically normalized excerpts."""
    def _normalize_text(raw_str):
        if match_mode == "typography":
            # Only fold typographic ligatures and NFC accents in typography mode so literal mode remains strict.
            raw_str = unicodedata.normalize("NFC", raw_str).translate(PRINT_LIGATURES)
        return " ".join(raw_str.split())

    clean_query = " ".join(quote.split())
    if not clean_query:
        raise ValueError("quote must contain text")
    regex_pat = re.compile(re.escape(_normalize_text(clean_query)), re.IGNORECASE)
    anchor_hits = []
    hit_total = 0

    for pg_rec in document["pages"]:
        pg_no = pg_rec["page"]
        if pg_no < first_page or (last_page is not None and pg_no > last_page):
            continue
        cur_blocks = pg_rec["blocks"]
        kept_blocks = pg_rec.get("original_text_blocks_preserved")
        raw_blocks = kept_blocks if kept_blocks is not None else cur_blocks

        if text_layer == "original":
            layer_blocks = [
                ("original", blk)
                for blk in raw_blocks
                if blk.get("source") != "tesseract_ocr"
            ]
        else:
            layer_blocks = [
                ("ocr" if blk.get("source") == "tesseract_ocr" else "original", blk)
                for blk in cur_blocks
            ]
            if text_layer == "both":
                cur_ids = {blk["id"] for blk in cur_blocks}
                layer_blocks.extend(
                    ("original", blk)
                    for blk in raw_blocks
                    if blk["id"] not in cur_ids
                )

        for layer_tag, blk in layer_blocks:
            if blk["type"] != "text":
                continue
            joined_parts, offset_spans = [], []
            pos_offset = 0
            for ln in blk["lines"]:
                ln_norm = _normalize_text(ln["text"])
                if not ln_norm:
                    continue
                joined_parts.append(ln_norm)
                offset_spans.append((pos_offset, pos_offset + len(ln_norm), ln))
                pos_offset += len(ln_norm) + 1
            for m_hit in regex_pat.finditer(" ".join(joined_parts)):
                hit_total += 1
                if len(anchor_hits) >= limit:
                    continue
                hit_lines = [
                    ln
                    for span_lo, span_hi, ln in offset_spans
                    if span_lo < m_hit.end() and span_hi > m_hit.start()
                ]
                anchor_hits.append({
                    "pdf_page": pg_no,
                    "block_id": blk["id"],
                    "role": blk.get("role"),
                    "source": blk.get("source"),
                    "text_layer": layer_tag,
                    "quote": m_hit.group(),
                    "lines": [
                        {"line_id": ln["id"], "bbox": ln["bbox"], "text": ln["text"]}
                        for ln in hit_lines
                    ],
                })

    return {
        "source_sha256": document["source"]["sha256"],
        "query": clean_query,
        "text_layer": text_layer,
        "match_mode": match_mode,
        "match_count": hit_total,
        "truncated": hit_total > len(anchor_hits),
        "matches": anchor_hits,
    }


def build_arg_parser():
    """Construct the command-line parser for evidence quote lookup."""
    cli_parser = argparse.ArgumentParser(description=__doc__)
    cli_parser.add_argument("--document", required=True, type=Path, help="parse_pdf.py document.json")
    cli_parser.add_argument("--quote", required=True, help="Literal text. Matching ignores case and whitespace")
    cli_parser.add_argument("--first-page", type=int, default=1)
    cli_parser.add_argument("--last-page", type=int)
    cli_parser.add_argument("--limit", type=int, default=25, help="Maximum anchors to emit")
    cli_parser.add_argument(
        "--match-mode",
        choices=("literal", "typography"),
        default="literal",
        help="Typography mode also matches print ligatures and canonically equivalent accents",
    )
    cli_parser.add_argument("--text-layer", choices=("active", "original", "both"), default="active")
    cli_parser.add_argument("--source-pdf", type=Path, help="Verify the indexed PDF fingerprint against this original file")
    return cli_parser


def main():
    cli_parser = build_arg_parser()
    cli_args = cli_parser.parse_args()
    if cli_args.first_page < 1 or (cli_args.last_page is not None and cli_args.last_page < cli_args.first_page) or cli_args.limit < 1:
        cli_parser.error("require positive limit and a valid one-based page range")
    try:
        doc_payload = json.loads(cli_args.document.read_text(encoding="utf-8-sig"))
        if cli_args.source_pdf:
            pdf_digest = hashlib.sha256()
            with cli_args.source_pdf.open("rb") as pdf_fh:
                for blk_bytes in iter(lambda: pdf_fh.read(1024 * 1024), b""):
                    pdf_digest.update(blk_bytes)
            if pdf_digest.hexdigest() != doc_payload["source"]["sha256"]:
                raise ValueError("source PDF SHA-256 differs from the document index")
        search_payload = find_quotes(
            document=doc_payload,
            quote=cli_args.quote,
            first_page=cli_args.first_page,
            last_page=cli_args.last_page,
            limit=cli_args.limit,
            text_layer=cli_args.text_layer,
            match_mode=cli_args.match_mode,
        )
        search_payload["source_pdf_verified"] = bool(cli_args.source_pdf)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Cannot locate evidence: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(search_payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
