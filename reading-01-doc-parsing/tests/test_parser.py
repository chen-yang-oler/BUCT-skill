"""Unit and integration checks for parse_pdf, find_evidence, and validate_result."""

import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
PARSER_SCRIPT = SKILL_ROOT / "scripts/parse_pdf.py"
_SPEC = importlib.util.spec_from_file_location("parser", PARSER_SCRIPT)
parser_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(parser_mod)

SAMPLE_TEXT = "This is a synthetic page with enough text to check extraction and evidence positions."


def make_pdf(path):
    """Build a minimal single-page Helvetica PDF fixture with no external dependencies."""
    content_stream = ("BT /F1 12 Tf 50 700 Td (" + SAMPLE_TEXT + ") Tj ET").encode("ascii")
    pdf_objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content_stream)).encode() + b" >>\nstream\n" + content_stream + b"\nendstream",
    ]
    raw_pdf = b"%PDF-1.4\n"
    xref_offsets = [0]
    for obj_id, obj_body in enumerate(pdf_objects, 1):
        xref_offsets.append(len(raw_pdf))
        raw_pdf += str(obj_id).encode() + b" 0 obj\n" + obj_body + b"\nendobj\n"
    xref_pos = len(raw_pdf)
    raw_pdf += b"xref\n0 6\n0000000000 65535 f \n"
    raw_pdf += b"".join(("%010d 00000 n \n" % off).encode() for off in xref_offsets[1:])
    raw_pdf += b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n" + str(xref_pos).encode() + b"\n%%EOF\n"
    path.write_bytes(raw_pdf)


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.pdf = self.base / "demo.pdf"
        make_pdf(path=self.pdf)

    def cli(self, extra=(), expected=0):
        proc = subprocess.run(
            [
                sys.executable,
                str(PARSER_SCRIPT),
                "--input",
                str(self.pdf),
                "--output",
                str(self.base / "parsed"),
                "--ocr",
                "never",
                "--no-tables",
                *list(extra),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        return proc

    def test_spanning_title_and_caption_preserve_column_order(self):
        layout_specs = [
            ("Title", (40, 30, 550, 45)),
            ("L1", (40, 55, 270, 70)),
            ("R1", (310, 55, 550, 70)),
            ("L2", (40, 160, 270, 175)),
            ("R2", (310, 160, 550, 175)),
            ("Caption", (40, 190, 550, 205)),
        ]
        page_blocks = [{"id": lbl, "type": "text", "bbox": box, "text": lbl} for lbl, box in layout_specs]
        ordered = parser_mod.reading_order_xy_cut(blocks=page_blocks, page_width=600)
        self.assertEqual([blk["id"] for blk in ordered], ["Title", "L1", "L2", "R1", "R2", "Caption"])

    def test_typographic_lookup_returns_original_lines_without_folding_exponents(self):
        line_entry = {"id": "L1", "bbox": [1, 2, 3, 4], "text": "The eﬃciency was measured in m²."}
        block_entry = {"id": "B1", "type": "text", "source": "native", "lines": [line_entry]}
        doc_data = {"source": {"sha256": "abc"}, "pages": [{"page": 1, "blocks": [block_entry]}]}
        doc_file = self.base / "doc.json"
        doc_file.write_text(json.dumps(doc_data), encoding="utf-8")

        def run_lookup(quote_str, *options):
            res = subprocess.run(
                [sys.executable, str(SKILL_ROOT / "scripts/find_evidence.py"), "--document", str(doc_file), "--quote", quote_str, *options],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            return json.loads(res.stdout)

        self.assertEqual(run_lookup("efficiency")["match_count"], 0)
        hits = run_lookup("efficiency", "--match-mode", "typography")["matches"]
        self.assertEqual(hits[0]["lines"], [{"line_id": "L1", "bbox": line_entry["bbox"], "text": line_entry["text"]}])
        self.assertEqual(run_lookup("m2", "--match-mode", "typography")["match_count"], 0)

    @unittest.skipUnless(shutil.which("pdftotext"), "Poppler required")
    def test_real_poppler(self):
        self.cli(["--backend", "pdftotext"])
        doc_data = json.loads((self.base / "parsed/document.json").read_text(encoding="utf-8"))
        self.assertEqual(doc_data["source"]["sha256"], hashlib.sha256(self.pdf.read_bytes()).hexdigest())
        self.assertEqual(doc_data["pages"][0]["page"], 1)
        self.assertIn("synthetic", doc_data["pages"][0]["blocks"][0]["text"])
        self.assertTrue(doc_data["pages"][0]["reading_order"])
        qc_data = json.loads((self.base / "parsed/qc_report.json").read_text(encoding="utf-8"))
        self.assertFalse(qc_data["backend_capabilities"]["embedded_image_inventory"])
        manifest_data = json.loads((self.base / "parsed/manifest.json").read_text(encoding="utf-8"))
        for fname, rec in manifest_data["files"].items():
            self.assertEqual(rec["sha256"], hashlib.sha256((self.base / "parsed" / fname).read_bytes()).hexdigest())

    @unittest.skipUnless(parser_mod.import_pymupdf(), "PyMuPDF required")
    def test_real_pymupdf_anchored_lookup(self):
        self.cli(["--backend", "pymupdf"])
        res = subprocess.run(
            [
                sys.executable,
                str(SKILL_ROOT / "scripts/find_evidence.py"),
                "--document",
                str(self.base / "parsed/document.json"),
                "--quote",
                "SYNTHETIC   PAGE",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        found = json.loads(res.stdout)
        self.assertEqual(found["match_count"], 1)
        first_hit = found["matches"][0]
        self.assertEqual(first_hit["pdf_page"], 1)
        self.assertIn(SAMPLE_TEXT, first_hit["lines"][0]["text"])
        self.assertEqual(len(first_hit["lines"][0]["bbox"]), 4)

    @unittest.skipUnless(parser_mod.import_pymupdf(), "PyMuPDF required")
    def test_real_pymupdf_table_cells_follow_row_column_geometry(self):
        fitz = parser_mod.import_pymupdf()
        with fitz.open() as source_doc:
            pg = source_doc.new_page()
            for x in (50, 150, 250):
                pg.draw_line((x, 70), (x, 150))
            for y in (70, 110, 150):
                pg.draw_line((50, y), (250, y))
            for x, y, txt in ((62, 94, "A"), (163, 94, "B"), (62, 134, "C"), (163, 134, "D")):
                pg.insert_text((x, y), txt)
            source_doc.save(self.pdf)
        out_dir = self.base / "detected"
        proc = subprocess.run(
            [sys.executable, str(PARSER_SCRIPT), "--input", str(self.pdf), "--output", str(out_dir), "--backend", "pymupdf", "--ocr", "never"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        tables = json.loads((out_dir / "tables.json").read_text(encoding="utf-8"))
        self.assertEqual(len(tables), 1)
        cells = tables[0]["cell_objects"]
        self.assertEqual([cell["value"] for cell in cells], ["A", "B", "C", "D"])
        self.assertEqual([cell["bbox"][:2] for cell in cells], [[50, 70], [150, 70], [50, 110], [150, 110]])
        self.assertTrue(all(cell["source_line_ids"] for cell in cells))

    def test_fallback_preserves_disagreement_and_distinct_table_ids(self):
        primary_tables = [{"page": 1, "id": "p0001_t01", "bbox": [0, 0, 10, 10], "rows": [["A"]]}]
        fallback_tables = [
            {"page": 1, "id": "p0001_t01", "bbox": [0, 0, 10, 10], "rows": [["B"]], "engine": "other"},
            {"page": 1, "id": "p0001_t02", "bbox": [0, 20, 10, 30], "rows": [["C"]], "engine": "other"},
        ]
        parser_mod.append_fallback_tables(tables=primary_tables, fallback=fallback_tables)
        self.assertEqual([tbl["id"] for tbl in primary_tables], ["p0001_t01", "p0001_t02"])
        self.assertEqual(primary_tables[0]["fallback_review_candidate"]["rows"], [["B"]])

    def test_original_and_ocr_evidence_layers_are_distinguished(self):
        src_sha = hashlib.sha256(self.pdf.read_bytes()).hexdigest()

        def _make_block(block_id, source_tag, txt):
            return {
                "id": block_id,
                "source": source_tag,
                "type": "text",
                "lines": [{"id": block_id + "-l1", "bbox": [0, 0, 100, 20], "text": txt}],
            }

        doc_data = {
            "source": {"sha256": src_sha},
            "pages": [{
                "page": 3,
                "blocks": [_make_block("ocr", "tesseract_ocr", "Measurement 16")],
                "original_text_blocks_preserved": [_make_block("orig", "pdf_text_layer", "Measurement 18")],
            }],
        }
        doc_path = self.base / "document.json"
        doc_path.write_text(json.dumps(doc_data), encoding="utf-8")
        cmd = [
            sys.executable,
            str(SKILL_ROOT / "scripts/find_evidence.py"),
            "--document",
            str(doc_path),
            "--quote",
            "measurement",
            "--text-layer",
            "both",
            "--source-pdf",
            str(self.pdf),
        ]
        ok_proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
        found = json.loads(ok_proc.stdout)
        self.assertTrue(found["source_pdf_verified"])
        self.assertEqual(
            [("ocr", "Measurement 16"), ("original", "Measurement 18")],
            [(m["text_layer"], m["lines"][0]["text"]) for m in found["matches"]],
        )
        self.pdf.write_bytes(b"changed bytes")
        err_proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(err_proc.returncode, 2)
        self.assertIn("differs from the document index", err_proc.stderr)

    def test_nonempty_directory_rejected_without_changes(self):
        out_dir = self.base / "parsed"
        out_dir.mkdir()
        sentinel = out_dir / "keep.txt"
        sentinel.write_text("unchanged")
        self.cli(expected=2)
        self.assertEqual(sentinel.read_text(), "unchanged")
        self.assertEqual(list(out_dir.iterdir()), [sentinel])

    def test_missing_input(self):
        self.pdf.unlink()
        self.cli(expected=2)

    def test_invalid_range(self):
        self.cli(["--first-page", "0"], 2)

    def test_negative_threshold(self):
        self.cli(["--ocr-threshold", "-1"], 2)

    def test_invalid_dpi(self):
        self.cli(["--dpi", "20"], 2)

    def test_table_nulls_are_not_copied(self):
        md_text = parser_mod.tables_markdown(
            tables=[{"id": "t", "page": 1, "rows": [["x", None], ["", 3]], "bbox": [0, 0, 10, 10], "engine": "synthetic", "verification": "unverified"}]
        )
        self.assertIn("x", md_text)
        self.assertNotIn("None", md_text)

    def test_xy_cut_preserves_each_block(self):
        blocks = [
            {"id": str(idx), "type": "text", "bbox": box}
            for idx, box in enumerate([[30, 30, 200, 50], [30, 60, 200, 80], [300, 30, 450, 50], [300, 60, 450, 80]])
        ]
        ordered = parser_mod.reading_order_xy_cut(blocks=blocks, page_width=500)
        self.assertEqual([blk["id"] for blk in ordered], ["0", "1", "2", "3"])

    @unittest.skipUnless(shutil.which("pdftotext"), "Poppler required")
    def test_truncated_range_partial(self):
        self.cli(["--backend", "pdftotext", "--last-page", "3"])
        qc_data = json.loads((self.base / "parsed/qc_report.json").read_text(encoding="utf-8"))
        self.assertEqual(qc_data["status"], "partial")
        self.assertIn("requested_page_range_truncated", [w["code"] for w in qc_data["warnings"]])

    def test_pymupdf_pure_json_stdout_and_protect_existing_output(self):
        if parser_mod.import_pymupdf() is None:
            self.skipTest("PyMuPDF not installed")
        proc_ok = self.cli(["--backend", "pymupdf", "--ocr", "never"])
        summary = json.loads(proc_ok.stdout)
        self.assertEqual(summary["backend"], "pymupdf")
        self.assertEqual(summary["pages"], 1)
        proc_err = self.cli(["--backend", "pymupdf", "--ocr", "never"], expected=2)
        self.assertEqual(proc_err.returncode, 2)
        self.assertIn("fresh empty output directory", proc_err.stderr)

    def test_validate_result_init_and_check_harness_contract(self):
        validator = SKILL_ROOT / "scripts/validate_result.py"
        case_file = self.base / "case.json"
        out_dir = self.base / "out"
        case_file.write_text(
            json.dumps({
                "case_id": "doc-01",
                "output_contract": {
                    "type": "object",
                    "properties": {"status": {"type": "string"}, "answer": {"type": "string"}, "note": {"type": ["string", "null"]}},
                    "required": ["status", "answer"],
                },
            }),
            encoding="utf-8",
        )
        p_init = subprocess.run(
            [sys.executable, "-B", str(validator), "init", "--case", str(case_file), "--input", str(self.base), "--output", str(out_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(p_init.returncode, 0, p_init.stderr)
        init_payload = json.loads(p_init.stdout)
        self.assertEqual(init_payload["pdf_count"], 1)
        self.assertEqual(init_payload["result_checkpoint"], "created_partial")
        doc_file = self.base / "doc.json"
        doc_file.write_text(json.dumps({"pages": [{"page": 1}]}), encoding="utf-8")

        p_ok = subprocess.run(
            [sys.executable, "-B", str(validator), "check", "--harness-contract", "--case", str(case_file), "--result", str(out_dir / "result.json"), "--output-dir", str(out_dir), "--document", str(doc_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)

        bad_res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        bad_res["evidence"] = [{"pdf_page": 9}]
        (out_dir / "result.json").write_text(json.dumps(bad_res), encoding="utf-8")
        p_bad = subprocess.run(
            [sys.executable, "-B", str(validator), "check", "--harness-contract", "--case", str(case_file), "--result", str(out_dir / "result.json"), "--output-dir", str(out_dir), "--document", str(doc_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(p_bad.returncode, 1)
        self.assertIn("outside parsed document pages", p_bad.stdout)

        doc_file.write_text(json.dumps({"pages": [{"page": 1}], "source": {"sha256": "0" * 64}}), encoding="utf-8")
        bad_res["evidence"][0]["pdf_page"] = 1
        (out_dir / "result.json").write_text(json.dumps(bad_res), encoding="utf-8")
        p_hash = subprocess.run(
            [
                sys.executable,
                "-B",
                str(validator),
                "check",
                "--harness-contract",
                "--case",
                str(case_file),
                "--result",
                str(out_dir / "result.json"),
                "--output-dir",
                str(out_dir),
                "--document",
                str(doc_file),
                "--source-pdf",
                str(self.pdf),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(p_hash.returncode, 1)
        self.assertIn("source PDF SHA-256 differs", p_hash.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
