---
name: auditable-pdf-reading-order
description: Parse scientific PDFs into source-anchored text lines and ruled table cells. Use when handling staggered or aligned multi-column reading order, extracting table rows and columns, or visually auditing figures, formulas, and scanned pages.
---

# Auditable scientific PDF parsing

When the task specifies a subset of physical pages, pass `--pages 2-4,7` using one-based inclusive ranges and restrict reading to that scope. All extracted IDs and bounding boxes retain their original physical PDF page numbers.

## Establish the source and output

In Harbor, read `/input/case.json`, `task.md`, and the exact PDF specified by the case. Enumerate every requested field or deliverable alongside its target page scope. If `environment/resources.yaml` is present, inspect it for available extraction, rendering, and OCR utilities. Reference evidence by one-based physical page numbers, and store printed page labels separately whenever requested.

## Extract and verify reading order

Invoke the bundled [layout extractor](scripts/extract_layout.py) with Python 3.9+ and `pdfplumber` 0.11+. The extractor identifies a recurring center gutter either from lines sharing baselines or from aligned text tracks that overlap vertically when baselines are staggered. Full-width spanning lines and spanning tables partition adjacent column regions. If visual inspection of the rendered page shows a document-wide override is warranted, pass `--layout single` or `--layout two`; with `--layout two`, `--split` sets the horizontal split fraction for asymmetric templates.

```sh
python3 /skills/weekly-skill/scripts/extract_layout.py /input/paper.pdf --out /app/work/layout.json
```

The intermediate JSON expresses coordinates as `[x0, top, x1, bottom]` in PDF points. Each page record contains `lines` (`id`, `region`, `bbox`, `text`) and `tables` (`id`, `bbox`, `rows`). The `rows` grid preserves physical cell geometry: an empty cell records `text: ""` with its own bounding box, whereas a `null` slot marks the absence of an independent cell box. Text falling inside detected cell boxes is assigned to `tables` rather than `lines`. Reinsert each table into the requested deliverable next to its verified caption, keeping the table and caption bounding boxes as distinct anchors. For unruled or image-based tables, examine the rendered crop and confirm row and column mappings against visible headers and labels. Distinguish genuine empty cells from unreadable or missing source entries, and visually verify merged cells and multi-page table continuations.

Any line carrying `margin_candidate` recurs at a similar vertical position within the outer 8% of at least two physical pages. Verify it against the rendered page before separating it from body text into header or footer metadata, while preserving its original ID and coordinates. Distinct footnotes, varying page labels, and repeated table headers must be inspected individually.

Render all in-scope pages to inspect column transitions, figure boundaries, table and figure captions, section headings, footnotes, and recurring page furniture. Verify the top and bottom lines of every column directly against the page image. Rejoin wrapped lines only when they belong to the same continuing paragraph. Maintain title, authors, abstract, section hierarchy, and references as distinct records when requested. Transcribe visible mathematical symbols while retaining printed equation labels and page regions, and flag any unresolved glyphs or reading-order ambiguities at their source locations.

For pages lacking a text layer, adhere to the case OCR policy and invoke the provided renderer or OCR engine when available. Cross-check OCR output against the page image and explicitly record the extraction method. Differentiate password protection, unreadable imagery, absent content, and uncertain reading order as separate causes. Retain all successfully recovered pages even when another page cannot be processed. If the bundled script or its dependencies are unavailable, fall back to the pinned extraction utility and document its actual output and limitations.

## Deliver

Persist verified findings early and assemble the requested output directly from the original pages, extracted line records, and tables. Use the exact `output_contract` field names and the original `case_id` in `/app/output/result.json`. For key entries, record the source file, physical page number, verbatim snippet, and bounding box or printed label; for table rows, also include row and column indices alongside page and cell coordinates. Store intermediate artifacts in `/app/work` and requested editable deliverables in `/app/output`. Before finalizing, reopen `result.json` to verify all required keys and referenced files, and note the exact page or field for every missing, unreadable, or ambiguous item.

## Minimal illustrative example

On a synthetic two-column PDF containing several lines beneath each heading, execute the default command and examine page 1. The illustrative reading sequence outputs the left column's `Introduction` and `Methods` followed by the right column's `Results` and `Discussion`. On another page containing a ruled grid, a cell holding `12.5` is emitted inside `tables[0].rows` with its own bounding box. Always verify each record against the actual case PDF.

If `pdfplumber` is unavailable, the same command can fall back to `pypdf` (tested with 6.x) to extract selectable text per physical page. A report with `method` set to `pypdf_page_text` includes `page_text` and `warnings` for every page; use those pages as partial evidence while visually checking columns, symbols, and tables. A blank page entry indicates where OCR may be required.

If an individual damaged page fails during extraction, the report preserves all remaining pages and identifies the failed physical page. Use that failure entry to target rendering or OCR while retaining already verified text, tables, and page-level evidence.

The selectable text extractor merges coincident duplicate characters sharing the same font and size to handle overprinted text layers. Visually verify any suspicious symbols or repeated text against the page image.
