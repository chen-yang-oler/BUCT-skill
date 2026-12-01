"""Extract source-anchored PDF lines and ruled tables with two-column reading order."""

import argparse
from bisect import bisect_right
from itertools import groupby
import json
from pathlib import Path
import re
import sys


MIN_GUTTER_RATIO = 0.012


def line_bands(words, tolerance=2.5):
    """Group extracted word tokens into horizontal line bands sorted left-to-right."""
    row_bands = []
    ordered_tokens = sorted(words, key=lambda tok: (tok["top"], tok["x0"]))
    for tok in ordered_tokens:
        if not row_bands or tok["top"] - row_bands[-1][0]["top"] > tolerance:
            row_bands.append([])
        row_bands[-1].append(tok)
    return [sorted(band, key=lambda tok: tok["x0"]) for band in row_bands]


def split_band(words, boundary, minimum_gap):
    """Partition a single line band into left and right column tokens across boundary."""
    left_tokens = [tok for tok in words if tok["x1"] <= boundary]
    right_tokens = [tok for tok in words if tok["x0"] >= boundary]
    if len(left_tokens) + len(right_tokens) != len(words):
        return None
    if (
        left_tokens
        and right_tokens
        and min(tok["x0"] for tok in right_tokens) - max(tok["x1"] for tok in left_tokens) < minimum_gap
    ):
        return None
    return left_tokens, right_tokens


def infer_boundary(bands, width, left_edge):
    """Infer a two-column vertical split coordinate from aligned or staggered line tracks."""
    mid_x = left_edge + width / 2
    gutter_w = width * MIN_GUTTER_RATIO
    best_split = (0, 0.0, mid_x)
    for pct in range(42, 59):
        split_x = left_edge + width * pct / 100
        matched_rows = 0
        for row in bands:
            col_pair = split_band(words=row, boundary=split_x, minimum_gap=gutter_w)
            if col_pair is not None and all(len(col) >= 2 for col in col_pair):
                matched_rows += 1
        best_split = max(best_split, (matched_rows, -abs(split_x - mid_x), split_x))
    if best_split[0] >= 4:
        return best_split[2]

    # When two columns have staggered baselines, look for parallel tracks of sufficiently
    # wide lines on both sides that overlap along a common vertical span.
    staggered_candidates = []
    for pct in range(42, 59):
        split_x = left_edge + width * pct / 100
        col_tracks = ([], [])
        for row in bands:
            if len(row) < 3 or row[-1]["x1"] - row[0]["x0"] < width * 0.12:
                continue
            if row[-1]["x1"] <= split_x - gutter_w / 2:
                col_tracks[0].append(row[0])
            elif row[0]["x0"] >= split_x + gutter_w / 2:
                col_tracks[1].append(row[0])
        if min(len(track) for track in col_tracks) < 4:
            continue
        overlap_top = max(track[0]["top"] for track in col_tracks)
        overlap_bottom = min(track[-1]["top"] for track in col_tracks)
        aligned_counts = []
        for track in col_tracks:
            x_starts = sorted(tok["x0"] for tok in track if overlap_top <= tok["top"] <= overlap_bottom)
            aligned_counts.append(
                max((sum(0 <= x_pos - origin <= gutter_w * 2 for x_pos in x_starts) for origin in x_starts), default=0)
            )
        if min(aligned_counts) >= 3:
            staggered_candidates.append((min(aligned_counts), -abs(split_x - mid_x), split_x))
    return max(staggered_candidates)[2] if staggered_candidates else None


def ordered_lines(bands, width, boundary):
    """Yield (region_label, line_tokens) tuples in verified reading order."""
    if boundary is None:
        for row in bands:
            yield "single", row
        return

    left_buf, right_buf = [], []
    min_gutter = width * MIN_GUTTER_RATIO
    for row in bands:
        col_pair = split_band(words=row, boundary=boundary, minimum_gap=min_gutter)
        if col_pair is None:
            for item in left_buf:
                yield "left", item
            for item in right_buf:
                yield "right", item
            left_buf.clear()
            right_buf.clear()
            yield "span", row
            continue
        left_part, right_part = col_pair
        if left_part:
            left_buf.append(left_part)
        if right_part:
            right_buf.append(right_part)
    for item in left_buf:
        yield "left", item
    for item in right_buf:
        yield "right", item


def rounded_box(coords):
    """Round a 4-tuple bounding box to two decimal places."""
    return [round(val, 2) for val in coords]


def ruled_tables(page):
    """Detect ruled data tables on a pdfplumber page and yield their cell boxes and grid payload."""
    sorted_tables = sorted(page.find_tables(), key=lambda tbl: (tbl.bbox[1], tbl.bbox[0]))
    for tbl in sorted_tables:
        grid_texts = tbl.extract(x_tolerance=1.7)
        # Require at least two rows with >= 2 non-empty cells to exclude decorative frames.
        populated_rows = sum(sum(bool(cell_txt and cell_txt.strip()) for cell_txt in row_vals) >= 2 for row_vals in grid_texts)
        if populated_rows < 2:
            continue
        cell_rows = [
            [
                None if cell_box is None else {"text": cell_txt or "", "bbox": rounded_box(cell_box)}
                for cell_box, cell_txt in zip(row_obj.cells, row_vals)
            ]
            for row_obj, row_vals in zip(tbl.rows, grid_texts)
        ]
        yield tbl.cells, {"bbox": rounded_box(tbl.bbox), "rows": cell_rows}


def inside_cell(word, cells):
    """Return True if a token's center point lies inside any detected table cell."""
    cx = (word["x0"] + word["x1"]) / 2
    cy = (word["top"] + word["bottom"]) / 2
    return any(x0 <= cx < x1 and y0 <= cy < y1 for x0, y0, x1, y1 in cells)


def extract_page(page, layout, split):
    """Extract ordered line records, ruled tables, and diagnostic warnings for one page."""
    deduped_page = page.dedupe_chars(tolerance=0.3)
    raw_tokens = deduped_page.extract_words(use_text_flow=False, expand_ligatures=False, x_tolerance=1.7)
    tables, table_cells = [], []
    if raw_tokens:
        for cell_boxes, tbl_record in ruled_tables(page):
            tables.append({"id": f"p{page.page_number}-t{len(tables) + 1}", **tbl_record})
            table_cells.extend(cell_boxes)
    body_tokens = [tok for tok in raw_tokens if not inside_cell(tok, table_cells)] if table_cells else raw_tokens
    row_bands = line_bands(body_tokens)

    if layout == "two" and body_tokens:
        split_x = page.bbox[0] + page.width * split
    elif layout == "auto" and body_tokens:
        split_x = infer_boundary(bands=row_bands, width=page.width, left_edge=page.bbox[0])
    else:
        split_x = None

    # Keep spanning tables as vertical reading-order barriers even after moving their text into tables[].
    break_ys = sorted(
        tbl["bbox"][1]
        for tbl in tables
        if split_x is not None and tbl["bbox"][0] < split_x < tbl["bbox"][2]
    )
    vertical_slices = groupby(row_bands, key=lambda row: bisect_right(break_ys, row[0]["top"]))
    ordered_stream = (
        entry
        for _, slice_bands in vertical_slices
        for entry in ordered_lines(bands=slice_bands, width=page.width, boundary=split_x)
    )

    lines = []
    for line_idx, (region_label, line_tokens) in enumerate(ordered_stream, start=1):
        lines.append({
            "id": f"p{page.page_number}-l{line_idx}",
            "region": region_label,
            "bbox": rounded_box((
                min(tok["x0"] for tok in line_tokens),
                min(tok["top"] for tok in line_tokens),
                max(tok["x1"] for tok in line_tokens),
                max(tok["bottom"] for tok in line_tokens),
            )),
            "text": " ".join(tok["text"] for tok in line_tokens),
        })

    warnings = []
    if not raw_tokens:
        warnings.append("no selectable text was extracted")
    elif any(not tok["upright"] for tok in raw_tokens):
        warnings.append("rotated text needs visual ordering review")
    if any("\ufffd" in tok["text"] or "(cid:" in tok["text"] for tok in raw_tokens):
        warnings.append("unmapped characters need glyph inspection")
    return {
        "physical_page": page.page_number,
        "width": round(page.width, 2),
        "height": round(page.height, 2),
        "page_bbox": [round(val, 2) for val in page.bbox],
        "split_x": round(split_x, 2) if split_x is not None else None,
        "lines": lines,
        "tables": tables,
        "warnings": warnings,
    }


def mark_recurring_margins(pages):
    """Flag lines repeating across >= 2 pages within the outer 8% header/footer bands."""
    margin_buckets = {}
    for page_rec in pages:
        if not page_rec["lines"]:
            continue
        page_top, page_bottom = page_rec["page_bbox"][1::2]
        edge_zone = (page_bottom - page_top) * 0.08
        for line_rec in page_rec["lines"]:
            y_top, y_bottom = line_rec["bbox"][1::2]
            if y_bottom <= page_top + edge_zone:
                edge_kind = "header"
            elif y_top >= page_bottom - edge_zone:
                edge_kind = "footer"
            else:
                edge_kind = None
            if edge_kind:
                rel_y = round((y_top - page_top) / (page_bottom - page_top), 2)
                bucket_key = (edge_kind, line_rec["text"], rel_y)
                margin_buckets.setdefault(bucket_key, []).append((page_rec["physical_page"], line_rec))
    for (edge_kind, _, _), hits in margin_buckets.items():
        if len({pg_num for pg_num, _ in hits}) >= 2:
            for _, line_rec in hits:
                line_rec["margin_candidate"] = edge_kind


def selected_pages(specification, page_count):
    """Parse one-based inclusive physical page numbers/ranges (e.g. '2-4,7')."""
    if specification is None:
        return range(1, page_count + 1)
    chosen_pages = set()
    for segment in specification.split(","):
        matched = re.fullmatch(r"([1-9][0-9]*)(?:-([1-9][0-9]*))?", segment.strip())
        if not matched:
            raise ValueError("pages must be one-based numbers or inclusive ranges, such as 2-4,7")
        first_pg = int(matched[1])
        last_pg = int(matched[2] or matched[1])
        if not 1 <= first_pg <= last_pg <= page_count:
            raise ValueError(f"selected pages must be in physical page range 1-{page_count}")
        chosen_pages.update(range(first_pg, last_pg + 1))
    return sorted(chosen_pages)


def recover_page_text(path, selection=None):
    """Fallback per-page selectable text recovery via pypdf when pdfplumber is absent."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        pdf_reader = PdfReader(path)
        page_records = []
        for pg_num in selected_pages(specification=selection, page_count=len(pdf_reader.pages)):
            pdf_page = pdf_reader.pages[pg_num - 1]
            extracted_text = pdf_page.extract_text() or ""
            warning_msg = (
                "Verify reading order and tables on the rendered page."
                if extracted_text.strip()
                else "No selectable text. Inspect the page for OCR."
            )
            page_records.append({
                "physical_page": pg_num,
                "page_text": extracted_text,
                "warnings": [warning_msg],
            })
    except PdfReadError as exc:
        raise ValueError(str(exc)) from exc
    status = "needs_review" if any(rec["page_text"].strip() for rec in page_records) else "no_selectable_text"
    return {"source": path.name, "method": "pypdf_page_text", "status": status, "pages": page_records}


def build_arg_parser():
    """Construct the CLI argument parser for layout extraction."""
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--layout", choices=("auto", "single", "two"), default="auto")
    cli.add_argument("--split", type=float, default=0.5)
    cli.add_argument("--pages", help="physical page numbers or ranges, such as 2-4,7")
    return cli


def main():
    cli = build_arg_parser()
    opts = cli.parse_args()
    if not 0.2 < opts.split < 0.8 or opts.pdf.resolve() == opts.out.resolve():
        cli.error("split must be between 0.2 and 0.8 and output must differ from source")

    try:
        import pdfplumber
    except ImportError:
        try:
            payload = recover_page_text(path=opts.pdf, selection=opts.pages)
        except (ImportError, ValueError, OSError) as exc:
            print(f"extract_layout: page-text recovery unavailable: {exc}", file=sys.stderr)
            return 2
        opts.out.parent.mkdir(parents=True, exist_ok=True)
        opts.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": payload["status"], "pages": len(payload["pages"]), "method": payload["method"]}))
        return 1 if payload["status"] == "no_selectable_text" else 0

    recoverable_errors = (OSError, ValueError, pdfplumber.utils.exceptions.PdfminerException)
    try:
        with pdfplumber.open(opts.pdf) as pdf_doc:
            extracted_pages = []
            for pg_num in selected_pages(specification=opts.pages, page_count=len(pdf_doc.pages)):
                page_obj = pdf_doc.pages[pg_num - 1]
                try:
                    extracted_pages.append(extract_page(page=page_obj, layout=opts.layout, split=opts.split))
                except recoverable_errors as exc:
                    extracted_pages.append({
                        "physical_page": page_obj.page_number,
                        "lines": [],
                        "tables": [],
                        "extraction_failed": True,
                        "warnings": [str(exc)],
                    })
    except recoverable_errors as exc:
        print(f"extract_layout: {exc}", file=sys.stderr)
        return 2

    mark_recurring_margins(extracted_pages)
    status = "ok"
    if not any(rec["lines"] or rec["tables"] for rec in extracted_pages):
        status = "extraction_failed" if any(rec.get("extraction_failed") for rec in extracted_pages) else "no_selectable_text"
    elif any(rec["warnings"] for rec in extracted_pages):
        status = "needs_review"
    payload = {
        "source": opts.pdf.name,
        "coordinate_system": "pdfplumber page with y increasing down",
        "status": status,
        "pages": extracted_pages,
    }
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    opts.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": status, "pages": len(extracted_pages), "lines": sum(len(rec["lines"]) for rec in extracted_pages)}))
    return {"extraction_failed": 2, "no_selectable_text": 1}.get(status, 0)


if __name__ == "__main__":
    raise SystemExit(main())
