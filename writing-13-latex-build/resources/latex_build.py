#!/usr/bin/env python3
"""Stdlib-only safe-copy LaTeX builds, repair rebuilds, and honest evidence."""

import argparse
import bisect
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

TOOL_NAME = "latex_build.py"
TOOL_VERSION = "2.0.0"
COPY_MARKER = ".latex-build-source-copy.json"
MAX_ENGINE_PASSES = 4
COMMAND_TIMEOUT_SECONDS = 180
SOURCE_EXTENSIONS = {".tex", ".bib", ".cls", ".sty"}
EDITABLE_EXTENSIONS = SOURCE_EXTENSIONS | {
    ".bst", ".def", ".cfg", ".clo", ".fd", ".bbx", ".cbx", ".lbx",
    ".ins", ".dtx", ".ist", ".mst", ".lua",
}
ASSET_EXTENSIONS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".gif", ".bmp",
    ".webp", ".csv", ".tsv", ".dat", ".txt", ".ttf", ".otf", ".pfb",
    ".afm", ".tfm", ".enc", ".map", ".json", ".xml",
}
LOGGED_SOURCE_EXTENSIONS = EDITABLE_EXTENSIONS | {".vrb", ".toc", ".aux"}
BASE_RESULT_FIELDS = [
    "case_id",
    "success",
    "compile_status",
    "engine",
    "passes",
    "errors",
    "warnings",
    "rerun_warnings",
    "converged",
    "static_issues",
    "static_issue_ids",
    "artifacts",
    "provenance",
    "output_contract_fields",
    "unpopulated_contract_fields",
]


class BuildInputError(ValueError):
    """Invalid or unsafe input paths/configuration."""


def sha256_bytes(data):
    """Return the lowercase hex SHA-256 digest of a bytes object."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    """Stream-hash a file in 1 MiB chunks and return its SHA-256 hex digest."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as file_handle:
        for chunk in iter(lambda: file_handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_bytes(path):
    """Read raw file contents as bytes."""
    with Path(path).open("rb") as file_handle:
        return file_handle.read()


def decode_utf8(data):
    """Decode bytes strictly as UTF-8."""
    return data.decode("utf-8")


def load_json(path):
    """Load a UTF-8 JSON file and enforce that the top-level value is a JSON object."""
    parsed_obj = json.loads(decode_utf8(data=read_bytes(path=path)))
    if not isinstance(parsed_obj, dict):
        raise BuildInputError("Case JSON must contain an object: %s" % path)
    return parsed_obj


def json_write_atomic(path, value):
    """Atomically serialize JSON with LF line endings via a sibling temporary file."""
    dst_path = Path(path)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    json_payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    tmp_fd, tmp_file = tempfile.mkstemp(
        prefix=dst_path.name + ".",
        suffix=".tmp",
        dir=str(dst_path.parent),
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8", newline="\n") as file_handle:
            file_handle.write(json_payload)
        os.replace(tmp_file, str(dst_path))
    except Exception:
        try:
            os.unlink(tmp_file)
        except OSError:
            pass
        raise


def text_write(path, text):
    """Write UTF-8 text using normalized LF line endings."""
    dst_path = Path(path)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with dst_path.open("w", encoding="utf-8", newline="\n") as file_handle:
        file_handle.write(text)


def is_within(path, directory):
    """Return True when resolved path is inside or equal to resolved directory."""
    try:
        Path(path).resolve().relative_to(Path(directory).resolve())
        return True
    except ValueError:
        return False


def relative_posix(path, root):
    """Return POSIX path relative to root when nested, otherwise resolved absolute POSIX path."""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).resolve().as_posix()


def validate_paths(project_arg, main_arg, case_arg, task_arg, outdir_arg):
    """Resolve and validate input project, main .tex, case/task files, and non-overlapping outdir."""
    proj_dir = Path(project_arg).expanduser().resolve()
    case_file = Path(case_arg).expanduser().resolve()
    task_file = Path(task_arg).expanduser().resolve()
    out_dir = Path(outdir_arg).expanduser().resolve()
    if not proj_dir.is_dir():
        raise BuildInputError("Project is not a directory: %s" % proj_dir)
    main_tex = Path(main_arg).expanduser()
    if not main_tex.is_absolute():
        main_tex = proj_dir / main_tex
    main_tex = main_tex.resolve()
    if not is_within(path=main_tex, directory=proj_dir) or not main_tex.is_file() or main_tex.suffix.lower() != ".tex":
        raise BuildInputError("Main must be an existing .tex file inside the project")
    if not case_file.is_file() or not task_file.is_file():
        raise BuildInputError("Case and task must be existing files")
    # Reject containment in either direction so inputs and build artifacts never mix.
    if is_within(path=out_dir, directory=proj_dir) or is_within(path=proj_dir, directory=out_dir):
        raise BuildInputError("Output directory and project must not contain one another")
    if out_dir.exists() and not out_dir.is_dir():
        raise BuildInputError("Output path exists but is not a directory")
    return proj_dir, main_tex, case_file, task_file, out_dir


def inventory_project(project):
    """Walk project tree deterministically, classifying files and recording SHA-256 hashes."""
    proj_root = Path(project).resolve()
    file_entries = []
    skipped_entries = []
    for current_dir, subdir_names, file_names in os.walk(str(proj_root)):
        subdir_names[:] = sorted(name for name in subdir_names if name not in {".git", ".svn", ".hg"})
        for file_name in sorted(file_names):
            cur_path = Path(current_dir) / file_name
            rel_path = cur_path.relative_to(proj_root).as_posix()
            ext = cur_path.suffix.lower()
            if ext == ".tex":
                entry_kind = "tex"
            elif ext == ".bib":
                entry_kind = "bib"
            elif ext == ".cls":
                entry_kind = "cls"
            elif ext == ".sty":
                entry_kind = "sty"
            elif ext in ASSET_EXTENSIONS:
                entry_kind = "asset"
            else:
                entry_kind = "other"
            file_record = {"path": rel_path, "kind": entry_kind, "symlink": cur_path.is_symlink()}
            if cur_path.is_symlink():
                file_record.update({"size": None, "sha256": None})
                skipped_entries.append({"path": rel_path, "reason": "symbolic link not followed"})
            elif cur_path.is_file():
                raw_data = read_bytes(path=cur_path)
                file_record.update({"size": len(raw_data), "sha256": sha256_bytes(data=raw_data)})
            else:
                file_record.update({"size": None, "sha256": None})
                skipped_entries.append({"path": rel_path, "reason": "not a regular file"})
            file_entries.append(file_record)
    file_entries.sort(key=lambda item: item["path"])
    return {
        "files": file_entries,
        "tex_files": [rec["path"] for rec in file_entries if rec["kind"] == "tex"],
        "bib_files": [rec["path"] for rec in file_entries if rec["kind"] == "bib"],
        "class_files": [rec["path"] for rec in file_entries if rec["kind"] == "cls"],
        "style_files": [rec["path"] for rec in file_entries if rec["kind"] == "sty"],
        "assets": [rec["path"] for rec in file_entries if rec["kind"] == "asset"],
        "other_files": [rec["path"] for rec in file_entries if rec["kind"] == "other"],
        "skipped": skipped_entries,
    }


def strip_comments(text):
    """Mask unescaped TeX line comments with spaces while preserving line/column positions."""
    cleaned_lines = []
    for raw_line in text.splitlines(True):
        comment_col = None
        for char_idx, char in enumerate(raw_line):
            if char != "%":
                continue
            bs_count = 0
            scan_idx = char_idx - 1
            while scan_idx >= 0 and raw_line[scan_idx] == "\\":
                bs_count += 1
                scan_idx -= 1
            if bs_count % 2 == 0:
                comment_col = char_idx
                break
        if comment_col is None:
            cleaned_lines.append(raw_line)
        else:
            line_eol = "\n" if raw_line.endswith("\n") else ""
            cleaned_lines.append(" " * comment_col + line_eol)
    return "".join(cleaned_lines)


def mask_verbatim(text):
    """Replace verbatim/code block interiors with spaces while keeping line numbers intact."""
    block_re = re.compile(
        r"\\begin\{(verbatim\*?|lstlisting|minted|comment)\}.*?"
        r"\\end\{\1\}",
        re.DOTALL,
    )

    def blank_block(match):
        return "".join("\n" if ch == "\n" else " " for ch in match.group(0))

    return block_re.sub(blank_block, text)


def clean_tex(text):
    """Strip TeX comments and verbatim interiors prior to static regex scanning."""
    return mask_verbatim(text=strip_comments(text=text))


def line_starts(text):
    """Return 0-based character offsets marking the beginning of each line."""
    return [0] + [match.end() for match in re.finditer("\n", text)]


def position(starts, offset):
    """Convert a character offset into 1-based (line, column) coordinates."""
    line_idx = bisect.bisect_right(starts, offset) - 1
    return line_idx + 1, offset - starts[line_idx] + 1


def source_line(text, line):
    """Return a trimmed excerpt (up to 300 chars) for the 1-based line number."""
    src_lines = text.splitlines()
    if 1 <= line <= len(src_lines):
        return src_lines[line - 1].strip()[:300]
    return ""


def occurrence(text, starts, match, key, command):
    """Build a standardized occurrence record for a matched TeX command."""
    line_num, col_num = position(starts=starts, offset=match.start())
    return {
        "key": key,
        "file": None,
        "line": line_num,
        "column": col_num,
        "command": command,
        "evidence": source_line(text=text, line=line_num),
    }


def extract_tex_occurrences(text):
    """Extract labels, cross-references, citations, bibitems, and begin/end environments."""
    cleaned_src = clean_tex(text=text)
    offsets = line_starts(text=cleaned_src)
    found_labels = []
    found_refs = []
    found_cites = []
    for match in re.finditer(r"\\label\s*\{([^{}]+)\}", cleaned_src):
        item_record = occurrence(
            text=cleaned_src,
            starts=offsets,
            match=match,
            key=match.group(1).strip(),
            command="label",
        )
        if item_record["key"]:
            found_labels.append(item_record)

    ref_cmds = "autoref|pageref|nameref|eqref|vref|fref|Cref|cref|Ref|ref"
    ref_re = re.compile(
        r"\\(?P<cmd>" + ref_cmds + r")\s*\*?\s*"
        r"(?:\[[^\]]*\]\s*)?\{(?P<keys>[^{}]*)\}"
    )
    for match in ref_re.finditer(cleaned_src):
        for ref_key in match.group("keys").split(","):
            ref_key = ref_key.strip()
            if ref_key:
                item_record = occurrence(
                    text=cleaned_src,
                    starts=offsets,
                    match=match,
                    key=ref_key,
                    command=match.group("cmd"),
                )
                found_refs.append(item_record)

    for match in re.finditer(r"\\hyperref\s*\[([^\]]+)\]", cleaned_src):
        ref_key = match.group(1).strip()
        if ref_key:
            found_refs.append(
                occurrence(
                    text=cleaned_src,
                    starts=offsets,
                    match=match,
                    key=ref_key,
                    command="hyperref",
                )
            )

    cite_cmds = (
        "citeyearpar|citeauthor|citeyear|citealp|citealt|parencite|textcite|"
        "autocite|footcite|smartcite|fullcite|citet|citep|nocite|cite"
    )
    cite_re = re.compile(
        r"\\(?P<cmd>" + cite_cmds + r")\s*\*?\s*"
        r"(?:\[[^\]]*\]\s*){0,2}\{(?P<keys>[^{}]*)\}"
    )
    for match in cite_re.finditer(cleaned_src):
        for cite_key in match.group("keys").split(","):
            cite_key = cite_key.strip()
            if cite_key and cite_key != "*":
                item_record = occurrence(
                    text=cleaned_src,
                    starts=offsets,
                    match=match,
                    key=cite_key,
                    command=match.group("cmd"),
                )
                found_cites.append(item_record)

    found_bibitems = []
    for match in re.finditer(r"\\bibitem\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}", cleaned_src):
        bib_key = match.group(1).strip()
        if bib_key:
            item_record = occurrence(
                text=cleaned_src,
                starts=offsets,
                match=match,
                key=bib_key,
                command="bibitem",
            )
            item_record["entry_type"] = "bibitem"
            found_bibitems.append(item_record)

    found_envs = []
    env_re = re.compile(r"\\(?P<kind>begin|end)\s*\{(?P<name>[^{}]+)\}")
    for match in env_re.finditer(cleaned_src):
        line_num, col_num = position(starts=offsets, offset=match.start())
        found_envs.append({
            "kind": match.group("kind"),
            "name": match.group("name").strip(),
            "line": line_num,
            "column": col_num,
            "evidence": source_line(text=cleaned_src, line=line_num),
        })
    return {
        "labels": found_labels,
        "references": found_refs,
        "citations": found_cites,
        "bibitems": found_bibitems,
        "environments": found_envs,
    }


def extract_bib_entries(text):
    """Extract citation keys and entry types from comment-stripped .bib text."""
    cleaned_bib = strip_comments(text=text)
    offsets = line_starts(text=cleaned_bib)
    bib_records = []
    entry_re = re.compile(
        r"@(?P<type>[A-Za-z]+)\s*[\{(]\s*(?P<key>[^,\s\}\)]+)\s*,",
        re.MULTILINE,
    )
    ignored_types = {"comment", "preamble", "string"}
    for match in entry_re.finditer(cleaned_bib):
        entry_kind = match.group("type").lower()
        if entry_kind in ignored_types:
            continue
        line_num, col_num = position(starts=offsets, offset=match.start())
        bib_records.append({
            "key": match.group("key").strip(),
            "entry_type": entry_kind,
            "file": None,
            "line": line_num,
            "column": col_num,
            "evidence": source_line(text=cleaned_bib, line=line_num),
        })
    return bib_records


def make_issue(issue_type, severity, message, file, line, evidence, details=None):
    """Construct a deterministic diagnostic issue dict with a content-derived ID."""
    issue_obj = {
        "type": issue_type,
        "severity": severity,
        "message": message,
        "file": file,
        "line": line,
        "evidence": evidence or "",
        "details": details or {},
    }
    canonical_json = json.dumps(issue_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    issue_obj["id"] = "LATEX-" + sha256_bytes(data=canonical_json.encode("utf-8"))[:16].upper()
    return issue_obj


def with_file(items, file):
    """Attach the relative source file path to a shallow copy of each occurrence dict."""
    tagged = []
    for entry in items:
        copied = dict(entry)
        copied["file"] = file
        tagged.append(copied)
    return tagged


def environment_issues(environments, file):
    """Detect unmatched, mismatched, and unclosed LaTeX begin/end environment pairs."""
    found_issues = []
    env_stack = []
    for env_tok in environments:
        if env_tok["kind"] == "begin":
            env_stack.append(env_tok)
            continue
        env_name = env_tok["name"]
        if not env_stack:
            found_issues.append(
                make_issue(
                    issue_type="unmatched_environment_end",
                    severity="error",
                    message="\\end{%s} has no matching \\begin." % env_name,
                    file=file,
                    line=env_tok["line"],
                    evidence=env_tok["evidence"],
                    details={"environment": env_name},
                )
            )
            continue
        if env_stack[-1]["name"] == env_name:
            env_stack.pop()
            continue
        expected_env = env_stack[-1]["name"]
        found_issues.append(
            make_issue(
                issue_type="mismatched_environment",
                severity="error",
                message="\\end{%s} closes \\begin{%s} instead of \\end{%s}." % (env_name, expected_env, expected_env),
                file=file,
                line=env_tok["line"],
                evidence=env_tok["evidence"],
                details={"found": env_name, "expected": expected_env, "begin_line": env_stack[-1]["line"]},
            )
        )
        active_names = [entry["name"] for entry in env_stack]
        if env_name in active_names:
            while env_stack and env_stack[-1]["name"] != env_name:
                unclosed_env = env_stack.pop()
                found_issues.append(
                    make_issue(
                        issue_type="unclosed_environment",
                        severity="error",
                        message="\\begin{%s} is not closed before \\end{%s}." % (unclosed_env["name"], env_name),
                        file=file,
                        line=unclosed_env["line"],
                        evidence=unclosed_env["evidence"],
                        details={"environment": unclosed_env["name"], "closed_by": env_name},
                    )
                )
            if env_stack:
                env_stack.pop()
    for unclosed_env in env_stack:
        found_issues.append(
            make_issue(
                issue_type="unclosed_environment",
                severity="error",
                message="\\begin{%s} has no matching \\end." % unclosed_env["name"],
                file=file,
                line=unclosed_env["line"],
                evidence=unclosed_env["evidence"],
                details={"environment": unclosed_env["name"]},
            )
        )
    return found_issues


def analyze_project(project, inventory=None):
    """Run static checks across .tex and .bib sources for labels, refs, citations, and environments."""
    proj_root = Path(project).resolve()
    proj_inv = inventory or inventory_project(project=proj_root)
    all_labels = []
    all_refs = []
    all_cites = []
    all_bibs = []
    all_issues = []
    tex_list = []
    bib_list = []

    for rel_path in proj_inv["tex_files"]:
        file_rec = next(rec for rec in proj_inv["files"] if rec["path"] == rel_path)
        if file_rec["symlink"] or file_rec["sha256"] is None:
            continue
        raw_bytes = read_bytes(path=proj_root / rel_path)
        try:
            src_text = decode_utf8(data=raw_bytes)
        except UnicodeDecodeError:
            src_text = raw_bytes.decode("utf-8", errors="replace")
            all_issues.append(
                make_issue(
                    issue_type="source_encoding",
                    severity="warning",
                    message="TeX source is not valid UTF-8; replacement characters were used for static analysis.",
                    file=rel_path,
                    line=1,
                    evidence="",
                    details={"encoding": "utf-8"},
                )
            )
        parsed_tex = extract_tex_occurrences(text=src_text)
        all_labels.extend(with_file(items=parsed_tex["labels"], file=rel_path))
        all_refs.extend(with_file(items=parsed_tex["references"], file=rel_path))
        all_cites.extend(with_file(items=parsed_tex["citations"], file=rel_path))
        all_bibs.extend(with_file(items=parsed_tex["bibitems"], file=rel_path))
        env_tokens = with_file(items=parsed_tex["environments"], file=rel_path)
        all_issues.extend(environment_issues(environments=env_tokens, file=rel_path))
        tex_list.append(rel_path)

    for rel_path in proj_inv["bib_files"]:
        file_rec = next(rec for rec in proj_inv["files"] if rec["path"] == rel_path)
        if file_rec["symlink"] or file_rec["sha256"] is None:
            continue
        raw_bytes = read_bytes(path=proj_root / rel_path)
        try:
            bib_text = decode_utf8(data=raw_bytes)
        except UnicodeDecodeError:
            bib_text = raw_bytes.decode("utf-8", errors="replace")
            all_issues.append(
                make_issue(
                    issue_type="source_encoding",
                    severity="warning",
                    message="Bib source is not valid UTF-8; replacement characters were used for static analysis.",
                    file=rel_path,
                    line=1,
                    evidence="",
                    details={"encoding": "utf-8"},
                )
            )
        all_bibs.extend(with_file(items=extract_bib_entries(text=bib_text), file=rel_path))
        bib_list.append(rel_path)

    label_map = {}
    for occ in all_labels:
        label_map.setdefault(occ["key"], []).append(occ)
    for label_key, locs in sorted(label_map.items()):
        if len(locs) < 2:
            continue
        first_loc = locs[0]
        for dup_loc in locs[1:]:
            all_issues.append(
                make_issue(
                    issue_type="duplicate_label",
                    severity="error",
                    message="Label %r is defined more than once." % label_key,
                    file=dup_loc["file"],
                    line=dup_loc["line"],
                    evidence=dup_loc["evidence"],
                    details={"key": label_key, "first": {"file": first_loc["file"], "line": first_loc["line"]}},
                )
            )

    for ref_item in all_refs:
        if ref_item["key"] not in label_map:
            all_issues.append(
                make_issue(
                    issue_type="unresolved_ref",
                    severity="error",
                    message="Reference key %r has no static \\label definition." % ref_item["key"],
                    file=ref_item["file"],
                    line=ref_item["line"],
                    evidence=ref_item["evidence"],
                    details={"key": ref_item["key"], "command": ref_item["command"]},
                )
            )

    bib_map = {}
    for bib_item in all_bibs:
        bib_map.setdefault(bib_item["key"], []).append(bib_item)
    for bib_key, locs in sorted(bib_map.items()):
        if len(locs) < 2:
            continue
        first_loc = locs[0]
        for dup_loc in locs[1:]:
            all_issues.append(
                make_issue(
                    issue_type="duplicate_bib_key",
                    severity="error",
                    message="Bib key %r is defined more than once." % bib_key,
                    file=dup_loc["file"],
                    line=dup_loc["line"],
                    evidence=dup_loc["evidence"],
                    details={"key": bib_key, "first": {"file": first_loc["file"], "line": first_loc["line"]}},
                )
            )

    missing_cites = {}
    for cite_item in all_cites:
        if cite_item["key"] not in bib_map:
            missing_cites.setdefault(cite_item["key"], []).append(cite_item)
            all_issues.append(
                make_issue(
                    issue_type="unresolved_cite",
                    severity="error",
                    message="Citation key %r has no static BibTeX entry." % cite_item["key"],
                    file=cite_item["file"],
                    line=cite_item["line"],
                    evidence=cite_item["evidence"],
                    details={"key": cite_item["key"], "command": cite_item["command"]},
                )
            )
    for missing_key, locs in sorted(missing_cites.items()):
        first_loc = locs[0]
        all_issues.append(
            make_issue(
                issue_type="missing_cited_bib_key",
                severity="error",
                message="Cited bibliography key %r is absent from all analyzed .bib files." % missing_key,
                file=first_loc["file"],
                line=first_loc["line"],
                evidence=first_loc["evidence"],
                details={"key": missing_key, "citation_count": len(locs)},
            )
        )

    all_issues.sort(key=lambda item: (item["file"] or "", item["line"] or 0, item["type"], item["id"]))
    return {
        "labels": all_labels,
        "references": all_refs,
        "citations": all_cites,
        "bib_entries": all_bibs,
        "analyzed_tex": tex_list,
        "analyzed_bib": bib_list,
        "static_issues": all_issues,
        "static_issue_ids": [item["id"] for item in all_issues],
        "limitations": [
            "Static analysis does not fully expand TeX macros or evaluate conditionals.",
            "Labels, references, citations, and input paths generated dynamically may be incomplete.",
        ],
    }


def normalize_log_path(value, build_root):
    """Normalize a file path extracted from a TeX log into POSIX relative form when possible."""
    if value is None:
        return None
    cleaned = value.strip().strip("'\"").replace("\\", "/")
    cleaned = re.sub(r"^\./", "", cleaned)
    if not cleaned:
        return None
    log_path = Path(cleaned)
    if log_path.is_absolute() and build_root:
        try:
            return log_path.resolve().relative_to(Path(build_root).resolve()).as_posix()
        except (ValueError, OSError):
            return log_path.as_posix()
    return log_path.as_posix()


def error_classification(message):
    """Classify a TeX log error line into (type, root_cause, fix_candidates)."""
    msg_lower = message.lower()
    if "could not find the script engine" in msg_lower:
        return (
            "toolchain_infrastructure",
            "latexmk could not start because its required script engine is unavailable.",
            ["Use the requested TeX engine directly and retain the failed latexmk command as superseded evidence."],
        )
    if "undefined control sequence" in msg_lower:
        return (
            "undefined_control_sequence",
            "TeX reported an undefined command at the logged location.",
            ["Check the command spelling near the logged line.", "Check whether the package that defines the command is loaded."],
        )
    if "file" in msg_lower and "not found" in msg_lower:
        return (
            "file_not_found",
            "TeX reported that a requested file was not found.",
            ["Check the logged file name and its path relative to the main file.", "Confirm that the required file or package is present in the project or TeX installation."],
        )
    if "missing $" in msg_lower or "displaymath should" in msg_lower:
        return (
            "math_mode",
            "TeX reported a math-mode delimiter or command problem.",
            ["Inspect math delimiters and math-only commands near the logged line."],
        )
    if "too many }" in msg_lower or "extra }" in msg_lower or "missing }" in msg_lower or "forgotten \\endgroup" in msg_lower:
        return (
            "brace_or_group",
            "TeX reported a brace or grouping problem.",
            ["Inspect brace and group matching near the logged line."],
        )
    if "\\begin" in msg_lower and "\\end" in msg_lower and "ended by" in msg_lower:
        return (
            "environment_mismatch",
            "LaTeX reported that an environment was closed by a different environment name.",
            ["Make the logged \\begin and \\end environment names match and inspect nested environments."],
        )
    if "emergency stop" in msg_lower or "fatal error" in msg_lower:
        return (
            "fatal_tex_error",
            "TeX stopped fatally; inspect the preceding logged error and raw context.",
            [],
        )
    if message.startswith("! Package "):
        return "package_error", "A LaTeX package reported the logged error.", []
    if message.startswith("! LaTeX Error:"):
        return "latex_error", "LaTeX reported the logged error; no more specific cause was inferred.", []
    return "tex_error", "TeX reported an error; see the raw log excerpt.", []


def update_tex_file_stack(stack, line):
    """Track TeX log parenthesized input file open/close nesting on a single log line."""
    pos = 0
    while pos < len(line):
        ch = line[pos]
        if ch == "(":
            open_match = re.match(r"\(([^\s()]+)", line[pos:])
            if open_match:
                candidate_file = open_match.group(1)
                ext = Path(candidate_file).suffix.lower()
                if ext in LOGGED_SOURCE_EXTENSIONS:
                    stack.append(candidate_file)
                pos += max(1, open_match.end())
                continue
        elif ch == ")" and stack:
            stack.pop()
        pos += 1


def parse_tex_log(text, build_root=None):
    """Parse real TeX log text; unknown locations stay null and unknown fixes stay empty."""
    log_lines = text.splitlines()
    parsed_errors = []
    parsed_warnings = []
    parsed_reruns = []
    file_stack = []
    active_err = None

    def current_file():
        if not file_stack:
            return None
        return normalize_log_path(value=file_stack[-1], build_root=build_root)

    def finish_pending():
        nonlocal active_err
        if active_err is not None:
            parsed_errors.append(active_err)
            active_err = None

    def new_error(message, log_line, file=None, line=None, context=None):
        err_type, root_cause, fix_hints = error_classification(message=message)
        return {
            "file": normalize_log_path(value=file, build_root=build_root) if file else current_file(),
            "line": line,
            "type": err_type,
            "message": message,
            "root_cause": root_cause,
            "fix_candidates": fix_hints,
            "log_line": log_line,
            "context": context if context is not None else log_lines[log_line - 1].strip(),
        }

    for line_no, raw_line in enumerate(log_lines, 1):
        trimmed = raw_line.strip()
        fl_match = re.match(r"^(?P<file>(?:\.?\.?[/\\]|[A-Za-z]:[/\\])?[^:\s][^:]*):(?P<line>\d+):\s*(?P<message>.+)$", trimmed)
        has_bang = trimmed.startswith("!")
        if fl_match and not has_bang:
            finish_pending()
            err_msg = fl_match.group("message").strip()
            parsed_errors.append(
                new_error(
                    message=err_msg,
                    log_line=line_no,
                    file=fl_match.group("file"),
                    line=int(fl_match.group("line")),
                    context=trimmed,
                )
            )
        elif "could not find the script engine" in trimmed.lower():
            finish_pending()
            parsed_errors.append(new_error(message=trimmed, log_line=line_no, context=trimmed))
        elif has_bang:
            finish_pending()
            active_err = new_error(message=trimmed, log_line=line_no)

        if active_err is not None:
            loc_match = re.match(r"^l\.(?P<line>\d+)(?P<context>.*)$", trimmed)
            if loc_match:
                active_err["line"] = int(loc_match.group("line"))
                active_err["context"] = (active_err["context"] + "\n" + trimmed).strip()

        warn_match = re.match(r"^((?:LaTeX|Package\s+[^:]+|Class\s+[^:]+)\s+Warning:\s*.*)$", trimmed)
        if warn_match:
            warn_msg = warn_match.group(1)
            line_hint = re.search(r"on input line\s+(\d+)", warn_msg)
            warn_item = {
                "type": "rerun" if re.search(r"\brerun\b", warn_msg, re.IGNORECASE) else "latex_warning",
                "message": warn_msg,
                "file": current_file(),
                "line": int(line_hint.group(1)) if line_hint else None,
                "log_line": line_no,
            }
            parsed_warnings.append(warn_item)
            if warn_item["type"] == "rerun":
                parsed_reruns.append(warn_item)

        update_tex_file_stack(stack=file_stack, line=raw_line)
    finish_pending()
    return {"errors": parsed_errors, "warnings": parsed_warnings, "rerun_warnings": parsed_reruns}


def safe_copy_project(project, outdir, inventory):
    """Copy editable sources and assets into outdir/source-copy with hash verification and marker guard."""
    copy_root = Path(outdir).resolve() / "source-copy"
    if copy_root.exists():
        marker_file = copy_root / COPY_MARKER
        if not copy_root.is_dir() or not marker_file.is_file():
            raise BuildInputError("Refusing to replace unmarked existing source-copy directory: %s" % copy_root)
        try:
            marker_meta = json.loads(decode_utf8(data=read_bytes(path=marker_file)))
        except Exception:
            raise BuildInputError("Refusing to replace source-copy with unreadable marker: %s" % copy_root)
        if marker_meta.get("generated_by") != TOOL_NAME:
            raise BuildInputError("Refusing to replace source-copy with foreign marker: %s" % copy_root)
        if not is_within(path=copy_root, directory=outdir) or copy_root == Path(outdir).resolve():
            raise BuildInputError("Unsafe source-copy path")
        shutil.rmtree(str(copy_root))

    copy_root.mkdir(parents=True)
    copied_paths = []
    skipped_paths = list(inventory["skipped"])
    allowed_exts = EDITABLE_EXTENSIONS | ASSET_EXTENSIONS
    for file_record in inventory["files"]:
        rel_path = file_record["path"]
        src_file = Path(project) / rel_path
        ext = src_file.suffix.lower()
        if file_record["symlink"] or file_record["sha256"] is None:
            continue
        if ext not in allowed_exts:
            skipped_paths.append({"path": rel_path, "reason": "extension not required for editable build copy"})
            continue
        dst_file = copy_root / rel_path
        if not is_within(path=dst_file, directory=copy_root):
            raise BuildInputError("Unsafe copied path: %s" % rel_path)
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src_file), str(dst_file))
        if sha256_file(path=dst_file) != file_record["sha256"]:
            raise BuildInputError("Copied file hash mismatch: %s" % rel_path)
        copied_paths.append(rel_path)

    marker_payload = {
        "generated_by": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "source_project": str(Path(project).resolve()),
        "copied_files": sorted(copied_paths),
    }
    json_write_atomic(path=copy_root / COPY_MARKER, value=marker_payload)
    return copy_root, sorted(copied_paths), skipped_paths


class CommandRunner:
    """Execute compilation subprocesses with timeout handling and persistent console logs."""

    def __init__(self, outdir, attempt):
        self.outdir = Path(outdir)
        self.logs = self.outdir / "logs" / attempt
        self.logs.mkdir(parents=True, exist_ok=True)
        self.records = []

    def run(self, argv, cwd, role):
        """Run one subprocess command, capturing stdout/stderr, exit code, and timing."""
        seq_no = len(self.records) + 1
        start_ts = time.monotonic()
        did_timeout = False
        ret_code = None
        try:
            proc_res = subprocess.run(
                argv,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                timeout=COMMAND_TIMEOUT_SECONDS,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            console_text = proc_res.stdout or ""
            ret_code = proc_res.returncode
        except subprocess.TimeoutExpired as timeout_err:
            did_timeout = True
            console_text = timeout_err.stdout or ""
            if isinstance(console_text, bytes):
                console_text = console_text.decode("utf-8", errors="replace")
            console_text += "\n[latex_build.py] Command timed out after %s seconds; no real exit code is available.\n" % COMMAND_TIMEOUT_SECONDS
        log_filename = "command-%02d-%s.console.log" % (seq_no, role)
        log_path = self.logs / log_filename
        text_write(path=log_path, text=console_text)
        cmd_entry = {
            "sequence": seq_no,
            "role": role,
            "argv": [str(arg) for arg in argv],
            "cwd": str(Path(cwd).resolve()),
            "exit_code": ret_code,
            "timed_out": did_timeout,
            "duration_seconds": round(time.monotonic() - start_ts, 6),
            "console_log": log_path.relative_to(self.outdir).as_posix(),
            "console_sha256": sha256_file(path=log_path),
        }
        self.records.append(cmd_entry)
        return cmd_entry


def remove_stale_main_outputs(main_copy):
    """Delete stale TeX/BibTeX build outputs next to main_copy before a fresh pass."""
    removed_names = []
    for ext in (".pdf", ".log", ".aux", ".bbl", ".blg", ".bcf", ".fls", ".fdb_latexmk", ".out", ".toc", ".run.xml"):
        artifact_path = Path(main_copy).with_suffix(ext)
        if artifact_path.is_file() and not artifact_path.is_symlink():
            artifact_path.unlink()
            removed_names.append(artifact_path.name)
    return removed_names


def compile_project(work_root, main_relative, outdir, requested_engine, no_compile, attempt):
    """Compile the safe copy via latexmk (with direct engine fallback) and archive evidence."""
    compiler_info = {
        "mode": "none",
        "requested_engine": requested_engine,
        "resolved_engine": None,
        "commands": [],
        "exit_codes": [],
        "passes": 0,
        "timed_out": False,
        "tool_errors": [],
        "fallbacks": [],
        "analysis_log": None,
        "build_log": None,
        "recorder": None,
        "pdf": None,
        "removed_stale_outputs": [],
        "converged": False,
        "convergence_basis": "Compilation was not attempted; convergence is not established.",
    }
    empty_diag = {"errors": [], "warnings": [], "rerun_warnings": []}
    if no_compile:
        return "skipped", compiler_info, empty_diag

    latexmk_bin = shutil.which("latexmk")
    engine_bin = shutil.which(requested_engine)
    if not latexmk_bin and not engine_bin:
        compiler_info["tool_errors"].append("Neither latexmk nor the requested engine %s is available." % requested_engine)
        return "unavailable", compiler_info, empty_diag

    main_in_copy = Path(work_root) / main_relative
    build_cwd = main_in_copy.parent
    cmd_runner = CommandRunner(outdir=outdir, attempt=attempt)
    compiler_info["removed_stale_outputs"] = remove_stale_main_outputs(main_copy=main_in_copy)
    log_dir = Path(outdir) / "logs" / attempt
    log_dir.mkdir(parents=True, exist_ok=True)
    log_chunks = []
    last_log_text = None
    last_log_rel = None
    diag_parsed = empty_diag
    pdf_src = Path(main_in_copy).with_suffix(".pdf")

    def capture_engine_log(pass_number):
        nonlocal last_log_text, last_log_rel, diag_parsed
        raw_engine_log = Path(main_in_copy).with_suffix(".log")
        captured_text = ""
        if raw_engine_log.is_file():
            captured_text = read_bytes(path=raw_engine_log).decode("utf-8", errors="replace")
            dst_log = log_dir / ("pass-%02d-%s.log" % (pass_number, main_in_copy.stem))
            text_write(path=dst_log, text=captured_text)
            last_log_rel = dst_log.relative_to(Path(outdir)).as_posix()
            log_chunks.append("===== RAW ENGINE LOG: %s =====\n%s" % (dst_log.name, captured_text))
        else:
            console_rel = cmd_runner.records[-1]["console_log"]
            captured_text = read_bytes(path=Path(outdir) / console_rel).decode("utf-8", errors="replace")
            last_log_rel = console_rel
            log_chunks.append("===== CONSOLE LOG (engine .log absent): %s =====\n%s" % (console_rel, captured_text))
        last_log_text = captured_text
        diag_parsed = parse_tex_log(text=captured_text, build_root=build_cwd)
        return diag_parsed

    build_ok = True
    use_direct_engine = not bool(latexmk_bin)
    if latexmk_bin:
        compiler_info["mode"] = "latexmk"
        compiler_info["resolved_engine"] = requested_engine
        engine_opt = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[requested_engine]
        latexmk_cmd = [
            latexmk_bin,
            engine_opt,
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-file-line-error",
            "-recorder",
            "-max_repeat=5",
            main_in_copy.name,
        ]
        cmd_record = cmd_runner.run(argv=latexmk_cmd, cwd=build_cwd, role="latexmk")
        compiler_info["passes"] = 1
        build_ok = cmd_record["exit_code"] == 0 and not cmd_record["timed_out"]
        diag_parsed = capture_engine_log(1)
        infra_fail = re.search(
            r"could not find the script engine|script engine 'perl'|perl.*(?:not installed|unavailable)",
            last_log_text or "",
            re.IGNORECASE,
        )
        # Fall back to direct engine invocation when latexmk fails solely due to missing Perl.
        if not build_ok and engine_bin and infra_fail:
            cmd_record["superseded"] = True
            compiler_info["fallbacks"].append({
                "from": "latexmk",
                "to": requested_engine,
                "superseded_sequence": cmd_record["sequence"],
                "reason": "latexmk could not start because its Perl script engine is unavailable; direct engine fallback was attempted.",
            })
            use_direct_engine = True

    if use_direct_engine:
        compiler_info["mode"] = "engine_after_latexmk_infrastructure_failure" if latexmk_bin else "engine"
        compiler_info["resolved_engine"] = engine_bin
        compiler_info["passes"] = 0
        engine_cmd = [
            engine_bin,
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-file-line-error",
            "-recorder",
            main_in_copy.name,
        ]
        pass1_rec = cmd_runner.run(argv=engine_cmd, cwd=build_cwd, role=requested_engine + "-pass-1")
        compiler_info["passes"] = 1
        build_ok = pass1_rec["exit_code"] == 0 and not pass1_rec["timed_out"]
        diag_parsed = capture_engine_log(1)
        bib_executed = False
        if build_ok:
            bcf_file = Path(main_in_copy).with_suffix(".bcf")
            aux_file = Path(main_in_copy).with_suffix(".aux")
            biber_bin = shutil.which("biber")
            bibtex_bin = shutil.which("bibtex")
            if bcf_file.is_file():
                if biber_bin:
                    cmd_record = cmd_runner.run(argv=[biber_bin, main_in_copy.stem], cwd=build_cwd, role="biber")
                    bib_executed = True
                    build_ok = cmd_record["exit_code"] == 0 and not cmd_record["timed_out"]
                else:
                    compiler_info["tool_errors"].append("A .bcf file requires biber, but biber is unavailable.")
                    build_ok = False
            elif aux_file.is_file() and "\\bibdata" in read_bytes(path=aux_file).decode("utf-8", errors="replace"):
                if bibtex_bin:
                    cmd_record = cmd_runner.run(argv=[bibtex_bin, main_in_copy.stem], cwd=build_cwd, role="bibtex")
                    bib_executed = True
                    build_ok = cmd_record["exit_code"] == 0 and not cmd_record["timed_out"]
                else:
                    compiler_info["tool_errors"].append("The aux file requests a bibliography, but bibtex is unavailable.")
                    build_ok = False
        need_rerun = bib_executed or bool(diag_parsed["rerun_warnings"])
        while build_ok and need_rerun and compiler_info["passes"] < MAX_ENGINE_PASSES:
            pass_idx = compiler_info["passes"] + 1
            cmd_record = cmd_runner.run(
                argv=engine_cmd,
                cwd=build_cwd,
                role="%s-pass-%d" % (requested_engine, pass_idx),
            )
            compiler_info["passes"] = pass_idx
            build_ok = cmd_record["exit_code"] == 0 and not cmd_record["timed_out"]
            diag_parsed = capture_engine_log(pass_idx)
            need_rerun = bool(diag_parsed["rerun_warnings"])
        if build_ok and need_rerun:
            compiler_info["tool_errors"].append("Rerun warnings remained after the bounded engine-pass limit.")

    compiler_info["commands"] = cmd_runner.records
    compiler_info["exit_codes"] = [entry["exit_code"] for entry in cmd_runner.records]
    compiler_info["timed_out"] = any(entry["timed_out"] for entry in cmd_runner.records if not entry.get("superseded"))
    if log_chunks:
        merged_log = log_dir / "build.log"
        text_write(path=merged_log, text="\n".join(log_chunks))
        compiler_info["build_log"] = merged_log.relative_to(Path(outdir)).as_posix()
    compiler_info["analysis_log"] = last_log_rel
    if diag_parsed["rerun_warnings"]:
        compiler_info["converged"] = False
        compiler_info["convergence_basis"] = "The final parsed engine log contains rerun warnings."
    elif last_log_text is not None:
        compiler_info["converged"] = True
        compiler_info["convergence_basis"] = "The final parsed engine log contains no rerun warnings."
    else:
        compiler_info["converged"] = False
        compiler_info["convergence_basis"] = "No final engine log was available."

    rec_fls = Path(main_in_copy).with_suffix(".fls")
    if rec_fls.is_file():
        rec_out = log_dir / (main_in_copy.stem + ".fls")
        shutil.copy2(str(rec_fls), str(rec_out))
        compiler_info["recorder"] = rec_out.relative_to(Path(outdir)).as_posix()

    pdf_dst = Path(outdir) / (main_in_copy.stem + ".pdf")
    if pdf_src.is_file():
        shutil.copy2(str(pdf_src), str(pdf_dst))
        compiler_info["pdf"] = pdf_dst.name
    elif pdf_dst.is_file() and not pdf_dst.is_symlink():
        pdf_dst.unlink()

    pdf_ok = False
    if compiler_info["pdf"]:
        verified_pdf = Path(outdir) / compiler_info["pdf"]
        pdf_ok = verified_pdf.stat().st_size > 5 and read_bytes(path=verified_pdf).startswith(b"%PDF-")
    compiler_info["pdf_valid"] = pdf_ok
    final_status = "success" if build_ok and not compiler_info["tool_errors"] and pdf_ok else "failed"
    return final_status, compiler_info, diag_parsed


def contract_fields(contract):
    """Return (top-level field names, optional schema-by-name) without inventing values."""
    if contract is None:
        return [], {}
    if isinstance(contract, list):
        names = []
        for item in contract:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name", item.get("key")), str):
                names.append(item.get("name", item.get("key")))
        return sorted(set(names)), {}
    if not isinstance(contract, dict):
        return [], {}
    for key in ("fields", "required_fields", "required"):
        value = contract.get(key)
        if isinstance(value, list):
            names, _ = contract_fields(contract=value)
            if key == "required" and isinstance(contract.get("properties"), dict):
                names = sorted(set(names) | set(contract["properties"].keys()))
            return names, contract.get("properties", {}) if isinstance(contract.get("properties"), dict) else {}
        if isinstance(value, dict):
            return sorted(value.keys()), value
    if isinstance(contract.get("properties"), dict):
        properties = contract["properties"]
        names = set(properties.keys())
        if isinstance(contract.get("required"), list):
            names.update(str(item) for item in contract["required"])
        return sorted(names), properties
    metadata = {"description", "title", "version", "additionalProperties", "$schema", "type"}
    return sorted(key for key in contract.keys() if key not in metadata), {}


def apply_output_contract(result, contract):
    """Populate contract-declared fields onto result without fabricating unknown values."""
    field_names, field_schemas = contract_fields(contract=contract)
    field_names = sorted(set(field_names) | set(BASE_RESULT_FIELDS))
    alias_map = {
        "status": result["compile_status"],
        "latex_map": "latex-map.json",
        "map": "latex-map.json",
        "commands": result["provenance"]["commands"],
        "exit_codes": [cmd_entry["exit_code"] for cmd_entry in result["provenance"]["commands"]],
        "log": result["artifacts"].get("build_log"),
        "pdf": result["artifacts"].get("pdf"),
        "source_copy": result["artifacts"].get("source_copy"),
    }
    missing_names = []
    for field_name in field_names:
        if field_name in {"output_contract_fields", "unpopulated_contract_fields"}:
            continue
        if field_name in result:
            continue
        if field_name in alias_map:
            result[field_name] = alias_map[field_name]
            continue
        field_schema = field_schemas.get(field_name, {}) if isinstance(field_schemas, dict) else {}
        if isinstance(field_schema, dict) and isinstance(field_schema.get("properties"), dict):
            sub_names, sub_schemas = contract_fields(contract=field_schema)
            result[field_name] = {}
            for sub_key in sub_names:
                if "default" in sub_schemas.get(sub_key, {}):
                    result[field_name][sub_key] = sub_schemas[sub_key]["default"]
                else:
                    result[field_name][sub_key] = None
                    missing_names.append(field_name + "." + sub_key)
        elif isinstance(field_schema, dict) and "default" in field_schema:
            result[field_name] = field_schema["default"]
        else:
            result[field_name] = None
            missing_names.append(field_name)
    result["output_contract_fields"] = field_names
    result["unpopulated_contract_fields"] = sorted(missing_names)
    return result


def utc_now():
    """Return current UTC timestamp in ISO-8601 format without microseconds."""
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def source_changes(original_inventory, final_inventory, main_relative):
    """Hash-level edit evidence; exclude the safety marker and generated main PDF."""
    allowed_exts = EDITABLE_EXTENSIONS | ASSET_EXTENSIONS
    generated_pdf = str(Path(main_relative).with_suffix(".pdf")).replace("\\", "/")
    before_map = {
        rec["path"]: rec
        for rec in original_inventory["files"]
        if Path(rec["path"]).suffix.lower() in allowed_exts and rec["path"] not in {COPY_MARKER, generated_pdf}
    }
    after_map = {
        rec["path"]: rec
        for rec in final_inventory["files"]
        if Path(rec["path"]).suffix.lower() in allowed_exts and rec["path"] not in {COPY_MARKER, generated_pdf}
    }
    changed_files = []
    for rel_path in sorted(set(before_map) | set(after_map)):
        prev_rec = before_map.get(rel_path)
        curr_rec = after_map.get(rel_path)
        prev_hash = prev_rec.get("sha256") if prev_rec else None
        curr_hash = curr_rec.get("sha256") if curr_rec else None
        if prev_hash == curr_hash:
            continue
        changed_files.append({
            "path": rel_path,
            "change": "added" if prev_rec is None else "deleted" if curr_rec is None else "modified",
            "before_sha256": prev_hash,
            "after_sha256": curr_hash,
        })
    return changed_files


def existing_source_copy(project, outdir):
    """Validate and return an existing tool-managed source-copy directory for --rebuild."""
    copy_root = Path(outdir).resolve() / "source-copy"
    marker_file = copy_root / COPY_MARKER
    if not copy_root.is_dir() or not marker_file.is_file():
        raise BuildInputError("--rebuild requires the marked source-copy from an initial run")
    marker_meta = load_json(path=marker_file)
    if marker_meta.get("generated_by") != TOOL_NAME:
        raise BuildInputError("Refusing to rebuild an unmarked or foreign source-copy")
    if marker_meta.get("source_project") != str(Path(project).resolve()):
        raise BuildInputError("source-copy belongs to a different original project")
    return copy_root, marker_meta


def run_build(args):
    """Execute the full inventory, safe-copy/rebuild, analysis, compilation, and evidence export flow."""
    proj_dir, main_tex, case_file, task_file, out_dir = validate_paths(
        project_arg=args.project,
        main_arg=args.main,
        case_arg=args.case,
        task_arg=args.task,
        outdir_arg=args.outdir,
    )
    case_data = load_json(path=case_file)
    if "case_id" not in case_data or not isinstance(case_data["case_id"], (str, int)) or not str(case_data["case_id"]).strip():
        raise BuildInputError("case.json requires a non-empty string or integer case_id")
    decode_utf8(data=read_bytes(path=task_file))
    attempt_tag = args.attempt or ("final" if args.rebuild else "initial")
    if not re.match(r"^[A-Za-z0-9_-]+$", attempt_tag):
        raise BuildInputError("Attempt name may contain only letters, digits, underscore, and hyphen")
    out_dir.mkdir(parents=True, exist_ok=True)
    main_rel = main_tex.relative_to(proj_dir).as_posix()
    orig_inv = inventory_project(project=proj_dir)
    if args.rebuild:
        work_dir, copy_marker = existing_source_copy(project=proj_dir, outdir=out_dir)
        copied_list = copy_marker.get("copied_files", [])
        skip_list = []
        if not (work_dir / main_rel).is_file():
            raise BuildInputError("Editable main .tex is missing from source-copy")
    else:
        work_dir, copied_list, skip_list = safe_copy_project(project=proj_dir, outdir=out_dir, inventory=orig_inv)

    # On rebuild, analyze the model-edited copy rather than discarding repairs by recopying.
    curr_inv = inventory_project(project=work_dir)
    static_analysis = analyze_project(project=work_dir, inventory=curr_inv)
    compile_stat, compiler_meta, log_diag = compile_project(
        work_root=work_dir,
        main_relative=main_rel,
        outdir=out_dir,
        requested_engine=args.engine,
        no_compile=args.no_compile,
        attempt=attempt_tag,
    )
    changed_files = source_changes(original_inventory=orig_inv, final_inventory=curr_inv, main_relative=main_rel)
    artifact_map = {
        "latex_map": "latex-map.json",
        "source_copy": "source-copy",
        "main_tex": "source-copy/" + main_rel,
        "build_log": compiler_meta["build_log"],
        "analysis_log": compiler_meta["analysis_log"],
        "recorder": compiler_meta.get("recorder"),
        "pdf": compiler_meta["pdf"],
        "attempt_result": "attempts/%s/result.json" % attempt_tag,
        "attempt_map": "attempts/%s/latex-map.json" % attempt_tag,
    }
    cmd_history = compiler_meta["commands"]
    prov_info = {
        "tool": {"name": TOOL_NAME, "version": TOOL_VERSION, "stdlib_only": True},
        "created_utc": utc_now(),
        "python_version": sys.version.split()[0],
        "project_root": str(proj_dir),
        "main": main_rel,
        "case_path": str(case_file),
        "case_sha256": sha256_file(path=case_file),
        "task_path": str(task_file),
        "task_sha256": sha256_file(path=task_file),
        "project_files": orig_inv["files"],
        "source_project_modified_by_tool": False,
        "source_copy": {
            "path": "source-copy",
            "copied_files": copied_list,
            "skipped_files": skip_list,
            "initial_copy_hashes_verified": True,
            "rebuild_preserved_edits": bool(args.rebuild),
        },
        "final_source_files": curr_inv["files"],
        "build_root": str((work_dir / main_rel).parent.resolve()),
        "attempt": attempt_tag,
        "commands": cmd_history,
        "analysis_log_sha256": (
            sha256_file(path=out_dir / compiler_meta["analysis_log"]) if compiler_meta["analysis_log"] else None
        ),
    }
    build_passed = (
        compile_stat == "success"
        and bool(cmd_history)
        and all(entry["exit_code"] == 0 and not entry["timed_out"] for entry in cmd_history if not entry.get("superseded"))
        and compiler_meta["converged"] is True
        and not log_diag["errors"]
    )
    issue_kinds = {item["type"] for item in static_analysis["static_issues"]}
    warn_joined = "\n".join(item["message"] for item in log_diag["warnings"])
    refs_clean = "unresolved_ref" not in issue_kinds and not re.search(r"reference.*undefined", warn_joined, re.IGNORECASE)
    cites_clean = not ({"unresolved_cite", "missing_cited_bib_key"} & issue_kinds) and not re.search(r"citation.*undefined", warn_joined, re.IGNORECASE)
    uncertainty_notes = []
    if compile_stat == "unavailable":
        uncertainty_notes.append("No usable TeX toolchain was found; no compilation or PDF generation was attempted.")
    elif compile_stat == "skipped":
        uncertainty_notes.append("Compilation was explicitly skipped; source checks do not establish PDF reproducibility.")
    elif compile_stat == "failed":
        uncertainty_notes.append("The final build did not produce a verified converged PDF; inspect the authentic final log.")

    result_doc = {
        "schema_version": "2.0",
        "case_id": case_data["case_id"],
        "status": "partial",
        "pipeline_status": "Editable copy and build evidence saved; review and complete the task-specific result fields.",
        "task_complete": False,
        "success": build_passed,
        "compile_status": compile_stat,
        "engine": args.engine,
        "passes": compiler_meta["passes"],
        "errors": log_diag["errors"],
        "warnings": log_diag["warnings"],
        "rerun_warnings": log_diag["rerun_warnings"],
        "converged": compiler_meta["converged"],
        "static_issues": static_analysis["static_issues"],
        "static_issue_ids": static_analysis["static_issue_ids"],
        "main_tex": artifact_map["main_tex"],
        "pdf": compiler_meta["pdf"],
        "build_log": compiler_meta["build_log"],
        "sources": [],
        "changes": changed_files,
        "uncertainty": uncertainty_notes,
        "artifacts": artifact_map,
        "compiler": compiler_meta,
        "verification": {
            "actual_tex_invoked": bool(cmd_history),
            "editable_main_exists": (work_dir / main_rel).is_file(),
            "pdf_valid": bool(compiler_meta.get("pdf_valid", False)),
            "references_resolved": bool(refs_clean),
            "citations_and_bibliography_resolved": bool(cites_clean),
            "converged": compiler_meta["converged"],
            "build_ready": bool(build_passed and refs_clean and cites_clean),
            "task_requirements_reviewed": False,
        },
        "provenance": prov_info,
    }
    apply_output_contract(result=result_doc, contract=case_data.get("output_contract"))
    map_doc = {
        "schema_version": "2.0",
        "case_id": case_data["case_id"],
        "project_root": str(proj_dir),
        "analysis_root": "source-copy",
        "main": main_rel,
        "inventory": curr_inv,
        "original_inventory": orig_inv,
        "labels": static_analysis["labels"],
        "references": static_analysis["references"],
        "citations": static_analysis["citations"],
        "bib_entries": static_analysis["bib_entries"],
        "analyzed_tex": static_analysis["analyzed_tex"],
        "analyzed_bib": static_analysis["analyzed_bib"],
        "static_issues": static_analysis["static_issues"],
        "static_issue_ids": static_analysis["static_issue_ids"],
        "source_changes": changed_files,
        "limitations": static_analysis["limitations"],
        "compile": {
            "status": compile_stat,
            "mode": compiler_meta["mode"],
            "requested_engine": args.engine,
            "resolved_engine": compiler_meta["resolved_engine"],
            "passes": compiler_meta["passes"],
            "converged": compiler_meta["converged"],
            "analysis_log": compiler_meta["analysis_log"],
            "recorder": compiler_meta.get("recorder"),
            "pdf": compiler_meta["pdf"],
        },
        "provenance": {
            "case_sha256": prov_info["case_sha256"],
            "task_sha256": prov_info["task_sha256"],
            "project_files": orig_inv["files"],
            "created_utc": prov_info["created_utc"],
        },
    }
    attempt_subdir = out_dir / "attempts" / attempt_tag
    attempt_subdir.mkdir(parents=True, exist_ok=True)
    if compiler_meta["pdf"]:
        shutil.copy2(str(out_dir / compiler_meta["pdf"]), str(attempt_subdir / compiler_meta["pdf"]))
    json_write_atomic(path=attempt_subdir / "latex-map.json", value=map_doc)
    json_write_atomic(path=attempt_subdir / "result.json", value=result_doc)
    json_write_atomic(path=out_dir / "latex-map.json", value=map_doc)
    json_write_atomic(path=out_dir / "result.json", value=result_doc)
    return result_doc


def build_parser():
    """Construct the CLI argument parser for latex_build.py."""
    cli_parser = argparse.ArgumentParser(description=__doc__)
    cli_parser.add_argument("--project", required=True, help="Existing LaTeX project directory")
    cli_parser.add_argument("--main", required=True, help="Main .tex inside the project")
    cli_parser.add_argument("--case", required=True, help="case.json with case_id and output_contract")
    cli_parser.add_argument("--task", required=True, help="UTF-8 task.md")
    cli_parser.add_argument("--outdir", required=True, help="Separate output directory")
    cli_parser.add_argument("--engine", choices=("pdflatex", "xelatex", "lualatex"), default="pdflatex")
    cli_parser.add_argument("--no-compile", action="store_true", help="Inventory and static analysis only")
    cli_parser.add_argument("--rebuild", action="store_true", help="Preserve and rebuild the existing edited source-copy")
    cli_parser.add_argument("--attempt", help="Evidence label, for example initial, final, or repair2")
    return cli_parser


def main(argv=None):
    """Parse CLI arguments, execute run_build, and print a compact JSON status summary."""
    parsed_args = build_parser().parse_args(argv)
    try:
        build_res = run_build(args=parsed_args)
    except (BuildInputError, OSError, UnicodeError, json.JSONDecodeError) as err:
        print("%s: %s" % (TOOL_NAME, err), file=sys.stderr)
        return 2
    print(json.dumps({
        "case_id": build_res["case_id"],
        "attempt": build_res["provenance"]["attempt"],
        "compile_status": build_res["compile_status"],
        "success": build_res["success"],
        "static_issue_count": len(build_res["static_issues"]),
        "output_contract_missing_values": build_res["unpopulated_contract_fields"],
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
