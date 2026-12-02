"""CLI regression tests covering synthetic polishing, provenance, and delivery."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get("POLISH_TEST_AUDITOR", ROOT / "scripts/fidelity_audit.py"))


class PolishTests(unittest.TestCase):
    """Regression suite for fidelity_audit.py CLI checks and assembly invariants."""

    def setUp(self):
        """Initialize an isolated temporary workspace for each regression case."""
        sandbox_dir = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox_dir.cleanup)
        self.root = Path(sandbox_dir.name)
        self.source = self.root / "source.md"
        self.target = self.root / "polished.md"
        self.edits = self.root / "edits.jsonl"
        self.report = self.root / "report.json"

    def fixture(self, before, after, separators=None, with_target=True):
        """Populate synthetic source, optional polished output, and JSONL edit log."""
        separators = separators or ["\n"] * (len(before) - 1)

        def join_units(unit_list):
            return unit_list[0] + "".join(sep + segment for sep, segment in zip(separators, unit_list[1:])) + "\n"

        self.source.write_bytes(join_units(unit_list=before).encode("utf-8"))
        if with_target:
            self.target.write_bytes(join_units(unit_list=after).encode("utf-8"))
        edit_entries = [
            {
                "id": f"S{unit_num}",
                "source_ref": f"source.md / S{unit_num}",
                "source": src_unit,
                "polished": polished_unit,
                "action": "keep" if src_unit == polished_unit else "edit",
                "categories": ["none"] if src_unit == polished_unit else ["grammar"],
                "reason": "" if src_unit == polished_unit else "Synthetic language edit for testing an audit boundary.",
                "uncertainty": "",
            }
            for unit_num, (src_unit, polished_unit) in enumerate(zip(before, after), 1)
        ]
        self.write_log(records=edit_entries)
        return edit_entries

    def write_log(self, records):
        """Write JSONL edit rows using UTF-8 encoding."""
        serialized_rows = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
        self.edits.write_text(serialized_rows, encoding="utf-8")

    def cli(self, expected=0, *extra, report_path=None, strict=True):
        """Invoke the auditor CLI and assert its expected return code."""
        cmd_tokens = [
            sys.executable,
            str(SCRIPT),
            "--source",
            str(self.source),
            "--target",
            str(self.target),
            "--edits",
            str(self.edits),
            "--report",
            str(report_path or self.report),
            "--require-full-coverage",
        ]
        if strict:
            cmd_tokens.append("--strict-warnings")
        completed = subprocess.run(cmd_tokens + list(map(str, extra)), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(completed.returncode, expected, completed.stdout + completed.stderr)
        return json.loads(self.report.read_text(encoding="utf-8")) if self.report.is_file() else None

    def test_positive_english_polish(self):
        """Verify valid English subject-verb polish passes all checks."""
        self.fixture(
            before=["The results suggests a change of 2 mg [4]."],
            after=["The results suggest a change of 2 mg [4]."],
        )
        self.assertEqual(self.cli()["status"], "pass")

    def test_positive_chinese_polish(self):
        """Verify valid Chinese clause reordering passes while keeping qualifiers."""
        self.fixture(
            before=["在本实验中，结果初步表明样本质量约为 2 mg。"],
            after=["结果初步表明，在本实验中样本质量约为 2 mg。"],
        )
        self.assertEqual(self.cli()["status"], "pass")

    def test_assemble_keeps_heading_and_paragraph_spacing(self):
        """Ensure --assemble preserves exact inter-unit whitespace and records SHA-256."""
        self.fixture(
            before=["## Methods", "The samples was 2 mg.", "See Figure 2a."],
            after=["## Methods", "The samples were 2 mg.", "See Figure 2a."],
            separators=["\n\n", "\n\n  "],
            with_target=False,
        )
        report_data = self.cli(0, "--assemble")
        self.assertEqual(
            self.target.read_bytes(),
            b"## Methods\n\nThe samples were 2 mg.\n\n  See Figure 2a.\n",
        )
        self.assertTrue(report_data["assembly"]["target_written"])
        self.assertEqual(report_data["inputs"]["edits_sha256"], hashlib.sha256(self.edits.read_bytes()).hexdigest())

    def test_assemble_missing_source_never_writes(self):
        """Ensure incomplete edit coverage aborts assembly without writing target."""
        edit_entries = self.fixture(
            before=["First sentence.", "Second sentence."],
            after=["First sentence.", "Second sentence."],
            with_target=False,
        )
        self.write_log(records=edit_entries[:1])
        self.assertEqual(self.cli(2, "--assemble")["status"], "error")
        self.assertFalse(self.target.exists())

    def test_assemble_protected_value_failure_never_writes(self):
        """Ensure numeric tampering prevents target output file creation."""
        self.fixture(
            before=["The gain is 50%."],
            after=["The gain is 60%."],
            with_target=False,
        )
        self.assertEqual(self.cli(1, "--assemble")["status"], "fail")
        self.assertFalse(self.target.exists())

    def test_assembly_refuses_existing_target(self):
        """Ensure --assemble fails rather than overwriting an existing target file."""
        self.fixture(before=["Keep."], after=["Keep."])
        original_bytes = self.target.read_bytes()
        self.cli(2, "--assemble")
        self.assertEqual(self.target.read_bytes(), original_bytes)

    def test_swapped_qualifier_blocks_strict_gate(self):
        """Detect per-sentence qualifier swaps even when document totals cancel out."""
        self.fixture(
            before=["A may work.", "B works."],
            after=["A works.", "B may work."],
        )
        report_data = self.cli(1)
        self.assertTrue(report_data["checks"]["qualifiers"]["pass"])
        self.assertEqual(report_data["edit_log"]["local_claim_warning_count"], 2)
        self.assertIn("edit_claim_scope", [warn["check"] for warn in report_data["warnings"]])

    def test_shifted_negation_is_flagged_locally(self):
        """Detect negation moving across sentences despite identical global counts."""
        self.fixture(
            before=["A was not measured.", "B was measured."],
            after=["A was measured.", "B was not measured."],
        )
        edit_log_summary = self.cli(1)["edit_log"]
        self.assertEqual(edit_log_summary["local_claim_warning_count"], 2)

    def test_causal_upgrade_is_flagged(self):
        """Flag unwarranted upgrade from association wording to causal phrasing."""
        self.fixture(
            before=["A was associated with B."],
            after=["A caused B."],
        )
        report_data = self.cli(1)
        self.assertFalse(report_data["checks"]["claim_relations"]["pass"])

    def test_figure_panel_change_is_rejected(self):
        """Reject edits that alter figure subpanel identifiers."""
        self.fixture(before=["See Figure 2a."], after=["See Figure 2b."])
        self.assertFalse(self.cli(1)["checks"]["crossrefs"]["pass"])

    def test_citation_locator_is_protected(self):
        """Reject modifications inside LaTeX citation optional locator brackets."""
        self.fixture(
            before=[r"See \citep[Results]{paper}."],
            after=[r"See \citep[Discussion]{paper}."],
        )
        self.assertFalse(self.cli(1)["checks"]["citations"]["pass"])

    def test_equation_change_is_rejected(self):
        """Reject edits that mutate inline mathematical expressions."""
        self.fixture(before=["Then $x=y$."], after=["Then $y=x$."])
        self.assertFalse(self.cli(1)["checks"]["math"]["pass"])

    def test_source_coverage_gap_is_reported(self):
        """Report missing source coverage when edit records omit sentences."""
        edit_entries = self.fixture(
            before=["Text one.", "Text two."],
            after=["Text one.", "Text two."],
        )
        self.write_log(records=edit_entries[:1])
        self.assertIn("source_coverage", [err["check"] for err in self.cli(1)["errors"]])

    def test_repeated_sentence_keeps_order(self):
        """Track distinct occurrences when identical sentences repeat in a document."""
        self.fixture(
            before=["Repeated.", "Other text.", "Repeated."],
            after=["Repeated.", "Other text.", "Repeated."],
            with_target=False,
        )
        self.assertTrue(self.cli(0, "--assemble")["edit_log"]["target_coverage"]["complete"])

    def test_source_cannot_be_report_path(self):
        """Refuse to write the audit report over the original source file."""
        self.fixture(before=["Preserve this."], after=["Preserve this."])
        original_bytes = self.source.read_bytes()
        self.cli(2, report_path=self.source)
        self.assertEqual(self.source.read_bytes(), original_bytes)

    def test_harness_checks_optional_field_presence(self):
        """Verify declared optional schema keys are enforced alongside required ones."""
        self.fixture(before=["Keep."], after=["Keep."])
        case_path = self.root / "case.json"
        result_path = self.root / "result.json"
        case_path.write_text('{"case_id": "demo", "output_contract": {"properties":{"status":{}, "case_id":{}, "notes":{}}, "required":["status"]}}')
        result_path.write_text('{"case_id":"demo","status":"success"}')
        report_data = self.cli(1, "--case", case_path, "--result", result_path)
        self.assertEqual(report_data["result_contract"]["missing_fields"], ["notes"])
        result_path.write_text('{"case_id":"demo","status":"success","notes":null}')
        self.assertEqual(self.cli(0, "--case", case_path, "--result", result_path)["status"], "pass")

    def test_abbreviation_definition_allows_extra_spaces(self):
        """Allow extra whitespace inside parenthesized abbreviation definitions."""
        self.fixture(
            before=["machine learning (ML   ) is used."],
            after=["machine learning (ML   ) is used."],
        )
        termbase_path = self.root / "terms.json"
        termbase_path.write_text('{"terms":[{"canonical":"machine learning","full_form":"machine learning","abbreviation":"ML"}]}')
        self.assertEqual(
            self.cli(0, "--termbase", termbase_path)["termbase"]["terms"][0]["abbreviation_first_use"],
            "pass",
        )

    def test_locked_term_cannot_disappear_from_one_sentence(self):
        """Flag edited sentences where a canonical termbase entry was dropped."""
        self.fixture(
            before=["The finite element model was used.", "The finite element model fits the data."],
            after=["The model was used.", "The finite element model fits the data."],
        )
        termbase_path = self.root / "terms.json"
        termbase_path.write_text('{"terms":[{"canonical":"finite element model"}]}', encoding="utf-8")
        reported_errors = self.cli(1, "--termbase", termbase_path)["errors"]
        self.assertTrue(
            any(err["check"] == "terminology_scope" and err["details"] == ["S1"] for err in reported_errors)
        )

    def test_duplicate_change_log_keys_are_rejected(self):
        """Reject malformed JSONL lines containing duplicate keys."""
        self.fixture(before=["Keep."], after=["Keep."])
        self.edits.write_text(self.edits.read_text().replace('"id": "S1"', '"id": "S1", "id": "S2"'))
        report_data = self.cli(2)
        self.assertIn("duplicate JSON key", report_data["errors"][0]["message"])

    def test_missing_input_returns_execution_error_report(self):
        """Emit status=error and exit code 2 when target input file is missing."""
        self.fixture(before=["Keep."], after=["Keep."])
        self.target.unlink()
        self.assertEqual(self.cli(2)["status"], "error")


if __name__ == "__main__":
    unittest.main(verbosity=2)
