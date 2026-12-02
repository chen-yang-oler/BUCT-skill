#!/usr/bin/env python3
"""Parse scientific PDFs into reading-ordered, source-anchored JSON.

Backends: PyMuPDF when installed, otherwise Poppler pdftotext -bbox-layout.
Optional OCR: pdftoppm (or PyMuPDF) plus the Tesseract CLI.
No network access, shell interpolation, or PDF-content execution is used.
"""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import csv
import hashlib
import io
import json
import re
import shutil
import statistics
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable, Sequence

VERSION = "1.0.0"
MATH_CHARS = set("=±×÷∑∏∫∂∇√∞≈≠≤≥∝→←↔αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ")
CAPTION_RE = re.compile(r"^\s*(?:fig(?:ure)?\.?|table|scheme|chart|图|表)\s*[S]?\d+", re.I)
HEADING_RE = re.compile(
    r"^\s*(?:abstract|introduction|background|methods?|methodology|materials?|"
    r"results?|discussion|conclusions?|references|bibliography|acknowledg(?:e)?ments?|"
    r"appendix|supplementary|supporting information|摘要|引言|背景|方法|材料|结果|讨论|"
    r"结论|参考文献|致谢|附录|补充材料)\s*$",
    re.I,
)
NUMBERED_HEADING_RE = re.compile(r"^\s*(\d+(?:\.\d+)*|[IVXLC]+)[.)]?\s+([^\d].{0,140})$")
PAGE_NUMBER_RE = re.compile(r"^\s*(?:page\s*)?\d+(?:\s*(?:/|of)\s*\d+)?\s*$", re.I)


class ParseError(RuntimeError):
    """Structured extraction failure carrying a CLI exit code."""

    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 of a file using 1 MiB streaming reads."""
    hasher = hashlib.sha256()
    with path.open("rb") as fp:
        for blk_bytes in iter(lambda: fp.read(1024 * 1024), b""):
            hasher.update(blk_bytes)
    return hasher.hexdigest()


def write_json(path: Path, value: Any) -> None:
    """Serialize value as UTF-8 formatted JSON with a trailing newline."""
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def as_float(raw_value: Any) -> float | None:
    """Convert raw value to float when valid, otherwise return None."""
    try:
        return float(raw_value)
    except (TypeError, ValueError):
        return None


def bbox_round(bbox: Sequence[float]) -> list[float]:
    """Round bounding box coordinates to 3 decimal places."""
    return [round(float(coord), 3) for coord in bbox]


def bbox_union(boxes: Iterable[Sequence[float]]) -> list[float]:
    """Compute minimal enclosing bounding box across non-empty boxes."""
    boxes_seq = list(boxes)
    if not boxes_seq:
        return [0.0, 0.0, 0.0, 0.0]
    return [
        min(float(box[0]) for box in boxes_seq),
        min(float(box[1]) for box in boxes_seq),
        max(float(box[2]) for box in boxes_seq),
        max(float(box[3]) for box in boxes_seq),
    ]


def xml_bbox(element: ET.Element) -> list[float]:
    """Extract [xMin, yMin, xMax, yMax] coordinates from a Poppler XHTML node."""
    coords = [as_float(raw_value=element.get(attr)) for attr in ("xMin", "yMin", "xMax", "yMax")]
    if any(val is None for val in coords):
        return [0.0, 0.0, 0.0, 0.0]
    return [float(val) for val in coords if val is not None]


def is_cjk(text: str) -> bool:
    """Return True when text contains at least one CJK unified ideograph."""
    return any("\u3400" <= ch <= "\u9fff" for ch in text)


def join_positioned_words(words: Sequence[dict[str, Any]]) -> str:
    """Reconstruct spaces from geometry; never alter the word glyphs."""
    joined_text = ""
    prev_word: dict[str, Any] | None = None
    for tok in words:
        tok_txt = str(tok.get("text", ""))
        if not tok_txt:
            continue
        if prev_word is not None:
            prev_box = prev_word["bbox"]
            cur_box = tok["bbox"]
            horiz_gap = float(cur_box[0]) - float(prev_box[2])
            min_h = max(1.0, min(prev_box[3] - prev_box[1], cur_box[3] - cur_box[1]))
            prev_txt = str(prev_word.get("text", ""))
            punct_tight = tok_txt.startswith((",", ".", ";", ":", "!", "?", ")", "]", "}", "%")) or prev_txt.endswith(("(", "[", "{"))
            cjk_pair = is_cjk(text=prev_txt[-1:]) and is_cjk(text=tok_txt[:1])
            if horiz_gap > 0.045 * min_h and not punct_tight and not (cjk_pair and horiz_gap < 0.30 * min_h):
                joined_text += " "
        joined_text += tok_txt
        prev_word = tok
    return joined_text


def nonempty_count(text: str) -> int:
    """Count non-whitespace characters in text."""
    return sum(not ch.isspace() for ch in text)


def join_sequenced_words(words: Sequence[dict[str, Any]]) -> str:
    """Join OCR words in engine sequence, preserving RTL rather than x-sorting it."""
    joined_text = ""
    prev_tok = ""
    for tok in sorted(words, key=lambda item: item["sequence"]):
        tok_txt = str(tok["text"])
        if not tok_txt:
            continue
        if prev_tok:
            punct_tight = tok_txt.startswith((",", ".", ";", ":", "!", "?", ")", "]", "}", "%")) or prev_tok.endswith(("(", "[", "{"))
            cjk_pair = is_cjk(text=prev_tok[-1:]) and is_cjk(text=tok_txt[:1])
            if not punct_tight and not cjk_pair:
                joined_text += " "
        joined_text += tok_txt
        prev_tok = tok_txt
    return joined_text


def import_pymupdf() -> Any | None:
    """Attempt to import pymupdf (or legacy fitz) without polluting stdout."""
    with redirect_stdout(sys.stderr):
        try:
            import pymupdf  # type: ignore
            return pymupdf
        except ImportError:
            try:
                import fitz  # type: ignore
                return fitz
            except ImportError:
                return None


def tool_version(command: str, args: Sequence[str] = ("-v",)) -> str | None:
    """Query the first line of an external CLI tool's version output."""
    exe_path = shutil.which(command)
    if not exe_path:
        return None
    try:
        proc = subprocess.run(
            [exe_path, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, check=False
        )
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        return combined.splitlines()[0] if combined else None
    except (OSError, subprocess.SubprocessError):
        return None


def transformed_bbox(fitz: Any, matrix: Any, bbox: Sequence[float]) -> list[float]:
    """Project raw PDF bbox into rotation-normalized displayed-page coordinates."""
    rect_obj = fitz.Rect(bbox) * matrix
    return bbox_round(bbox=[rect_obj.x0, rect_obj.y0, rect_obj.x1, rect_obj.y1])


def transformed_point(fitz: Any, matrix: Any, point: Sequence[float]) -> list[float]:
    """Project raw PDF point into rotation-normalized displayed-page coordinates."""
    pt_obj = fitz.Point(point) * matrix
    return [round(float(pt_obj.x), 3), round(float(pt_obj.y), 3)]


def sanitize_span(span: dict[str, Any], fitz: Any, rotation_matrix: Any) -> dict[str, Any]:
    """Normalize a PyMuPDF span record into displayed-page coordinates and font flags."""
    span_flags = int(span.get("flags", 0) or 0)
    raw_origin = span.get("origin")
    return {
        "text": str(span.get("text", "")),
        "bbox": transformed_bbox(fitz=fitz, matrix=rotation_matrix, bbox=span.get("bbox", [0, 0, 0, 0])),
        "font": span.get("font"),
        "size": round(float(span["size"]), 3) if as_float(raw_value=span.get("size")) is not None else None,
        "flags": span_flags,
        "bold": bool(span_flags & 16),
        "italic": bool(span_flags & 2),
        "superscript_flag": bool(span_flags & 1),
        "monospace": bool(span_flags & 8),
        "origin": transformed_point(fitz=fitz, matrix=rotation_matrix, point=raw_origin) if raw_origin else None,
        "color": span.get("color"),
    }


def extract_with_pymupdf(
    pdf_path: Path, fitz: Any, first_page: int, last_page: int | None, extract_tables: bool
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract text spans, raster images, and ruled tables per page via PyMuPDF."""
    try:
        pdf_doc = fitz.open(str(pdf_path))
    except Exception as exc:
        raise ParseError(f"PyMuPDF could not open the PDF: {exc}", 2) from exc
    if getattr(pdf_doc, "needs_pass", False):
        pdf_doc.close()
        raise ParseError("The PDF is encrypted and requires a password; no password was supplied.", 4)
    total_pages = int(pdf_doc.page_count)
    final_page = min(last_page or total_pages, total_pages)
    if first_page > final_page:
        pdf_doc.close()
        raise ParseError("The requested page range is empty.", 2)

    pages: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    table_warn_sent = False

    for pg_no in range(first_page, final_page + 1):
        pg_obj = pdf_doc.load_page(pg_no - 1)
        rot_deg = int(getattr(pg_obj, "rotation", 0) or 0)
        rot_mat = pg_obj.rotation_matrix
        dir_mat = fitz.Matrix(rot_deg)
        pg_rec: dict[str, Any] = {
            "page": pg_no,
            "width": round(float(pg_obj.rect.width), 3),
            "height": round(float(pg_obj.rect.height), 3),
            "rotation": rot_deg,
            "coordinate_space": "displayed_page_top_left",
            "extraction": "text",
            "blocks": [],
            "images": [],
            "reading_order": [],
        }
        try:
            raw_dict = pg_obj.get_text("dict", sort=False)
        except Exception as exc:
            warnings.append({"code": "page_text_error", "page": pg_no, "message": str(exc)})
            raw_dict = {"blocks": []}

        for blk_raw in raw_dict.get("blocks", []):
            if int(blk_raw.get("type", 0)) != 0:
                continue
            blk_id = f"p{pg_no:04d}_b{len(pg_rec['blocks']) + 1:03d}"
            blk_rec: dict[str, Any] = {
                "id": blk_id,
                "type": "text",
                "bbox": transformed_bbox(fitz=fitz, matrix=rot_mat, bbox=blk_raw.get("bbox", [0, 0, 0, 0])),
                "source": "pdf_text_layer",
                "role": "body",
                "lines": [],
            }
            for ln_raw in blk_raw.get("lines", []):
                norm_spans = [sanitize_span(span=sp, fitz=fitz, rotation_matrix=rot_mat) for sp in ln_raw.get("spans", [])]
                line_dir = list(ln_raw["dir"]) if ln_raw.get("dir") else None
                if line_dir:
                    line_dir = transformed_point(fitz=fitz, matrix=dir_mat, point=line_dir)
                ln_rec = {
                    "id": f"{blk_id}_l{len(blk_rec['lines']) + 1:02d}",
                    "bbox": transformed_bbox(fitz=fitz, matrix=rot_mat, bbox=ln_raw.get("bbox", [0, 0, 0, 0])),
                    "text": "".join(sp["text"] for sp in norm_spans),
                    "spans": norm_spans,
                    "dir": line_dir,
                    "wmode": ln_raw.get("wmode"),
                }
                blk_rec["lines"].append(ln_rec)
            blk_rec["text"] = "\n".join(ln["text"] for ln in blk_rec["lines"])
            blk_rec["character_count"] = nonempty_count(text=blk_rec["text"])
            if blk_rec["lines"]:
                pg_rec["blocks"].append(blk_rec)

        try:
            img_entries = pg_obj.get_image_info(hashes=False, xrefs=True)
        except Exception as exc:
            img_entries = []
            warnings.append({"code": "image_extraction_error", "page": pg_no, "message": str(exc)})
        for img_idx, img_meta in enumerate(img_entries, 1):
            img_rec = {
                "id": f"p{pg_no:04d}_i{img_idx:03d}",
                "page": pg_no,
                "bbox": transformed_bbox(fitz=fitz, matrix=rot_mat, bbox=img_meta.get("bbox", [0, 0, 0, 0])),
                "width_px": img_meta.get("width"),
                "height_px": img_meta.get("height"),
                "xref": img_meta.get("xref"),
                "colorspace": img_meta.get("cs-name"),
            }
            pg_rec["images"].append(img_rec)
            pg_rec["blocks"].append({
                "id": img_rec["id"],
                "type": "image",
                "bbox": img_rec["bbox"],
                "source": "pdf_image",
                "role": "image",
                "lines": [],
                "text": "",
                "character_count": 0,
            })
        pg_rec["character_count"] = sum(blk["character_count"] for blk in pg_rec["blocks"])

        if extract_tables:
            try:
                tbl_finder = getattr(pg_obj, "find_tables")
                tbl_results = tbl_finder()
            except AttributeError:
                if not table_warn_sent:
                    warnings.append({"code": "table_engine_unavailable", "message": "This PyMuPDF version has no Page.find_tables()."})
                    table_warn_sent = True
            except Exception as exc:
                warnings.append({"code": "table_extraction_error", "page": pg_no, "message": str(exc)})
            else:
                for tbl_idx, tbl_obj in enumerate(tbl_results.tables, 1):
                    try:
                        tbl_rows = tbl_obj.extract()
                        tbl_bbox = transformed_bbox(fitz=fitz, matrix=rot_mat, bbox=tbl_obj.bbox)
                        hit_line_ids = [
                            ln["id"]
                            for blk in pg_rec["blocks"]
                            if blk["type"] == "text"
                            for ln in blk["lines"]
                            if point_in_box(point=box_center(box=ln["bbox"]), box=tbl_bbox)
                        ]
                        tbl_hdr = getattr(tbl_obj, "header", None)
                        tables.append({
                            "id": f"p{pg_no:04d}_t{tbl_idx:02d}",
                            "page": pg_no,
                            "bbox": tbl_bbox,
                            "coordinate_space": "displayed_page_top_left",
                            "engine": "pymupdf.find_tables",
                            "row_count": int(getattr(tbl_obj, "row_count", len(tbl_rows))),
                            "column_count": int(getattr(tbl_obj, "col_count", max((len(r) for r in tbl_rows), default=0))),
                            "rows": tbl_rows,
                            "cells": [
                                transformed_bbox(fitz=fitz, matrix=rot_mat, bbox=cell_box) if cell_box else None
                                for row_obj in tbl_obj.rows for cell_box in row_obj.cells
                            ],
                            "header": {"external": bool(getattr(tbl_hdr, "external", False)), "names": list(getattr(tbl_hdr, "names", []))} if tbl_hdr else None,
                            "source_line_ids": hit_line_ids,
                            "verification": "engine_extracted_requires_visual_check",
                        })
                    except Exception as exc:
                        warnings.append({"code": "table_extraction_error", "page": pg_no, "table_index": tbl_idx, "message": str(exc)})
        pages.append(pg_rec)

    doc_meta = {str(k): v for k, v in (pdf_doc.metadata or {}).items() if v not in (None, "")}
    source_meta = {
        "backend": "pymupdf",
        "backend_version": getattr(fitz, "__version__", getattr(fitz, "VersionBind", "unknown")),
        "metadata": doc_meta,
        "pdf_page_count": total_pages,
        "coordinate_space": "displayed_page_top_left",
    }
    pdf_doc.close()
    return pages, source_meta, tables, warnings


def extract_with_pdftotext(
    pdf_path: Path, executable: str, first_page: int, last_page: int | None, temporary_root: Path
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    """Fallback text-block extraction via Poppler `pdftotext -bbox-layout`."""
    xhtml_file = temporary_root / "bbox.xhtml"
    cmd_args = [executable, "-bbox-layout", "-enc", "UTF-8", "-f", str(first_page)]
    if last_page is not None:
        cmd_args.extend(["-l", str(last_page)])
    cmd_args.extend([str(pdf_path), str(xhtml_file)])
    proc = subprocess.run(cmd_args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, check=False)
    if proc.returncode != 0 or not xhtml_file.exists():
        err_msg = (proc.stderr or proc.stdout or "pdftotext did not create an output file").strip()
        if "password" in err_msg.lower() or "encrypted" in err_msg.lower():
            raise ParseError(f"The PDF is encrypted or password protected: {err_msg}", 4)
        raise ParseError(f"pdftotext failed with exit code {proc.returncode}: {err_msg}", 2)
    try:
        xml_root = ET.parse(xhtml_file).getroot()
    except (ET.ParseError, OSError) as exc:
        raise ParseError(f"Could not parse pdftotext bounding-box output: {exc}", 5) from exc
    page_nodes = xml_root.findall(".//{*}page")
    if not page_nodes:
        raise ParseError("No pages were found in pdftotext output.", 5)

    pages: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for pg_offset, pg_node in enumerate(page_nodes):
        pg_no = first_page + pg_offset
        pg_rec: dict[str, Any] = {
            "page": pg_no,
            "width": round(as_float(raw_value=pg_node.get("width")) or 0.0, 3),
            "height": round(as_float(raw_value=pg_node.get("height")) or 0.0, 3),
            "rotation": None,
            "coordinate_space": "displayed_page_top_left",
            "extraction": "text",
            "blocks": [],
            "images": [],
            "reading_order": [],
        }
        for blk_node in pg_node.findall(".//{*}block"):
            blk_id = f"p{pg_no:04d}_b{len(pg_rec['blocks']) + 1:03d}"
            blk_rec: dict[str, Any] = {
                "id": blk_id,
                "type": "text",
                "bbox": bbox_round(bbox=xml_bbox(element=blk_node)),
                "source": "pdftotext_bbox_layout",
                "role": "body",
                "lines": [],
            }
            for ln_node in blk_node.findall(".//{*}line"):
                word_items: list[dict[str, Any]] = [
                    {"text": "".join(wd_node.itertext()), "bbox": bbox_round(bbox=xml_bbox(element=wd_node))}
                    for wd_node in ln_node.findall(".//{*}word")
                ]
                ln_box = bbox_round(bbox=xml_bbox(element=ln_node))
                ln_rec = {
                    "id": f"{blk_id}_l{len(blk_rec['lines']) + 1:02d}",
                    "bbox": ln_box,
                    "text": join_positioned_words(words=word_items),
                    "spans": [
                        {"text": wd["text"], "bbox": wd["bbox"], "font": None, "size": None, "kind": "word"}
                        for wd in word_items
                    ],
                    "dir": None,
                    "wmode": None,
                }
                blk_rec["lines"].append(ln_rec)
            blk_rec["text"] = "\n".join(ln["text"] for ln in blk_rec["lines"])
            blk_rec["character_count"] = nonempty_count(text=blk_rec["text"])
            if blk_rec["lines"]:
                pg_rec["blocks"].append(blk_rec)
        pg_rec["character_count"] = sum(blk["character_count"] for blk in pg_rec["blocks"])
        pages.append(pg_rec)

    source_meta = {
        "backend": "pdftotext_bbox_layout",
        "backend_version": tool_version(command="pdftotext") or "unknown",
        "metadata": {},
        "pdf_page_count": len(page_nodes) if first_page == 1 and last_page is None else None,
        "last_extracted_page": first_page + len(page_nodes) - 1,
        "page_count_note": "pdf_page_count is null for a bounded page range; last_extracted_page is always the final selected page.",
        "coordinate_space": "displayed_page_top_left",
        "rotation_note": "Poppler returns displayed-page coordinates; the original rotation flag is not retained by this backend.",
    }
    return pages, source_meta, warnings


def extract_with_pdfplumber(pdf_path: Path, page_numbers: Sequence[int]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run optional pdfplumber table extraction on target physical pages."""
    tables: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if not page_numbers:
        return tables, warnings
    try:
        import pdfplumber  # type: ignore
    except ImportError:
        return tables, warnings
    try:
        with pdfplumber.open(str(pdf_path)) as plumber_doc:
            for pg_no in page_numbers:
                try:
                    plumber_pg = plumber_doc.pages[pg_no - 1]
                    found_tables = plumber_pg.find_tables()
                except Exception as exc:
                    warnings.append({"code": "table_extraction_error", "page": pg_no, "message": str(exc)})
                    continue
                for tbl_idx, tbl_obj in enumerate(found_tables, 1):
                    try:
                        tbl_rows = tbl_obj.extract()
                        tables.append({
                            "id": f"p{pg_no:04d}_t{tbl_idx:02d}",
                            "page": pg_no,
                            "bbox": bbox_round(bbox=tbl_obj.bbox),
                            "coordinate_space": "displayed_page_top_left",
                            "engine": "pdfplumber.find_tables",
                            "row_count": len(tbl_rows),
                            "column_count": max((len(r) for r in tbl_rows), default=0),
                            "rows": tbl_rows,
                            "cells": [bbox_round(bbox=cell_box) if cell_box else None for row_obj in tbl_obj.rows for cell_box in row_obj.cells],
                            "header": None,
                            "source_line_ids": [],
                            "verification": "engine_extracted_requires_visual_check",
                        })
                    except Exception as exc:
                        warnings.append({"code": "table_extraction_error", "page": pg_no, "table_index": tbl_idx, "message": str(exc)})
    except Exception as exc:
        warnings.append({"code": "pdfplumber_error", "message": str(exc)})
    return tables, warnings


def box_center(box: Sequence[float]) -> tuple[float, float]:
    """Return geometric (cx, cy) midpoint of a [x0, y0, x1, y1] box."""
    return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)


def point_in_box(point: tuple[float, float], box: Sequence[float]) -> bool:
    """Return True if point lies inside or on the boundary of box."""
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def append_fallback_tables(tables: list[dict[str, Any]], fallback: Sequence[dict[str, Any]]) -> None:
    """Keep one candidate per region and stable page-local table IDs."""
    for cand_tbl in fallback:
        page_tbls = [tbl for tbl in tables if tbl["page"] == cand_tbl["page"]]
        cx0, cy0, cx1, cy1 = cand_tbl["bbox"]
        cand_area = max(0, cx1 - cx0) * max(0, cy1 - cy0)
        for cur_tbl in page_tbls:
            tx0, ty0, tx1, ty1 = cur_tbl["bbox"]
            inter_area = max(0, min(cx1, tx1) - max(cx0, tx0)) * max(0, min(cy1, ty1) - max(cy0, ty0))
            union_area = cand_area + max(0, tx1 - tx0) * max(0, ty1 - ty0) - inter_area
            if union_area and inter_area / union_area >= 0.85:
                # Preserve disagreement for human review instead of silently overwriting primary cells.
                if cur_tbl.get("rows") != cand_tbl.get("rows"):
                    cur_tbl["fallback_review_candidate"] = {
                        "engine": cand_tbl["engine"],
                        "bbox": cand_tbl["bbox"],
                        "rows": cand_tbl["rows"],
                    }
                break
        else:
            tables.append(dict(cand_tbl, id=f"p{cand_tbl['page']:04d}_t{len(page_tbls) + 1:02d}"))


def enrich_table_cells(tables: Sequence[dict[str, Any]], pages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Create explicit row/column cell records and map them to source lines."""
    warnings: list[dict[str, Any]] = []
    page_lookup = {pg["page"]: pg for pg in pages}
    for tbl in tables:
        pg_rec = page_lookup.get(tbl["page"])
        tbl_rows = tbl.get("rows") or []
        n_rows = len(tbl_rows)
        n_cols = max((len(r) for r in tbl_rows), default=0)
        flat_cells = tbl.get("cells") or []
        geom_complete = len(flat_cells) == n_rows * n_cols
        tbl["cell_mapping_complete"] = geom_complete
        tbl["cell_objects"] = []
        if not geom_complete:
            warnings.append({
                "code": "table_cell_geometry_unresolved",
                "page": tbl["page"],
                "table_id": tbl["id"],
                "message": "Flat cell geometry does not match the extracted matrix; values are retained but cell boxes require visual review.",
            })
        for r_idx, row_vals in enumerate(tbl_rows):
            for c_idx in range(n_cols):
                c_box = flat_cells[r_idx * n_cols + c_idx] if geom_complete else None
                c_val = row_vals[c_idx] if c_idx < len(row_vals) else None
                cell_line_ids: list[str] = []
                if pg_rec is not None and c_box:
                    cell_line_ids = [
                        ln["id"]
                        for blk in pg_rec["blocks"]
                        if blk["type"] == "text"
                        for ln in blk.get("lines", [])
                        if point_in_box(point=box_center(box=ln["bbox"]), box=c_box)
                    ]
                tbl["cell_objects"].append({
                    "row": r_idx + 1,
                    "column": c_idx + 1,
                    "value": c_val,
                    "is_null": c_val is None,
                    "bbox": c_box,
                    "source_line_ids": cell_line_ids,
                    "geometry_status": "engine_returned" if c_box else "unresolved",
                })
        if pg_rec is not None and not tbl.get("source_line_ids"):
            tbl["source_line_ids"] = [
                ln["id"]
                for blk in pg_rec["blocks"]
                if blk["type"] == "text"
                for ln in blk.get("lines", [])
                if point_in_box(point=box_center(box=ln["bbox"]), box=tbl["bbox"])
            ]
    return warnings


def table_error_pages(warnings: Sequence[dict[str, Any]]) -> set[int]:
    """Collect page numbers affected by table extraction errors."""
    return {
        int(warn["page"])
        for warn in warnings
        if warn.get("code") in ("table_extraction_error", "pdfplumber_error") and warn.get("page") is not None
    }


def projection_gaps(items: Sequence[dict[str, Any]], axis: int, minimum: float) -> list[tuple[float, float, float]]:
    """Compute whitespace gap intervals along the x (axis=0) or y (axis=1) projection."""
    lo_idx, hi_idx = (0, 2) if axis == 0 else (1, 3)
    spans = sorted((float(item["bbox"][lo_idx]), float(item["bbox"][hi_idx])) for item in items)
    if len(spans) < 2:
        return []
    gaps: list[tuple[float, float, float]] = []
    cur_end = spans[0][1]
    for seg_lo, seg_hi in spans[1:]:
        if seg_lo - cur_end >= minimum:
            gaps.append((cur_end, seg_lo, seg_lo - cur_end))
        cur_end = max(cur_end, seg_hi)
    return gaps


def interval_coverage(items: Sequence[dict[str, Any]], low: float, high: float) -> float:
    """Calculate the fraction of vertical interval [low, high] covered by items."""
    if high <= low or not items:
        return 0.0
    spans = sorted((max(low, float(item["bbox"][1])), min(high, float(item["bbox"][3]))) for item in items)
    covered_len = 0.0
    seg_lo, seg_hi = spans[0]
    for next_lo, next_hi in spans[1:]:
        if next_lo <= seg_hi:
            seg_hi = max(seg_hi, next_hi)
        else:
            covered_len += max(0.0, seg_hi - seg_lo)
            seg_lo, seg_hi = next_lo, next_hi
    covered_len += max(0.0, seg_hi - seg_lo)
    return min(1.0, covered_len / (high - low))


def typical_block_height(blocks: Sequence[dict[str, Any]]) -> float:
    """Return median text block height (defaulting to 12.0 points)."""
    heights = [float(blk["bbox"][3]) - float(blk["bbox"][1]) for blk in blocks if blk["type"] == "text"]
    return statistics.median(heights) if heights else 12.0


def reading_order_xy_cut(blocks: Sequence[dict[str, Any]], page_width: float, depth: int = 0) -> list[dict[str, Any]]:
    """Recursive XY-cut; vertical columns precede horizontal bands when supported.

    A vertical split must have substantial y coverage on both sides in tall regions,
    preventing isolated equation numbers from becoming a separate page column.
    """
    if len(blocks) <= 1 or depth > 40:
        return sorted(blocks, key=lambda blk: (blk["bbox"][1], blk["bbox"][0]))
    y_min = min(float(blk["bbox"][1]) for blk in blocks)
    y_max = max(float(blk["bbox"][3]) for blk in blocks)
    med_height = typical_block_height(blocks=blocks)
    x_gaps = projection_gaps(items=blocks, axis=0, minimum=max(10.0, page_width * 0.012))
    v_splits: list[tuple[float, float, list[dict[str, Any]], list[dict[str, Any]]]] = []
    for gap_lo, gap_hi, gap_w in x_gaps:
        cut_x = (gap_lo + gap_hi) / 2.0
        left_side = [blk for blk in blocks if box_center(box=blk["bbox"])[0] < cut_x]
        right_side = [blk for blk in blocks if box_center(box=blk["bbox"])[0] >= cut_x]
        if not left_side or not right_side:
            continue
        if y_max - y_min > 6.0 * med_height:
            cov_ratio = min(
                interval_coverage(items=left_side, low=y_min, high=y_max),
                interval_coverage(items=right_side, low=y_min, high=y_max),
            )
            if cov_ratio < 0.15:
                continue
        else:
            cov_ratio = 1.0
        v_splits.append((gap_w * max(0.05, cov_ratio), cut_x, left_side, right_side))

    y_gaps = projection_gaps(items=blocks, axis=1, minimum=max(3.0, med_height * 0.20))
    grid_like = bool(
        y_gaps
        and v_splits
        and max(float(blk["bbox"][2]) for blk in blocks) - min(float(blk["bbox"][0]) for blk in blocks) < page_width * 0.60
        and all(blk["type"] == "text" and len(blk.get("text", "").split()) <= 6 for blk in blocks)
        and any(re.search(r"\d", blk.get("text", "")) for blk in blocks)
    )
    if v_splits and not grid_like:
        _, _, left_side, right_side = max(v_splits, key=lambda cand: cand[0])
        return reading_order_xy_cut(blocks=left_side, page_width=page_width, depth=depth + 1) + reading_order_xy_cut(
            blocks=right_side, page_width=page_width, depth=depth + 1
        )
    if y_gaps:
        # Isolate spanning titles or captions before splitting whitespace inside columns.
        # Otherwise an unusually large paragraph gap can interleave two independent columns.
        wide_boxes = [blk["bbox"] for blk in blocks if blk["bbox"][2] - blk["bbox"][0] >= page_width * 0.72]
        wide_tops = {float(b[1]) for b in wide_boxes}
        wide_bottoms = {float(b[3]) for b in wide_boxes}
        boundary_gaps = [gap for gap in y_gaps if gap[0] in wide_bottoms or gap[1] in wide_tops]
        gap_lo, gap_hi, _ = max(boundary_gaps or y_gaps, key=lambda gap: gap[2])
        cut_y = (gap_lo + gap_hi) / 2.0
        top_part = [blk for blk in blocks if box_center(box=blk["bbox"])[1] < cut_y]
        bot_part = [blk for blk in blocks if box_center(box=blk["bbox"])[1] >= cut_y]
        if top_part and bot_part:
            return reading_order_xy_cut(blocks=top_part, page_width=page_width, depth=depth + 1) + reading_order_xy_cut(
                blocks=bot_part, page_width=page_width, depth=depth + 1
            )
    return sorted(blocks, key=lambda blk: (blk["bbox"][1], blk["bbox"][0]))


def normalized_running_text(text: str) -> str:
    """Normalize text for cross-page header/footer matching by folding digits and punctuation."""
    folded = unicodedata.normalize("NFKC", text).lower()
    folded = re.sub(r"\d+", "#", folded)
    return re.sub(r"\W+", "", folded, flags=re.UNICODE)


def block_font_size(block: dict[str, Any]) -> float | None:
    """Estimate a block's character-weighted median font size."""
    weighted_sizes = [
        (float(sp["size"]), nonempty_count(text=str(sp.get("text", ""))))
        for ln in block.get("lines", [])
        for sp in ln.get("spans", [])
        if as_float(raw_value=sp.get("size")) is not None and nonempty_count(text=str(sp.get("text", ""))) > 0
    ]
    if not weighted_sizes:
        return None
    expanded_sizes = [sz for sz, char_n in weighted_sizes for _ in range(min(char_n, 100))]
    return statistics.median(expanded_sizes) if expanded_sizes else None


def block_is_bold(block: dict[str, Any]) -> bool:
    """Return True if at least half of non-whitespace characters carry the bold flag."""
    all_spans = [sp for ln in block.get("lines", []) for sp in ln.get("spans", [])]
    total_chars = sum(nonempty_count(text=str(sp.get("text", ""))) for sp in all_spans)
    bold_chars = sum(nonempty_count(text=str(sp.get("text", ""))) for sp in all_spans if sp.get("bold"))
    return total_chars > 0 and bold_chars / total_chars >= 0.5


def formula_reasons(text: str) -> list[str]:
    """Identify heuristic signals suggesting a text line is a formula candidate."""
    stripped_txt = text.strip()
    if not stripped_txt or len(stripped_txt) > 240:
        return []
    signals: list[str] = []
    if re.search(r"(?:\(\s*\d+(?:[.-]\d+)*\s*\)|\[\s*\d+(?:[.-]\d+)*\s*\])\s*$", stripped_txt):
        signals.append("trailing_equation_number")
    if sum(ch in MATH_CHARS for ch in stripped_txt) >= 2:
        signals.append("multiple_math_glyphs")
    if "=" in stripped_txt and len(stripped_txt.split()) <= 30:
        signals.append("short_equality")
    return signals


def classify_blocks(pages: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Tag headers/footers, headings, titles, captions, footnotes, and formula/figure candidates."""
    formulas: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    margin_hits: dict[tuple[str, str], set[int]] = {}

    for pg in pages:
        pg_w, pg_h = float(pg["width"]), float(pg["height"])
        for blk in pg["blocks"]:
            if blk["type"] != "text" or not blk["text"].strip():
                continue
            _, cy = box_center(box=blk["bbox"])
            zone = "header" if cy < pg_h * 0.09 else "footer" if cy > pg_h * 0.91 else "body"
            if zone != "body":
                margin_key = (zone, normalized_running_text(text=blk["text"]))
                if margin_key[1]:
                    margin_hits.setdefault(margin_key, set()).add(pg["page"])
            blk["layout_region"] = zone
            blk["font_size"] = block_font_size(block=blk)
            blk["bold_fraction_based"] = block_is_bold(block=blk)
            blk["exclude_from_body"] = False

    for (zone, norm_str), hit_pages in margin_hits.items():
        if len(hit_pages) < 2 or len(norm_str) < 2:
            continue
        for pg in pages:
            if pg["page"] not in hit_pages:
                continue
            for blk in pg["blocks"]:
                if blk["type"] != "text":
                    continue
                if blk.get("layout_region") == zone and normalized_running_text(text=blk["text"]) == norm_str:
                    blk["role"] = zone
                    blk["exclude_from_body"] = True
                    blk["role_basis"] = "repeated_running_text"

    font_sizes = [blk["font_size"] for pg in pages for blk in pg["blocks"] if blk.get("font_size")]
    median_font_sz = statistics.median(font_sizes) if font_sizes else None

    for pg in pages:
        pg_w, pg_h = float(pg["width"]), float(pg["height"])
        top_body_y = min(
            (float(cand["bbox"][1]) for cand in pg["blocks"] if cand["type"] == "text" and not cand.get("exclude_from_body")),
            default=0.0,
        )
        for blk in pg["blocks"]:
            if blk["type"] == "image":
                figures.append({"id": blk["id"], "page": pg["page"], "kind": "embedded_image", "bbox": blk["bbox"], "caption_id": None})
                continue
            blk_txt = blk["text"].strip()
            if not blk_txt or blk.get("exclude_from_body"):
                continue
            zone = blk.get("layout_region")
            if zone in ("header", "footer") and PAGE_NUMBER_RE.match(blk_txt):
                blk["role"] = zone
                blk["exclude_from_body"] = True
                blk["role_basis"] = "page_number_pattern"
                continue
            blk_sz = blk.get("font_size")
            cx, cy = box_center(box=blk["bbox"])
            n_words = len(blk_txt.split())
            std_heading = bool(HEADING_RE.match(blk_txt))
            num_match = NUMBERED_HEADING_RE.match(blk_txt.replace("\n", " "))
            num_heading = bool(num_match and n_words <= 14 and not blk_txt.endswith((".", ";", ",")))
            large_heading = bool(blk_sz and median_font_sz and blk_sz >= median_font_sz * 1.15 and len(blk_txt) <= 160 and len(blk["lines"]) <= 3)

            if pg["page"] == 1 and abs(float(blk["bbox"][1]) - top_body_y) <= max(4.0, pg_h * 0.01) and cy < pg_h * 0.25 and len(blk_txt) <= 180 and not std_heading:
                is_centered = abs(cx - pg_w / 2.0) < pg_w * 0.18
                if (blk_sz and median_font_sz and blk_sz >= median_font_sz * 1.25) or (blk_sz is None and is_centered and blk["bbox"][0] > pg_w * 0.10):
                    blk["role"] = "title"
                    blk["heading_level"] = 0
                    blk["role_basis"] = "first_page_prominent_title_candidate"
                    continue
            if CAPTION_RE.match(blk_txt):
                blk["role"] = "caption"
                blk["role_basis"] = "caption_prefix"
                figures.append({"id": f"{blk['id']}_caption", "page": pg["page"], "kind": "caption", "bbox": blk["bbox"], "text": blk["text"], "source_block_id": blk["id"]})
                continue
            if std_heading or num_heading or large_heading:
                blk["role"] = "heading"
                blk["role_basis"] = "heading_text_or_font_candidate"
                if num_match:
                    num_prefix = num_match.group(1)
                    blk["heading_level"] = num_prefix.count(".") + 1 if num_prefix[0].isdigit() else 1
                else:
                    blk["heading_level"] = 1
                continue
            if blk_sz and median_font_sz and blk_sz < median_font_sz * 0.85 and cy > pg_h * 0.65:
                blk["role"] = "footnote_candidate"
                blk["role_basis"] = "small_low_page_text"
            for ln in blk["lines"]:
                det_reasons = formula_reasons(text=ln["text"])
                if det_reasons:
                    formulas.append({
                        "id": f"{ln['id']}_formula",
                        "page": pg["page"],
                        "bbox": ln["bbox"],
                        "source_block_id": blk["id"],
                        "source_line_id": ln["id"],
                        "text": ln["text"],
                        "spans": ln["spans"],
                        "detection": det_reasons,
                        "verification": "candidate_only_compare_with_rendered_pdf",
                    })

        # Associate captions with the nearest image without claiming semantic identity.
        pg_images = [fig for fig in figures if fig["page"] == pg["page"] and fig["kind"] == "embedded_image"]
        pg_captions = [fig for fig in figures if fig["page"] == pg["page"] and fig["kind"] == "caption"]
        for cap_item in pg_captions:
            if not pg_images:
                continue
            cap_center = box_center(box=cap_item["bbox"])
            nearest_img = min(
                pg_images,
                key=lambda img: abs(box_center(box=img["bbox"])[0] - cap_center[0])
                + min(abs(img["bbox"][1] - cap_item["bbox"][3]), abs(cap_item["bbox"][1] - img["bbox"][3])),
            )
            cap_item["nearest_image_id"] = nearest_img["id"]
    return formulas, figures


def assign_reading_order_and_sections(pages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order eligible blocks per page and propagate hierarchical section paths."""
    sections: list[dict[str, Any]] = []
    sec_stack: list[str] = []
    for pg in pages:
        body_blocks = [blk for blk in pg["blocks"] if not blk.get("exclude_from_body", False)]
        sorted_blocks = reading_order_xy_cut(blocks=body_blocks, page_width=float(pg["width"]))
        pg["reading_order"] = [blk["id"] for blk in sorted_blocks]
        for order_idx, blk in enumerate(sorted_blocks):
            blk["reading_order"] = order_idx
        sec_stack = list(sec_stack)
        blk_map = {blk["id"]: blk for blk in pg["blocks"]}
        for blk_id in pg["reading_order"]:
            blk = blk_map[blk_id]
            if blk.get("role") == "heading":
                hdr_lvl = max(1, int(blk.get("heading_level", 1)))
                sec_stack = sec_stack[: hdr_lvl - 1] + [blk["text"].replace("\n", " ").strip()]
                sections.append({
                    "id": f"{blk['id']}_section",
                    "page": pg["page"],
                    "source_block_id": blk["id"],
                    "title": blk["text"],
                    "level": hdr_lvl,
                    "path": sec_stack.copy(),
                    "bbox": blk["bbox"],
                    "verification": "heading_candidate",
                })
            blk["section_path"] = sec_stack.copy()
            if sec_stack and re.search(r"references|bibliography|参考文献", sec_stack[-1], re.I) and blk.get("role") == "body":
                blk["role"] = "reference"
                blk["role_basis"] = "within_detected_reference_section"
    return sections


def tesseract_languages(executable: str) -> list[str]:
    """List installed Tesseract OCR language packs."""
    try:
        proc = subprocess.run([executable, "--list-langs"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    return [ln.strip() for ln in proc.stdout.splitlines()[1:] if ln.strip() and not ln.startswith("List of")]


def render_page(pdf_path: Path, page_number: int, dpi: int, destination: Path, fitz: Any | None) -> Path:
    """Rasterize one physical PDF page to PNG via pdftoppm or PyMuPDF."""
    png_path = destination / "page.png"
    pdftoppm_exe = shutil.which("pdftoppm")
    if pdftoppm_exe:
        img_prefix = destination / "page"
        proc = subprocess.run(
            [pdftoppm_exe, "-f", str(page_number), "-l", str(page_number), "-r", str(dpi), "-png", "-singlefile", str(pdf_path), str(img_prefix)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            check=False,
        )
        if proc.returncode != 0 or not png_path.exists():
            raise ParseError(f"pdftoppm failed for page {page_number}: {(proc.stderr or proc.stdout).strip()}", 5)
        return png_path
    if fitz is not None:
        try:
            pdf_doc = fitz.open(str(pdf_path))
            try:
                pg_obj = pdf_doc.load_page(page_number - 1)
                pixmap = pg_obj.get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
                pixmap.save(str(png_path))
            finally:
                pdf_doc.close()
        except Exception as exc:
            raise ParseError(f"PyMuPDF rendering failed for page {page_number}: {exc}", 5) from exc
        return png_path
    raise ParseError("Neither pdftoppm nor PyMuPDF is available to render OCR pages.", 3)


def parse_tesseract_tsv(text: str, page_number: int, dpi: int) -> list[dict[str, Any]]:
    """Convert Tesseract TSV output into structured OCR blocks with PDF-point bounding boxes."""
    tsv_reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    line_words: dict[tuple[int, int, int, int], list[dict[str, Any]]] = {}
    seq_idx = 0
    for row in tsv_reader:
        if row.get("level") != "5" or not (row.get("text") or "").strip():
            continue
        try:
            line_key = (int(row["page_num"]), int(row["block_num"]), int(row["par_num"]), int(row["line_num"]))
            px_left, px_top = float(row["left"]), float(row["top"])
            px_w, px_h = float(row["width"]), float(row["height"])
            conf_val = float(row.get("conf", -1))
        except (KeyError, TypeError, ValueError):
            continue
        pt_scale = 72.0 / dpi
        line_words.setdefault(line_key, []).append({
            "text": row["text"],
            "bbox": bbox_round(bbox=[px_left * pt_scale, px_top * pt_scale, (px_left + px_w) * pt_scale, (px_top + px_h) * pt_scale]),
            "confidence": conf_val if conf_val >= 0 else None,
            "pixel_bbox": [px_left, px_top, px_w, px_h],
            "sequence": seq_idx,
        })
        seq_idx += 1

    para_groups: dict[tuple[int, int], list[tuple[tuple[int, int, int, int], list[dict[str, Any]]]]] = {}
    for line_key, words in line_words.items():
        para_groups.setdefault((line_key[1], line_key[2]), []).append((line_key, words))

    blocks: list[dict[str, Any]] = []
    for grp_key in sorted(para_groups):
        blk_id = f"p{page_number:04d}_ocr_b{len(blocks) + 1:03d}"
        blk_rec: dict[str, Any] = {"id": blk_id, "type": "text", "source": "tesseract_ocr", "role": "body", "lines": []}
        for line_key, words in sorted(para_groups[grp_key], key=lambda item: item[0]):
            ordered_words = sorted(words, key=lambda wd: wd["sequence"])
            wd_confs = [wd["confidence"] for wd in ordered_words if wd["confidence"] is not None]
            blk_rec["lines"].append({
                "id": f"{blk_id}_l{len(blk_rec['lines']) + 1:02d}",
                "bbox": bbox_round(bbox=bbox_union(boxes=[wd["bbox"] for wd in ordered_words])),
                "text": join_sequenced_words(words=ordered_words),
                "spans": [
                    {"text": wd["text"], "bbox": wd["bbox"], "font": None, "size": None, "kind": "ocr_word", "confidence": wd["confidence"]}
                    for wd in ordered_words
                ],
                "confidence": round(statistics.mean(wd_confs), 3) if wd_confs else None,
                "ocr_order": list(line_key),
                "dir": None,
                "wmode": None,
            })
        blk_rec["bbox"] = bbox_round(bbox=bbox_union(boxes=[ln["bbox"] for ln in blk_rec["lines"]]))
        blk_rec["text"] = "\n".join(ln["text"] for ln in blk_rec["lines"])
        blk_rec["character_count"] = nonempty_count(text=blk_rec["text"])
        ln_confs = [ln["confidence"] for ln in blk_rec["lines"] if ln["confidence"] is not None]
        blk_rec["confidence"] = round(statistics.mean(ln_confs), 3) if ln_confs else None
        blocks.append(blk_rec)
    return blocks


def apply_ocr(
    pdf_path: Path,
    pages: Sequence[dict[str, Any]],
    candidates: Sequence[int],
    language: str,
    dpi: int,
    fitz: Any | None,
    temporary_root: Path,
) -> list[dict[str, Any]]:
    """Run Tesseract OCR on candidate low-text/malformed pages while preserving original text blocks."""
    warnings: list[dict[str, Any]] = []
    if not candidates:
        return warnings
    target_pages = set(candidates)
    for pg in pages:
        if pg["page"] in target_pages:
            pg["ocr_status"] = "candidate"
    tesseract_exe = shutil.which("tesseract")
    if not tesseract_exe:
        for pg in pages:
            if pg["page"] in target_pages:
                pg["ocr_status"] = "unavailable"
        return [{
            "code": "ocr_unavailable",
            "pages": list(candidates),
            "message": "Pages need OCR or visual inspection, but the Tesseract executable was not found; no OCR attempt was made.",
        }]
    installed_langs = tesseract_languages(executable=tesseract_exe)
    req_langs = language.split("+")
    missing_langs = [lang for lang in req_langs if installed_langs and lang not in installed_langs]
    if missing_langs:
        for pg in pages:
            if pg["page"] in target_pages:
                pg["ocr_status"] = "language_unavailable"
        return [{"code": "ocr_language_unavailable", "pages": list(candidates), "missing_languages": missing_langs, "available_languages": installed_langs}]

    err_count = 0
    for pg in pages:
        if pg["page"] not in target_pages or pg.get("ocr_status") != "candidate":
            continue
        pg["ocr_status"] = "attempted"
        orig_blocks = pg["blocks"]
        orig_text_blocks = [blk for blk in orig_blocks if blk["type"] == "text"]
        img_blocks = [blk for blk in orig_blocks if blk["type"] == "image"]
        try:
            ocr_work_dir = temporary_root / "ocr_pages" / f"page_{pg['page']:04d}"
            ocr_work_dir.mkdir(parents=True, exist_ok=True)
            png_file = render_page(pdf_path=pdf_path, page_number=pg["page"], dpi=dpi, destination=ocr_work_dir, fitz=fitz)
            proc = subprocess.run(
                [tesseract_exe, str(png_file), "stdout", "-l", language, "--psm", "3", "tsv"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                check=False,
            )
            if proc.returncode != 0:
                raise ParseError((proc.stderr or proc.stdout or "Tesseract failed").strip(), 5)
            ocr_blocks = parse_tesseract_tsv(text=proc.stdout, page_number=pg["page"], dpi=dpi)
            pg["original_text_character_count"] = pg.get("character_count", 0)
            pg["original_text_blocks_preserved"] = orig_text_blocks
            if not ocr_blocks:
                pg["blocks"] = orig_blocks
                pg["character_count"] = sum(blk["character_count"] for blk in orig_text_blocks)
                pg["extraction"] = "text" if orig_text_blocks else "ocr_empty"
                pg["ocr_status"] = "empty"
                warnings.append({"code": "ocr_empty", "page": pg["page"], "message": "OCR returned no words; original blocks remain active and the page may be blank or unreadable."})
            else:
                pg["blocks"] = ocr_blocks + img_blocks
                pg["character_count"] = sum(blk["character_count"] for blk in ocr_blocks)
                pg["extraction"] = "ocr"
                pg["active_text_source"] = "tesseract_ocr"
                pg["ocr_status"] = "succeeded"
                low_conf_ids = [blk["id"] for blk in ocr_blocks if blk.get("confidence") is not None and blk["confidence"] < 60]
                if low_conf_ids:
                    warnings.append({"code": "ocr_low_confidence", "page": pg["page"], "blocks": low_conf_ids})
        except (OSError, subprocess.SubprocessError, ParseError) as exc:
            pg["ocr_status"] = "failed"
            err_count += 1
            warnings.append({"code": "ocr_failed", "page": pg["page"], "message": str(exc)})
        write_json(path=temporary_root / "ocr_checkpoint.json", value={"schema_version": "1.0", "status": "partial", "pages": list(pages)})
        if err_count >= 2:
            skipped_pages: list[int] = []
            for rem_pg in pages:
                if rem_pg["page"] in target_pages and rem_pg.get("ocr_status") == "candidate":
                    rem_pg["ocr_status"] = "skipped_after_repeated_failures"
                    skipped_pages.append(rem_pg["page"])
            warnings.append({"code": "ocr_aborted_after_failures", "pages": skipped_pages, "message": "OCR stopped after two page failures; remaining candidate pages were not attempted."})
            break
    return warnings


def replacement_glyph_warnings(pages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect replacement (U+FFFD) or NUL characters remaining in parsed text lines."""
    warnings: list[dict[str, Any]] = []
    for pg in pages:
        corrupt_line_ids = [
            ln["id"]
            for blk in pg["blocks"]
            if blk["type"] == "text"
            for ln in blk.get("lines", [])
            if "\ufffd" in ln["text"] or "\x00" in ln["text"]
        ]
        if corrupt_line_ids:
            warnings.append({"code": "replacement_or_null_glyph", "page": pg["page"], "lines": corrupt_line_ids})
    return warnings


def table_caption_pages(pages: Sequence[dict[str, Any]]) -> list[int]:
    """Return physical page numbers containing table caption blocks."""
    return [
        pg["page"]
        for pg in pages
        for blk in pg["blocks"]
        if blk["type"] == "text" and re.match(r"^\s*(?:table|表)\s*[S]?\d+", blk["text"], re.I)
    ]


def table_caption_deficit_pages(pages: Sequence[dict[str, Any]], tables: Sequence[dict[str, Any]]) -> list[int]:
    """Identify pages where detected table count is lower than detected table caption count."""
    cap_counts: dict[int, int] = {}
    for pg_no in table_caption_pages(pages=pages):
        cap_counts[pg_no] = cap_counts.get(pg_no, 0) + 1
    tbl_counts: dict[int, int] = {}
    for tbl in tables:
        pg_no = int(tbl["page"])
        tbl_counts[pg_no] = tbl_counts.get(pg_no, 0) + 1
    return sorted(pg_no for pg_no, count in cap_counts.items() if tbl_counts.get(pg_no, 0) < count)


def markdown_escape_cell(value: Any) -> str:
    """Format one table cell for Markdown output while distinguishing None as <null>."""
    if value is None:
        return "<null>"
    return str(value).replace("|", "\\|").replace("\r", "").replace("\n", "<br>")


def tables_markdown(tables: Sequence[dict[str, Any]]) -> str:
    """Render extracted table matrices into auditable Markdown."""
    md_lines = [
        "# Extracted tables",
        "",
        "Column labels below are generic unless supplied by the PDF metadata; the first extracted row is not assumed to be a header. `<null>` is a JSON null marker, not source text; an empty Markdown cell represents an empty string.",
        "",
    ]
    if not tables:
        md_lines.extend(["No table structure was extracted. Inspect `qc_report.json` and the rendered PDF before concluding that no tables exist.", ""])
    for tbl in tables:
        md_lines.extend([
            f"## {tbl['id']} — PDF page {tbl['page']}",
            "",
            f"<!-- bbox: {tbl['bbox']}; engine: {tbl['engine']}; verification: {tbl['verification']} -->",
            "",
        ])
        tbl_rows = tbl.get("rows") or []
        n_cols = max((len(r) for r in tbl_rows), default=0)
        if not tbl_rows or n_cols == 0:
            md_lines.extend(["No cell matrix returned.", ""])
            continue
        md_lines.append("| " + " | ".join(f"Column {col_idx + 1}" for col_idx in range(n_cols)) + " |")
        md_lines.append("| " + " | ".join("---" for _ in range(n_cols)) + " |")
        for row_vals in tbl_rows:
            padded_row = list(row_vals) + [None] * (n_cols - len(row_vals))
            md_lines.append("| " + " | ".join(markdown_escape_cell(value=cell) for cell in padded_row) + " |")
        md_lines.append("")
    return "\n".join(md_lines)


def document_markdown(document: dict[str, Any]) -> str:
    """Render reading-ordered document blocks into Markdown while isolating headers and footers."""
    md_lines = [
        f"# Source-anchored extraction: {document['source']['file_name']}",
        "",
        f"<!-- source_sha256: {document['source']['sha256']}; backend: {document['source']['backend']} -->",
        "",
        "Raw line glyphs and coordinates are authoritative in `document.json`. Markdown headings and roles are parser inferences. Headers and footers are listed separately from body text.",
        "",
    ]
    margin_lines: list[str] = []
    for pg in document["pages"]:
        md_lines.extend([f"<!-- PDF page {pg['page']} -->", f"## PDF page {pg['page']}", ""])
        blk_map = {blk["id"]: blk for blk in pg["blocks"]}
        for blk_id in pg["reading_order"]:
            blk = blk_map[blk_id]
            md_lines.append(f"<!-- {blk['id']} | bbox: {blk['bbox']} | role: {blk.get('role', 'body')} -->")
            if blk["type"] == "image":
                md_lines.extend([f"**Embedded image `{blk['id']}`** (bbox `{blk['bbox']}`; no semantic interpretation applied).", ""])
                continue
            blk_txt = blk["text"]
            blk_role = blk.get("role")
            if blk_role == "title":
                md_lines.append("# " + blk_txt.replace("\n", " "))
            elif blk_role == "heading":
                md_lvl = min(6, max(2, int(blk.get("heading_level", 1)) + 1))
                md_lines.append("#" * md_lvl + " " + blk_txt.replace("\n", " "))
            else:
                md_lines.append("  \n".join(blk_txt.splitlines()))
            md_lines.append("")
        for blk in pg["blocks"]:
            if blk.get("exclude_from_body") and blk["type"] == "text":
                margin_lines.append(f"- PDF page {pg['page']}, {blk['id']}, {blk['role']}, bbox `{blk['bbox']}`: {blk['text']}")
    md_lines.extend(["## Detected headers and footers", ""])
    md_lines.extend(margin_lines or ["None detected. This does not prove that none are present.", ""])
    return "\n".join(md_lines)


def make_manifest(output_directory: Path, source_sha256: str) -> dict[str, Any]:
    """Build SHA-256 manifest across all generated artifacts in output_directory."""
    artifact_hashes: dict[str, Any] = {}
    for fname in ("document.json", "document.md", "tables.json", "tables.md", "formulas.json", "figures.json", "sections.json", "qc_report.json", "bbox.xhtml"):
        fpath = output_directory / fname
        if fpath.exists():
            artifact_hashes[fname] = {"bytes": fpath.stat().st_size, "sha256": sha256_file(path=fpath)}
    return {"schema_version": "1.0", "parser_version": VERSION, "source_sha256": source_sha256, "files": artifact_hashes}


def parse_pdf(arguments: argparse.Namespace) -> dict[str, Any]:
    """Run deterministic PDF extraction, table discovery, optional OCR, and layout classification."""
    pdf_path = Path(arguments.input).expanduser().resolve()
    if not pdf_path.is_file():
        raise ParseError(f"Input PDF does not exist or is not a file: {pdf_path}", 2)
    if pdf_path.suffix.lower() != ".pdf":
        raise ParseError("Input must have a .pdf extension; inspect mismatched files manually rather than guessing.", 2)
    out_dir = Path(arguments.output).expanduser().resolve()
    if out_dir.exists() and any(out_dir.iterdir()):
        raise ParseError("Use a fresh empty output directory; refusing to mix prior extraction artifacts with this run.", 2)
    out_dir.mkdir(parents=True, exist_ok=True)
    source_sha256 = sha256_file(path=pdf_path)

    fitz_mod = import_pymupdf() if arguments.backend in ("auto", "pymupdf") else None
    warnings: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    if arguments.backend == "pymupdf" and fitz_mod is None:
        raise ParseError("PyMuPDF backend was requested but neither pymupdf nor fitz is installed.", 3)
    pdftotext_exe = shutil.which("pdftotext")
    if fitz_mod is not None:
        pages, source_meta, tables, backend_warnings = extract_with_pymupdf(
            pdf_path=pdf_path,
            fitz=fitz_mod,
            first_page=arguments.first_page,
            last_page=arguments.last_page,
            extract_tables=not arguments.no_tables,
        )
        warnings.extend(backend_warnings)
    elif arguments.backend in ("auto", "pdftotext") and pdftotext_exe:
        pages, source_meta, backend_warnings = extract_with_pdftotext(
            pdf_path=pdf_path,
            executable=pdftotext_exe,
            first_page=arguments.first_page,
            last_page=arguments.last_page,
            temporary_root=out_dir,
        )
        warnings.extend(backend_warnings)
    elif arguments.backend == "pdftotext":
        raise ParseError("pdftotext backend was requested but the executable was not found on PATH.", 3)
    else:
        raise ParseError("No PDF text backend is available. Install PyMuPDF or provide Poppler pdftotext on PATH.", 3)

    source_meta.update({"file_name": pdf_path.name, "sha256": source_sha256, "parser_version": VERSION})
    if arguments.last_page is not None and (not pages or pages[-1]["page"] < arguments.last_page):
        warnings.append({
            "code": "requested_page_range_truncated",
            "requested_last_page": arguments.last_page,
            "actual_last_page": pages[-1]["page"] if pages else None,
            "message": "Requested page range was not fully present; do not report full requested coverage.",
        })
    if source_meta["backend"] == "pdftotext_bbox_layout":
        warnings.append({
            "code": "backend_structure_limits",
            "message": "Poppler word boxes do not provide embedded-image inventory, font metrics, or original rotation flags; empty arrays do not establish absence.",
        })

    write_json(
        path=out_dir / "extraction_checkpoint.json",
        value={"schema_version": "1.0", "status": "partial", "source": source_meta, "pages": pages, "tables": tables, "warnings": warnings},
    )

    if not arguments.no_tables:
        covered_pages = {int(tbl["page"]) for tbl in tables}
        if not tables:
            fallback_pages = [pg["page"] for pg in pages]
        else:
            fallback_pages = sorted(set(table_caption_deficit_pages(pages=pages, tables=tables)) | (table_error_pages(warnings=warnings) - covered_pages))
        plumber_tables, plumber_warnings = extract_with_pdfplumber(pdf_path=pdf_path, page_numbers=fallback_pages)
        append_fallback_tables(tables=tables, fallback=plumber_tables)
        warnings.extend(
            {
                "code": "table_engine_disagreement",
                "page": tbl["page"],
                "table_id": tbl["id"],
                "message": "Two engines disagree on one table region. Review both grids against the PDF.",
            }
            for tbl in tables
            if "fallback_review_candidate" in tbl
        )
        warnings.extend(plumber_warnings)
        warnings.extend(enrich_table_cells(tables=tables, pages=pages))

    low_text_pages = [pg["page"] for pg in pages if pg.get("character_count", 0) < arguments.ocr_threshold]
    malformed_pages = [
        pg["page"]
        for pg in pages
        if any("\ufffd" in ln["text"] or "\x00" in ln["text"] for blk in pg["blocks"] if blk["type"] == "text" for ln in blk.get("lines", []))
    ]
    ocr_candidates = sorted(set(low_text_pages + malformed_pages))
    if arguments.ocr == "always":
        ocr_candidates = [pg["page"] for pg in pages]
    if arguments.ocr == "never":
        if ocr_candidates:
            for pg in pages:
                if pg["page"] in ocr_candidates:
                    pg["ocr_status"] = "disabled"
            warnings.append({"code": "ocr_disabled", "pages": ocr_candidates, "message": "Low-text or malformed pages were not OCR processed."})
    else:
        warnings.extend(
            apply_ocr(
                pdf_path=pdf_path,
                pages=pages,
                candidates=ocr_candidates,
                language=arguments.ocr_lang,
                dpi=arguments.dpi,
                fitz=fitz_mod,
                temporary_root=out_dir,
            )
        )

    formulas, figures = classify_blocks(pages=pages)
    sections = assign_reading_order_and_sections(pages=pages)
    warnings.extend(replacement_glyph_warnings(pages=pages))
    deficit_pages = table_caption_deficit_pages(pages=pages, tables=tables)
    if deficit_pages and not arguments.no_tables:
        warnings.append({
            "code": "table_caption_without_structure",
            "pages": deficit_pages,
            "message": "Table captions were found but no structural table engine returned cells. Render and transcribe required tables with explicit verification.",
        })

    source_meta.update({"file_name": pdf_path.name, "sha256": source_sha256, "parser_version": VERSION})
    doc_payload = {"schema_version": "1.0", "source": source_meta, "pages": pages, "tables": [tbl["id"] for tbl in tables]}
    write_json(path=out_dir / "document.json", value=doc_payload)
    (out_dir / "document.md").write_text(document_markdown(document=doc_payload), encoding="utf-8")
    write_json(path=out_dir / "tables.json", value=tables)
    (out_dir / "tables.md").write_text(tables_markdown(tables=tables), encoding="utf-8")
    write_json(path=out_dir / "formulas.json", value=formulas)
    write_json(path=out_dir / "figures.json", value=figures)
    write_json(path=out_dir / "sections.json", value=sections)

    partial_codes = {
        "ocr_unavailable", "ocr_language_unavailable", "ocr_failed", "ocr_disabled", "ocr_empty", "ocr_aborted_after_failures",
        "page_text_error", "table_caption_without_structure", "table_extraction_error", "pdfplumber_error",
        "table_cell_geometry_unresolved", "replacement_or_null_glyph", "image_extraction_error",
        "requested_page_range_truncated", "table_engine_disagreement",
    }
    status = "partial" if any(warn.get("code") in partial_codes for warn in warnings) else "success"
    if any(pg.get("character_count", 0) == 0 for pg in pages):
        status = "partial"
    if not any(pg.get("character_count", 0) for pg in pages):
        status = "partial"
        warnings.append({"code": "no_extracted_text", "message": "No text was recovered on any selected page; do not infer document content from its filename."})

    qc_report = {
        "schema_version": "1.0",
        "status": status,
        "status_meaning": "Extraction completeness only; do not copy this field to the final task status without completing task-specific visual checks.",
        "source_sha256": source_sha256,
        "pages_selected": [pg["page"] for pg in pages],
        "requested_page_range": {"first": arguments.first_page, "last": arguments.last_page},
        "backend_capabilities": {
            "embedded_image_inventory": source_meta["backend"] == "pymupdf",
            "font_metrics": source_meta["backend"] == "pymupdf",
            "structure_requires_visual_check": True,
        },
        "pages_with_text": [pg["page"] for pg in pages if pg.get("character_count", 0) > 0],
        "low_text_pages": low_text_pages,
        "ocr_candidate_pages": ocr_candidates,
        "ocr_attempted_pages": [pg["page"] for pg in pages if pg.get("ocr_status") in ("attempted", "succeeded", "empty", "failed")],
        "ocr_succeeded_pages": [pg["page"] for pg in pages if pg.get("ocr_status") == "succeeded"],
        "ocr_empty_pages": [pg["page"] for pg in pages if pg.get("ocr_status") == "empty"],
        "ocr_failed_pages": [pg["page"] for pg in pages if pg.get("ocr_status") == "failed"],
        "ocr_unattempted_pages": [pg["page"] for pg in pages if pg.get("ocr_status") in ("candidate", "unavailable", "language_unavailable", "disabled", "skipped_after_repeated_failures")],
        "ocr_pages": [pg["page"] for pg in pages if pg.get("extraction") == "ocr"],
        "empty_or_unreadable_pages": [pg["page"] for pg in pages if pg.get("character_count", 0) == 0],
        "table_count": len(tables),
        "formula_candidate_count": len(formulas),
        "figure_and_caption_record_count": len(figures),
        "section_candidate_count": len(sections),
        "warnings": warnings,
        "required_human_checks": [
            "Render pages relevant to the task and compare reading order, headings, special glyphs, superscripts/subscripts, tables, and captions.",
            "Treat formula records as candidates until visually compared with the PDF.",
            "Treat table cells as unverified until row/column membership and merged cells are checked.",
            "Do not equate a low-text page with a blank page unless its rendering is inspected.",
        ],
    }
    write_json(path=out_dir / "qc_report.json", value=qc_report)
    write_json(path=out_dir / "manifest.json", value=make_manifest(output_directory=out_dir, source_sha256=source_sha256))
    return {
        "status": status,
        "output_directory": str(out_dir),
        "source_sha256": source_sha256,
        "backend": source_meta["backend"],
        "pages": len(pages),
        "tables": len(tables),
        "formula_candidates": len(formulas),
        "warnings": len(warnings),
    }


def build_argument_parser() -> argparse.ArgumentParser:
    """Build the CLI parser for deterministic PDF extraction."""
    cli_parser = argparse.ArgumentParser(description=__doc__)
    cli_parser.add_argument("--input", required=True, help="Path to the source PDF")
    cli_parser.add_argument("--output", required=True, help="Directory for structured extraction artifacts")
    cli_parser.add_argument("--backend", choices=("auto", "pymupdf", "pdftotext"), default="auto")
    cli_parser.add_argument("--first-page", type=int, default=1, help="One-based first PDF page (default: 1)")
    cli_parser.add_argument("--last-page", type=int, default=None, help="One-based inclusive last PDF page")
    cli_parser.add_argument("--ocr", choices=("auto", "always", "never"), default="auto")
    cli_parser.add_argument("--ocr-lang", default="eng", help="Tesseract language expression, e.g. eng or chi_sim+eng")
    cli_parser.add_argument("--ocr-threshold", type=int, default=20, help="Attempt OCR below this many non-whitespace characters per page")
    cli_parser.add_argument("--dpi", type=int, default=220, help="Rasterization resolution for OCR")
    cli_parser.add_argument("--no-tables", action="store_true", help="Skip structural table detection")
    return cli_parser


def main(argv: Sequence[str] | None = None) -> int:
    cli_parser = build_argument_parser()
    cli_args = cli_parser.parse_args(argv)
    if cli_args.first_page < 1 or (cli_args.last_page is not None and cli_args.last_page < cli_args.first_page):
        cli_parser.error("Require 1 <= first-page <= last-page.")
    if cli_args.dpi < 72 or cli_args.dpi > 600:
        cli_parser.error("OCR DPI must be between 72 and 600.")
    if cli_args.ocr_threshold < 0:
        cli_parser.error("OCR threshold must be nonnegative.")
    try:
        summary = parse_pdf(arguments=cli_args)
    except ParseError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return exc.code
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": f"Unexpected parser failure: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 5
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
