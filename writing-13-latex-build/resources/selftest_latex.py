#!/usr/bin/env python3
"""Positive and negative synthetic self-tests; real TeX is optional and explicit."""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from types import SimpleNamespace

sys.dont_write_bytecode = True
import latex_build as lb


def require(condition, message, checks):
    """Assert a verification condition and record its label in checks."""
    if not condition:
        raise AssertionError(message)
    checks.append(message)


def options(project, main, case, task, outdir, rebuild=False, no_compile=False, attempt=None, engine="pdflatex"):
    """Construct a Namespace-like options object for latex_build.run_build."""
    return SimpleNamespace(
        project=str(project),
        main=main,
        case=str(case),
        task=str(task),
        outdir=str(outdir),
        rebuild=rebuild,
        no_compile=no_compile,
        attempt=attempt,
        engine=engine,
    )


def test_layout(root, checks):
    """Verify file count/size limits, UTF-8 encoding, SKILL.md frontmatter, and path hygiene."""
    package_files = sorted(file_path for file_path in root.rglob("*") if file_path.is_file() and not file_path.is_symlink())
    require(condition=len(package_files) <= 50, message="layout: at most 50 files", checks=checks)
    require(
        condition=all(file_path.stat().st_size <= 500 * 1024 for file_path in package_files),
        message="layout: every file is at most 500 KiB",
        checks=checks,
    )
    require(
        condition=sum(file_path.stat().st_size for file_path in package_files) <= 2 * 1024 * 1024,
        message="layout: total size is at most 2 MiB",
        checks=checks,
    )
    file_texts = {}
    for file_path in package_files:
        file_texts[file_path] = file_path.read_bytes().decode("utf-8")
    require(condition=True, message="layout: every file is UTF-8 text", checks=checks)
    skill_md = root / "SKILL.md"
    require(
        condition=len(file_texts[skill_md].splitlines()) <= 180,
        message="layout: SKILL.md has at most 180 lines",
        checks=checks,
    )
    frontmatter_match = re.match(r"\A---\n(?P<body>.*?)\n---\n", file_texts[skill_md], re.DOTALL)
    require(condition=frontmatter_match is not None, message="layout: valid frontmatter delimiters", checks=checks)
    frontmatter_map = {}
    for fm_line in frontmatter_match.group("body").splitlines():
        field_match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$", fm_line)
        require(condition=field_match is not None, message="layout: frontmatter uses simple key/value lines", checks=checks)
        frontmatter_map[field_match.group(1)] = field_match.group(2)
    require(
        condition=set(frontmatter_map) == {"name", "description"},
        message="layout: frontmatter contains only name/description",
        checks=checks,
    )
    require(
        condition=frontmatter_map.get("name") == "weekly-skill",
        message="layout: frontmatter name is weekly-skill",
        checks=checks,
    )
    # Guard against leaking local user home paths in deliverable text files.
    abs_path_pattern = re.compile("C:" + r"\\Users\\" + "|/Use" + "rs/|/ho" + "me/")
    require(
        condition=not any(abs_path_pattern.search(content) for content in file_texts.values()),
        message="layout: no personal machine paths",
        checks=checks,
    )
    require(
        condition="SYNTHETIC" in file_texts[root / "resources/fixtures/synthetic.tex.log"],
        message="layout: bad log is marked synthetic",
        checks=checks,
    )


def test_synthetic_log(resources, checks):
    """Verify deterministic parsing of synthetic TeX errors, file-line locations, and rerun hints."""
    log_fixture = resources / "fixtures" / "synthetic.tex.log"
    log_text = log_fixture.read_text(encoding="utf-8")
    first_parse = lb.parse_tex_log(text=log_text, build_root="/virtual/build")
    second_parse = lb.parse_tex_log(text=log_text, build_root="/virtual/build")
    require(condition=first_parse == second_parse, message="negative: synthetic bad-log parsing is deterministic", checks=checks)
    require(condition=len(first_parse["errors"]) == 4, message="negative: all four synthetic errors are parsed", checks=checks)
    err_undef, err_mismatch, err_brace, err_opaque = first_parse["errors"]
    require(
        condition=err_undef["type"] == "undefined_control_sequence" and err_undef["line"] == 9,
        message="negative: undefined command and line are parsed",
        checks=checks,
    )
    require(condition=err_mismatch["type"] == "environment_mismatch", message="negative: environment mismatch is classified", checks=checks)
    require(
        condition=err_brace["file"] == "chapter.tex" and err_brace["line"] == 4,
        message="negative: file-line error location is retained",
        checks=checks,
    )
    require(condition=err_opaque["fix_candidates"] == [], message="negative: opaque error has no invented fix", checks=checks)
    require(condition=len(first_parse["rerun_warnings"]) == 1, message="negative: rerun warning is detected", checks=checks)


def test_positive(resources, temporary, checks):
    """Verify safe copy, static analysis, rebuild edit preservation, and input immutability."""
    proj_dir = resources / "template"
    case_file = resources / "case.example.json"
    task_file = resources / "task.example.md"
    out_dir = Path(temporary) / "positive-output"
    original_sha256 = lb.sha256_file(path=proj_dir / "main.tex")
    initial_result = lb.run_build(
        args=options(
            project=proj_dir,
            main="main.tex",
            case=case_file,
            task=task_file,
            outdir=out_dir,
            no_compile=True,
            attempt="initial",
        )
    )
    require(
        condition=initial_result["compile_status"] == "skipped" and initial_result["success"] is False,
        message="positive: explicit no-compile is honestly skipped",
        checks=checks,
    )
    require(
        condition=initial_result["static_issues"] == [],
        message="positive: valid synthetic labels and bibliography have no static issues",
        checks=checks,
    )
    require(
        condition=(
            initial_result["verification"]["references_resolved"]
            and initial_result["verification"]["citations_and_bibliography_resolved"]
        ),
        message="positive: references and citations resolve statically",
        checks=checks,
    )
    edit_main = out_dir / "source-copy" / "main.tex"
    require(
        condition=edit_main.is_file() and initial_result["pdf"] is None,
        message="positive: editable source exists without a fabricated PDF",
        checks=checks,
    )
    orig_text = edit_main.read_text(encoding="utf-8")
    edit_main.write_text(
        orig_text.replace("\\end{document}", "Synthetic retained edit.\n\\end{document}"),
        encoding="utf-8",
        newline="\n",
    )
    final_result = lb.run_build(
        args=options(
            project=proj_dir,
            main="main.tex",
            case=case_file,
            task=task_file,
            outdir=out_dir,
            rebuild=True,
            no_compile=True,
            attempt="final",
        )
    )
    require(
        condition="Synthetic retained edit." in edit_main.read_text(encoding="utf-8"),
        message="positive: rebuild preserves model edits",
        checks=checks,
    )
    require(
        condition=any(item["path"] == "main.tex" and item["change"] == "modified" for item in final_result["changes"]),
        message="positive: final hash diff records the edit",
        checks=checks,
    )
    require(
        condition=lb.sha256_file(path=proj_dir / "main.tex") == original_sha256,
        message="positive: original input remains byte-identical",
        checks=checks,
    )
    require(
        condition=(out_dir / "attempts/initial/result.json").is_file() and (out_dir / "attempts/final/result.json").is_file(),
        message="positive: initial and final evidence are both retained",
        checks=checks,
    )


def test_negative(temporary, checks):
    """Verify detection of broken TeX/Bib issues, unresolved contract fields, and honest partial status."""
    bad_root = Path(temporary) / "negative-project"
    bad_root.mkdir()
    bad_main = bad_root / "main.tex"
    bad_main.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\label{duplicate}\n\\section{A}\\label{duplicate}\n"
        "Missing \\ref{absent-label} and \\cite{present,absent-key}.\n"
        "\\begin{foo}\n\\end{bar}\n\\end{document}\n",
        encoding="utf-8",
        newline="\n",
    )
    (bad_root / "refs.bib").write_text(
        "@article{present, title={Synthetic}, author={Example}, year={2026}}\n",
        encoding="utf-8",
        newline="\n",
    )
    case_file = bad_root / "case.json"
    case_file.write_text(
        json.dumps({"case_id": "synthetic-negative", "output_contract": {"fields": ["case_id", "custom_required"]}}),
        encoding="utf-8",
    )
    task_file = bad_root / "task.md"
    task_file.write_text("SYNTHETIC NEGATIVE SELFTEST ONLY\n", encoding="utf-8")
    original_sha256 = lb.sha256_file(path=bad_main)
    out_dir = Path(temporary) / "negative-output"
    negative_result = lb.run_build(
        args=options(
            project=bad_root,
            main="main.tex",
            case=case_file,
            task=task_file,
            outdir=out_dir,
            attempt="initial",
        )
    )
    found_types = {item["type"] for item in negative_result["static_issues"]}
    expected_types = {"duplicate_label", "unresolved_ref", "unresolved_cite", "missing_cited_bib_key", "mismatched_environment"}
    require(
        condition=expected_types <= found_types,
        message="negative: broken project reports all expected issue classes",
        checks=checks,
    )
    require(
        condition=negative_result["compile_status"] in {"unavailable", "failed"} and negative_result["success"] is False,
        message="negative: broken or unavailable build never claims success",
        checks=checks,
    )
    if negative_result["compile_status"] == "unavailable":
        require(
            condition=negative_result["compiler"]["commands"] == [] and negative_result["pdf"] is None,
            message="negative: unavailable TeX has no fake commands or PDF",
            checks=checks,
        )
        require(
            condition=not (out_dir / "main.pdf").exists(),
            message="negative: unavailable TeX leaves no PDF artifact",
            checks=checks,
        )
    else:
        require(
            condition=negative_result["compiler"]["commands"] and negative_result["errors"],
            message="negative: real failed build retains commands and parsed errors",
            checks=checks,
        )
    require(
        condition=negative_result["custom_required"] is None and "custom_required" in negative_result["unpopulated_contract_fields"],
        message="negative: unknown contract field remains an explicit null",
        checks=checks,
    )
    require(
        condition=negative_result["status"] == "partial" and negative_result["uncertainty"],
        message="negative: partial status and limitations are disclosed",
        checks=checks,
    )
    require(
        condition=lb.sha256_file(path=bad_main) == original_sha256,
        message="negative: failed build does not modify original source",
        checks=checks,
    )


def test_actual_positive(resources, temporary, engine, checks):
    """Run an end-to-end TeX compilation and --rebuild cycle when a TeX engine is present."""
    if not shutil.which(engine) and not shutil.which("latexmk"):
        return "unavailable_not_run"
    out_dir = Path(temporary) / "actual-positive-output"
    initial_result = lb.run_build(
        args=options(
            project=resources / "template",
            main="main.tex",
            case=resources / "case.example.json",
            task=resources / "task.example.md",
            outdir=out_dir,
            attempt="actual",
            engine=engine,
        )
    )
    require(
        condition=initial_result["compile_status"] == "success" and initial_result["success"] is True,
        message="actual: real synthetic project compiles and converges",
        checks=checks,
    )
    require(
        condition=initial_result["verification"]["build_ready"],
        message="actual: PDF, references, and citations pass final checks",
        checks=checks,
    )
    pdf_file = out_dir / initial_result["pdf"]
    require(
        condition=pdf_file.is_file() and pdf_file.read_bytes().startswith(b"%PDF-"),
        message="actual: delivered PDF has a valid signature",
        checks=checks,
    )
    require(
        condition=initial_result["compiler"]["commands"] and initial_result["build_log"],
        message="actual: real command and log evidence exists",
        checks=checks,
    )
    if initial_result["compiler"].get("fallbacks"):
        require(
            condition=initial_result["compiler"]["commands"][0].get("superseded") is True,
            message="actual: unusable latexmk is retained as superseded evidence",
            checks=checks,
        )
    edit_main = out_dir / "source-copy" / "main.tex"
    edit_main.write_text(
        edit_main.read_text(encoding="utf-8").replace(
            "\\bibliographystyle{plain}",
            "A synthetic rebuild sentence.\\par\n\\bibliographystyle{plain}",
        ),
        encoding="utf-8",
        newline="\n",
    )
    final_result = lb.run_build(
        args=options(
            project=resources / "template",
            main="main.tex",
            case=resources / "case.example.json",
            task=resources / "task.example.md",
            outdir=out_dir,
            rebuild=True,
            attempt="final",
            engine=engine,
        )
    )
    require(
        condition=final_result["compile_status"] == "success" and final_result["success"] is True,
        message="actual: edited source-copy rebuild compiles and converges",
        checks=checks,
    )
    require(
        condition="A synthetic rebuild sentence." in edit_main.read_text(encoding="utf-8"),
        message="actual: rebuild preserves the edited source text",
        checks=checks,
    )
    require(
        condition=any(item["path"] == "main.tex" and item["change"] == "modified" for item in final_result["changes"]),
        message="actual: rebuild records the source hash change",
        checks=checks,
    )
    require(
        condition=(out_dir / "logs" / "actual" / "build.log").is_file() and (out_dir / "logs" / "final" / "build.log").is_file(),
        message="actual: initial and final build logs are retained",
        checks=checks,
    )
    final_pdf = out_dir / final_result["pdf"]
    require(
        condition=final_pdf.is_file() and final_pdf.read_bytes().startswith(b"%PDF-"),
        message="actual: final rebuilt PDF has a valid signature",
        checks=checks,
    )
    return "passed"


def build_arg_parser():
    """Construct the CLI argument parser for running synthetic and optional real-TeX self-tests."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-tex", action="store_true", help="Additionally run a real positive build; never installs TeX")
    parser.add_argument("--engine", choices=("pdflatex", "xelatex", "lualatex"), default="pdflatex")
    return parser


def main(argv=None):
    """CLI entry point for running layout, synthetic, and optional real-TeX self-tests."""
    parsed_args = build_arg_parser().parse_args(argv)
    res_dir = Path(__file__).resolve().parent
    skill_root = res_dir.parent
    recorded_checks = []
    tex_outcome = "not_requested"
    try:
        test_layout(root=skill_root, checks=recorded_checks)
        test_synthetic_log(resources=res_dir, checks=recorded_checks)
        with tempfile.TemporaryDirectory(prefix="latex-skill-selftest-") as temporary:
            test_positive(resources=res_dir, temporary=temporary, checks=recorded_checks)
            test_negative(temporary=temporary, checks=recorded_checks)
            if parsed_args.with_tex:
                tex_outcome = test_actual_positive(
                    resources=res_dir,
                    temporary=temporary,
                    engine=parsed_args.engine,
                    checks=recorded_checks,
                )
    except Exception as err:
        print(
            json.dumps(
                {"ok": False, "checks": recorded_checks, "error": str(err), "actual_tex_test": tex_outcome},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1
    print(
        json.dumps(
            {
                "ok": True,
                "positive": "passed",
                "negative": "passed",
                "check_count": len(recorded_checks),
                "actual_tex_test": tex_outcome,
                "actual_compilation_claimed": tex_outcome == "passed",
                "fixtures": "synthetic only",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
