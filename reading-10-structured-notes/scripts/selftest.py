"""Runnable example with deliberately broken evidence and denominator checks."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from notes import check, render
from source_index import index
from check_case import check as check_case


def main():
    """Run end-to-end positive and negative self-tests in an isolated temporary directory."""
    with tempfile.TemporaryDirectory() as temp_dir:
        work_dir = Path(temp_dir)
        paper_path = work_dir / "toy.md"
        paper_path.write_text(
            "# Observation\n\nEight sensors were screened. Six sensors passed calibration.\n\n# Response\n\nFive of six calibrated sensors stayed within 2 mV.\n",
            encoding="utf-8",
        )
        indexed_data = index(paths=[paper_path])
        obs_block, resp_block = indexed_data["blocks"]
        note_card = {
            "id": "R1",
            "section": resp_block["section"],
            "kind": "finding",
            "claim": "Five of six calibrated sensors stayed within 2 mV.",
            "conditions": "Only calibrated sensors",
            "evidence": [{"anchor": resp_block["id"], "quote": resp_block["text"]}],
            "status": "supported",
            "tags": ["calibration"],
        }
        ledger_book = {"case_id": "demo", "title": "Sensor note", "notes": [note_card]}
        assert check(book=ledger_book, index=indexed_data)["passed"] and not check(book=ledger_book, index=indexed_data)["warnings"]
        assert resp_block["locator"] in render(book=ledger_book, index=indexed_data)
        index_path = work_dir / "index.json"
        index_path.write_text(json.dumps(indexed_data), encoding="utf-8")
        find_output = subprocess.check_output(
            [sys.executable, str(Path(__file__).with_name("notes.py")), "find", str(index_path), "within"],
            text=True,
        )
        assert json.loads(find_output.splitlines()[0])["id"] == resp_block["id"]

        # Verify negative checks: wrong anchor, changed scalar, missing conflict evidence, revision invalidation, and missing source.
        note_card["evidence"][0]["anchor"] = obs_block["id"]
        assert not check(book=ledger_book, index=indexed_data)["passed"]
        note_card["evidence"][0]["anchor"] = resp_block["id"]
        note_card["claim"] = "The tolerance was 20 mV."
        assert check(book=ledger_book, index=indexed_data)["warnings"]
        note_card["status"] = "conflicting"
        assert not check(book=ledger_book, index=indexed_data)["passed"]
        paper_path.write_text(paper_path.read_text(encoding="utf-8") + "Revision.\n", encoding="utf-8")
        assert index(paths=[paper_path])["blocks"][0]["id"] != obs_block["id"]
        assert index(paths=[work_dir / "missing.pdf"])["sources"][0]["status"] == "unreadable"

        case_spec = {
            "case_id": "demo",
            "output_contract": {
                "type": "object",
                "required": ["answer"],
                "properties": {"answer": {"type": "array", "items": {"type": "number"}}},
            },
        }
        assert not check_case(case=case_spec, result={"case_id": "demo", "answer": [2]})[0]
        assert check_case(case=case_spec, result={"case_id": "wrong", "answer": [True]})[0]
        print("PASS: evidence, ordering, retrieval, wrong anchor, changed number, conflict, revision, missing source.")
        print("PASS: original case identifier and nested output-contract types.")


if __name__ == "__main__":
    raise SystemExit(main())
