#!/usr/bin/env python3
"""Zero-dependency Methods & Experiments multi-format extractor (planned vs observed + exact Fraction SI equivalence) & 6-pillar reproducibility auditor (Writing-09 V3)."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any

SCAN_EXTS = {".yaml", ".yml", ".json", ".toml", ".ini", ".cfg", ".py", ".sh", ".bash", ".log", ".txt", ".md", ".csv"}
SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "node_modules"}

KEY_ALIASES = {
    "lr": "learning_rate",
    "learning-rate": "learning_rate",
    "init_lr": "learning_rate",
    "base_lr": "learning_rate",
    "bs": "batch_size",
    "batch-size": "batch_size",
    "train_batch_size": "batch_size",
    "seed": "random_seed",
    "random-seed": "random_seed",
    "epoch": "epochs",
    "num_epochs": "epochs",
    "max_epochs": "epochs",
    "wd": "weight_decay",
    "weight-decay": "weight_decay",
    "max_len": "max_length",
    "seq_len": "max_length",
    "temp": "temperature",
}

# Exact Fraction SI unit normalization table: unit -> (dimension, canonical_unit, Fraction multiplier)
UNIT_TABLE: dict[str, tuple[str, str, Fraction]] = {
    # Time -> s
    "ns": ("time", "s", Fraction(1, 10**9)),
    "us": ("time", "s", Fraction(1, 10**6)),
    "μs": ("time", "s", Fraction(1, 10**6)),
    "µs": ("time", "s", Fraction(1, 10**6)),
    "ms": ("time", "s", Fraction(1, 10**3)),
    "s": ("time", "s", Fraction(1)),
    "sec": ("time", "s", Fraction(1)),
    "secs": ("time", "s", Fraction(1)),
    "second": ("time", "s", Fraction(1)),
    "seconds": ("time", "s", Fraction(1)),
    "min": ("time", "s", Fraction(60)),
    "mins": ("time", "s", Fraction(60)),
    "minute": ("time", "s", Fraction(60)),
    "minutes": ("time", "s", Fraction(60)),
    "h": ("time", "s", Fraction(3600)),
    "hr": ("time", "s", Fraction(3600)),
    "hrs": ("time", "s", Fraction(3600)),
    "hour": ("time", "s", Fraction(3600)),
    "hours": ("time", "s", Fraction(3600)),
    # Mass -> g
    "ng": ("mass", "g", Fraction(1, 10**9)),
    "ug": ("mass", "g", Fraction(1, 10**6)),
    "μg": ("mass", "g", Fraction(1, 10**6)),
    "µg": ("mass", "g", Fraction(1, 10**6)),
    "mg": ("mass", "g", Fraction(1, 10**3)),
    "g": ("mass", "g", Fraction(1)),
    "kg": ("mass", "g", Fraction(1000)),
    # Volume -> L
    "nL": ("volume", "L", Fraction(1, 10**9)),
    "nl": ("volume", "L", Fraction(1, 10**9)),
    "uL": ("volume", "L", Fraction(1, 10**6)),
    "ul": ("volume", "L", Fraction(1, 10**6)),
    "μL": ("volume", "L", Fraction(1, 10**6)),
    "µL": ("volume", "L", Fraction(1, 10**6)),
    "μl": ("volume", "L", Fraction(1, 10**6)),
    "µl": ("volume", "L", Fraction(1, 10**6)),
    "mL": ("volume", "L", Fraction(1, 10**3)),
    "ml": ("volume", "L", Fraction(1, 10**3)),
    "L": ("volume", "L", Fraction(1)),
    # Length -> m
    "nm": ("length", "m", Fraction(1, 10**9)),
    "um": ("length", "m", Fraction(1, 10**6)),
    "μm": ("length", "m", Fraction(1, 10**6)),
    "µm": ("length", "m", Fraction(1, 10**6)),
    "mm": ("length", "m", Fraction(1, 10**3)),
    "cm": ("length", "m", Fraction(1, 100)),
    "m": ("length", "m", Fraction(1)),
    "km": ("length", "m", Fraction(1000)),
    # Voltage -> V
    "uV": ("voltage", "V", Fraction(1, 10**6)),
    "μV": ("voltage", "V", Fraction(1, 10**6)),
    "µV": ("voltage", "V", Fraction(1, 10**6)),
    "mV": ("voltage", "V", Fraction(1, 10**3)),
    "V": ("voltage", "V", Fraction(1)),
    "kV": ("voltage", "V", Fraction(1000)),
    # Power -> W
    "uW": ("power", "W", Fraction(1, 10**6)),
    "μW": ("power", "W", Fraction(1, 10**6)),
    "µW": ("power", "W", Fraction(1, 10**6)),
    "mW": ("power", "W", Fraction(1, 10**3)),
    "W": ("power", "W", Fraction(1)),
    "kW": ("power", "W", Fraction(1000)),
    # Pressure -> Pa
    "Pa": ("pressure", "Pa", Fraction(1)),
    "kPa": ("pressure", "Pa", Fraction(1000)),
    "MPa": ("pressure", "Pa", Fraction(10**6)),
    "GPa": ("pressure", "Pa", Fraction(10**9)),
    # Frequency -> Hz
    "Hz": ("frequency", "Hz", Fraction(1)),
    "kHz": ("frequency", "Hz", Fraction(1000)),
    "MHz": ("frequency", "Hz", Fraction(10**6)),
    "GHz": ("frequency", "Hz", Fraction(10**9)),
    # Memory -> B (SI decimal + IEC binary)
    "B": ("memory", "B", Fraction(1)),
    "KB": ("memory", "B", Fraction(1000)),
    "MB": ("memory", "B", Fraction(10**6)),
    "GB": ("memory", "B", Fraction(10**9)),
    "TB": ("memory", "B", Fraction(10**12)),
    "KiB": ("memory", "B", Fraction(1024)),
    "MiB": ("memory", "B", Fraction(1024**2)),
    "GiB": ("memory", "B", Fraction(1024**3)),
    "TiB": ("memory", "B", Fraction(1024**4)),
    # Molar concentration -> M
    "nM": ("molarity", "M", Fraction(1, 10**9)),
    "uM": ("molarity", "M", Fraction(1, 10**6)),
    "μM": ("molarity", "M", Fraction(1, 10**6)),
    "µM": ("molarity", "M", Fraction(1, 10**6)),
    "mM": ("molarity", "M", Fraction(1, 10**3)),
    "M": ("molarity", "M", Fraction(1)),
    # Mass concentration -> g/L
    "ug/L": ("mass_conc", "g/L", Fraction(1, 10**6)),
    "μg/L": ("mass_conc", "g/L", Fraction(1, 10**6)),
    "µg/L": ("mass_conc", "g/L", Fraction(1, 10**6)),
    "ug/mL": ("mass_conc", "g/L", Fraction(1, 1000)),
    "μg/mL": ("mass_conc", "g/L", Fraction(1, 1000)),
    "µg/mL": ("mass_conc", "g/L", Fraction(1, 1000)),
    "mg/L": ("mass_conc", "g/L", Fraction(1, 1000)),
    "mg/mL": ("mass_conc", "g/L", Fraction(1)),
    "g/L": ("mass_conc", "g/L", Fraction(1)),
    # Percent
    "%": ("percent", "%", Fraction(1)),
}

UNIT_ALTERNATION = "|".join(sorted((re.escape(u) for u in UNIT_TABLE), key=len, reverse=True))
QTY_EXACT_RE = re.compile(
    rf"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*({UNIT_ALTERNATION})?\s*$"
)
QTY_INLINE_RE = re.compile(
    rf"(?<![A-Za-z0-9_.\-])([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:\s*({UNIT_ALTERNATION})(?![A-Za-z0-9_/]))?(?![A-Za-z0-9_])"
)

# Parameter extraction patterns
KV_LINE_RE = re.compile(
    rf"^\s*['\"]?([A-Za-z][A-Za-z0-9_\-\.]{{1,42}})['\"]?\s*[:=]\s*['\"]?([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*(?:{UNIT_ALTERNATION}))?|[A-Za-z0-9_.\-/+]+)['\"]?"
)
INLINE_KV_RE = re.compile(
    rf"(?<![A-Za-z0-9_\-])([A-Za-z][A-Za-z0-9_\-]{{1,36}})\s*=\s*['\"]?([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*(?:{UNIT_ALTERNATION}))?|[A-Za-z0-9_.\-/+]+)['\"]?"
)
CLI_FLAG_RE = re.compile(
    rf"--([A-Za-z][A-Za-z0-9_\-]{{1,36}})(?:=|\s+)['\"]?([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*(?:{UNIT_ALTERNATION}))?|[^\s\"'#,;]+)['\"]?"
)
ARGPARSE_RE = re.compile(
    r"add_argument\(\s*['\"]--([A-Za-z][A-Za-z0-9_\-]{1,36})['\"][^)]*?default\s*=\s*([^,\)]+)"
)

OBSERVED_PATH_RE = re.compile(
    r"(?:^|[/\\_\-])(log|logs|stdout|stderr|metric|metrics|result|results|eval|run_?\d*|output|summary|history|report|benchmark|measured|observed|final_info|trace)(?:$|[/\\_\-\.])",
    re.IGNORECASE,
)
OBSERVED_LINE_RE = re.compile(
    r"(?:^\s*\[(?:INFO|LOG|RUN|EVAL|OBSERVED|MEASURED)\]|^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}|\b(?:observed|measured|actual|final_info|test_acc|val_loss|val_acc|elapsed|throughput|epoch\s+\d+/\d+)\b)",
    re.IGNORECASE,
)

# 6 Mandatory Reproducibility Pillars (exact V3 names)
MANDATORY_PILLARS: list[tuple[str, re.Pattern[str]]] = [
    (
        "problem_and_method",
        re.compile(r"\b(problem|formulation|objective|methods?|procedures?|algorithms?|steps?|pipeline|workflow)\b|问题定义|方法|步骤|算法|流程", re.I),
    ),
    (
        "dataset_and_splits",
        re.compile(r"\b(datasets?|corpus|preprocessing|splits?|train(?:ing)?[/\- ]val|cross[- ]validation)\b|数据集|预处理|划分|训练集", re.I),
    ),
    (
        "baselines_and_fair_budget",
        re.compile(r"\b(baselines?|comparisons?|ablations?|fair(?:ness)?|same[- ]budget|matched[- ]budget|control(?:led)?)\b|基线|对照|同预算|消融|公平比较", re.I),
    ),
    (
        "hyperparameters_and_seeds",
        re.compile(r"\b(hyperparameters?|parameters?|learning[_ ]rate|batch[_ ]size|random[_ ]seeds?|seeds?|repeats?)\b|超参数|参数表|随机种子|重复次数", re.I),
    ),
    (
        "metrics_and_statistics",
        re.compile(r"\b(metrics?|accuracy|f1|auc|rmse|mae|loss|p[- ]value|confidence\s+interval|std|standard\s+deviation|significance|wilcoxon|t[- ]test)\b|评价指标|指标|统计|置信区间|标准差|显著性", re.I),
    ),
    (
        "compute_and_environment",
        re.compile(r"\b(compute|hardware|gpu|cpu|ram|memory|software|version|pytorch|tensorflow|environment|reproduc\w*|limitations?|failure\s+modes?)\b|算力|硬件|软件版本|运行环境|复现|局限|限制|失效", re.I),
    ),
]

LEAKAGE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "test_set_tuning_leakage",
        re.compile(
            r"(?:tun(?:e|ed|ing)|select(?:ed|ing)?|optimiz(?:e|ed|ing)|early[- ]stop(?:ping|ped)?|choos(?:e|ing))[^.\n]{0,80}\b(?:on|using|via|with)\s+(?:the\s+)?test\s+(?:set|split|data)"
            r"|在测试集上(?:调参|选择超参|早停|寻优)|利用测试集(?:调参|选择模型)",
            re.I,
        ),
    ),
    (
        "presplit_preprocessing_leakage",
        re.compile(
            r"(?:fit(?:ted|ting)?|comput(?:e|ed|ing)|normaliz(?:e|ed|ing)|standardiz(?:e|ed|ing)|scal(?:e|ed|ing)|imput(?:e|ed|ing))[^.\n]{0,80}\b(?:full|entire|whole|all)\s+(?:dataset|data|samples)[^.\n]{0,40}\bbefore\s+split"
            r"|划分前对(?:全部|整个|全量)数据(?:归一化|标准化|拟合|填补)",
            re.I,
        ),
    ),
    (
        "test_in_training_leakage",
        re.compile(
            r"(?:includ(?:e|ed|ing)|mix(?:ed|ing)?|merg(?:e|ed|ing))[^.\n]{0,50}\btest\s+(?:set|samples|data)[^.\n]{0,40}\b(?:in(?:to)?|during)\s+train"
            r"|测试集(?:混入|参与)训练",
            re.I,
        ),
    ),
]

BOILERPLATE_LIMITATION_RE = re.compile(
    r"(?:future\s+work\s+will\s+(?:improve|explore|address|extend)|left\s+(?:for|as)\s+future\s+work|more\s+experiments\s+will\s+be\s+conducted|未来工作将进一步(?:改进|探索|完善))",
    re.I,
)

MISSING_MARKER_RE = re.compile(r"\[MISSING:\s*author_confirm(?:\s*[-:]\s*([^\]]+))?\]", re.I)

IGNORE_PROSE_NUM_CTX_RE = re.compile(
    r"(?:^\s*#{1,6}\s|^\s*\d+\.\s|\b(?:Step|Table|Tab\.|Figure|Fig\.|Eq\.|Equation|Section|Sec\.|Appendix|Algorithm|Alg\.|Listing|Phase|Pass|Pillar|Q)\s*\(?$|\[\s*$)",
    re.I,
)

STOP_KEYS = {
    "import", "from", "def", "class", "return", "if", "else", "elif", "for", "while", "try", "except",
    "true", "false", "none", "null", "http", "https", "file", "line", "note", "todo", "echo", "export",
}


def norm_param_name(k: str) -> str:
    """Normalize dotted/hyphenated parameter keys into canonical alias names."""
    normalized_key = k.strip().lower().replace("-", "_")
    leaf_key = normalized_key.split(".")[-1]
    return KEY_ALIASES.get(normalized_key, KEY_ALIASES.get(leaf_key, normalized_key))


def frac_to_clean_str(f: Fraction) -> str:
    """Render an exact Fraction cleanly without '/1' for integer denominators."""
    if f.denominator == 1:
        return str(f.numerator)
    return f"{f.numerator}/{f.denominator}"


def parse_quantity(raw_str: str) -> dict[str, Any] | None:
    """Parse a numeric value (with optional SI unit) into exact canonical Fraction."""
    cleaned_val = raw_str.strip().strip("\"',;")
    qty_match = QTY_EXACT_RE.match(cleaned_val)
    if not qty_match:
        return None
    num_text = qty_match.group(1)
    unit_text = qty_match.group(2) or ""
    try:
        raw_frac = Fraction(num_text)
    except Exception:
        return None

    if unit_text:
        if unit_text not in UNIT_TABLE:
            return None
        dimension, canon_unit, scale_factor = UNIT_TABLE[unit_text]
        canonical_frac = raw_frac * scale_factor
        return {
            "raw_value": cleaned_val,
            "numeric_str": num_text,
            "unit": unit_text,
            "dimension": dimension,
            "canonical_unit": canon_unit,
            "canonical_fraction": frac_to_clean_str(f=canonical_frac),
            "canonical_float": float(canonical_frac),
            "raw_fraction": frac_to_clean_str(f=raw_frac),
        }
    return {
        "raw_value": cleaned_val,
        "numeric_str": num_text,
        "unit": "",
        "dimension": "dimensionless",
        "canonical_unit": "",
        "canonical_fraction": frac_to_clean_str(f=raw_frac),
        "canonical_float": float(raw_frac),
        "raw_fraction": frac_to_clean_str(f=raw_frac),
    }


def classify_origin_stage(rel_path: str, ext: str, line_text: str = "") -> str:
    """Classify provenance strictly as 'planned' (config/code/script) vs 'observed' (logs/metrics/results)."""
    if ext in {".log", ".out"}:
        return "observed"
    if OBSERVED_PATH_RE.search(rel_path):
        return "observed"
    # Distinguish logged result CSVs from parameter-grid/sweep configuration CSVs.
    if ext == ".csv" and not re.search(r"config|param|grid|plan|sweep", rel_path, re.I):
        return "observed"
    if ext in {".txt", ".md"} and line_text and OBSERVED_LINE_RE.search(line_text):
        return "observed"
    return "planned"


def _find_json_key_line(lines: list[str], key_leaf: str) -> int:
    """Locate the one-based line number of a leaf key within pretty-printed JSON text."""
    key_pattern = re.compile(rf'"{re.escape(key_leaf)}"\s*:')
    for line_idx, line_text in enumerate(lines, start=1):
        if key_pattern.search(line_text):
            return line_idx
    return 1


def _walk_json_obj(
    obj: Any,
    prefix: str,
    rel: str,
    file_lines: list[str],
    stage: str,
    sink: list[tuple[str, str, str, str]],
) -> None:
    """Traverse nested JSON dictionaries and collect scalar leaf parameter records."""
    if isinstance(obj, dict):
        for item_key, item_val in obj.items():
            dotted_key = f"{prefix}.{item_key}" if prefix else str(item_key)
            if isinstance(item_val, (str, int, float, bool)) and item_val is not None:
                line_no = _find_json_key_line(lines=file_lines, key_leaf=str(item_key))
                sink.append((norm_param_name(k=dotted_key), str(item_val), stage, f"{rel}:{line_no}"))
            elif isinstance(item_val, dict):
                _walk_json_obj(
                    obj=item_val,
                    prefix=dotted_key,
                    rel=rel,
                    file_lines=file_lines,
                    stage=stage,
                    sink=sink,
                )


def extract_facts(input_dir: Path) -> dict[str, Any]:
    """Multi-format artifact extractor with planned/observed separation & exact Fraction SI equivalence."""
    raw_records: dict[str, list[dict[str, Any]]] = {}
    artifact_numbers_raw: set[str] = set()
    artifact_canonical_sigs: set[tuple[str, str]] = set()  # (dimension, canonical_fraction)
    scanned_files: list[dict[str, str]] = []

    def add_record(param_key: str, raw_val: str, stage: str, source: str) -> None:
        """Normalize and index a single extracted parameter occurrence."""
        if not param_key or param_key in STOP_KEYS or len(raw_val) > 64:
            return
        clean_val = raw_val.strip().strip("\"',;")
        if not clean_val:
            return
        parsed_qty = parse_quantity(raw_str=clean_val)
        fact_record: dict[str, Any] = {
            "raw_value": clean_val,
            "origin_stage": stage,
            "source": source,
            "is_numeric": parsed_qty is not None,
        }
        if parsed_qty is not None:
            fact_record.update({
                "numeric_str": parsed_qty["numeric_str"],
                "unit": parsed_qty["unit"],
                "canonical_dimension": parsed_qty["dimension"],
                "canonical_value_exact": parsed_qty["canonical_fraction"],
                "canonical_unit": parsed_qty["canonical_unit"],
            })
            artifact_canonical_sigs.add((parsed_qty["dimension"], parsed_qty["canonical_fraction"]))
            artifact_canonical_sigs.add(("dimensionless", parsed_qty["raw_fraction"]))
            artifact_numbers_raw.add(parsed_qty["numeric_str"].lower())
        raw_records.setdefault(param_key, []).append(fact_record)

    for file_path in sorted(input_dir.rglob("*")):
        if not file_path.is_file():
            continue
        if any(path_part in SKIP_DIRS for path_part in file_path.parts):
            continue
        suffix = file_path.suffix.lower()
        if suffix not in SCAN_EXTS or file_path.name == "case.json":
            continue

        rel_path = file_path.relative_to(input_dir).as_posix()
        file_stage = classify_origin_stage(rel_path=rel_path, ext=suffix)
        scanned_files.append({"file": rel_path, "default_stage": file_stage})
        raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        file_lines = raw_text.splitlines()

        # Harvest all standalone quantities & units from raw text for prose grounding.
        for qty_match in QTY_INLINE_RE.finditer(raw_text):
            num_text = qty_match.group(1)
            unit_text = qty_match.group(2) or ""
            artifact_numbers_raw.add(num_text.lower())
            parsed_inline = parse_quantity(raw_str=f"{num_text} {unit_text}".strip())
            if parsed_inline is not None:
                artifact_canonical_sigs.add((parsed_inline["dimension"], parsed_inline["canonical_fraction"]))
                artifact_canonical_sigs.add(("dimensionless", parsed_inline["raw_fraction"]))

        # 1. Structured JSON
        if suffix == ".json":
            try:
                parsed_json = json.loads(raw_text)
                json_entries: list[tuple[str, str, str, str]] = []
                _walk_json_obj(
                    obj=parsed_json,
                    prefix="",
                    rel=rel_path,
                    file_lines=file_lines,
                    stage=file_stage,
                    sink=json_entries,
                )
                for json_key, json_val, json_stage, json_src in json_entries:
                    add_record(param_key=json_key, raw_val=json_val, stage=json_stage, source=json_src)
            except Exception:
                pass

        # 2. CSV tables
        if suffix == ".csv":
            try:
                table_rows = list(csv.reader(io.StringIO(raw_text)))
                if len(table_rows) >= 2:
                    headers = [header_cell.strip() for header_cell in table_rows[0]]
                    for row_idx, csv_row in enumerate(table_rows[1:], start=2):
                        for col_idx, cell_val in enumerate(csv_row):
                            if col_idx < len(headers) and headers[col_idx]:
                                cell_text = cell_val.strip()
                                if parse_quantity(raw_str=cell_text) is not None:
                                    add_record(
                                        param_key=norm_param_name(k=headers[col_idx]),
                                        raw_val=cell_text,
                                        stage=file_stage,
                                        source=f"{rel_path}:{row_idx}",
                                    )
            except Exception:
                pass

        # 3. Line-by-line extraction (YAML/INI/TOML/PY/SH/LOG/TXT/MD)
        for line_num, line_text in enumerate(file_lines, start=1):
            stripped_line = line_text.strip()
            if not stripped_line or stripped_line.startswith(("#", "//", "/*", "*")):
                continue
            line_stage = classify_origin_stage(rel_path=rel_path, ext=suffix, line_text=line_text)

            # Python argparse defaults
            if suffix == ".py":
                for argparse_match in ARGPARSE_RE.finditer(line_text):
                    default_val = argparse_match.group(2).strip().strip("\"'")
                    if default_val and default_val not in ("None", "True", "False"):
                        add_record(
                            param_key=norm_param_name(k=argparse_match.group(1)),
                            raw_val=default_val,
                            stage="planned",
                            source=f"{rel_path}:{line_num}",
                        )

            # Leading key: value or key = value (skip JSON handled above to avoid duplicate noise).
            if suffix != ".json":
                kv_match = KV_LINE_RE.match(line_text)
                if kv_match and not stripped_line.startswith(("import ", "from ", "def ", "class ", "if ", "for ", "while ", "return ")):
                    norm_key = norm_param_name(k=kv_match.group(1))
                    add_record(
                        param_key=norm_key,
                        raw_val=kv_match.group(2),
                        stage=line_stage,
                        source=f"{rel_path}:{line_num}",
                    )

            # Inline k=v pairs (critical for .log lines like "epoch=50 lr=3e-4 timeout=6000 ms").
            if suffix in {".log", ".txt", ".sh", ".bash", ".md", ".out"}:
                for inline_match in INLINE_KV_RE.finditer(line_text):
                    norm_key = norm_param_name(k=inline_match.group(1))
                    add_record(
                        param_key=norm_key,
                        raw_val=inline_match.group(2),
                        stage=line_stage,
                        source=f"{rel_path}:{line_num}",
                    )

            # CLI flags (--lr 3e-4, --timeout=6000ms)
            for flag_match in CLI_FLAG_RE.finditer(line_text):
                norm_key = norm_param_name(k=flag_match.group(1))
                add_record(
                    param_key=norm_key,
                    raw_val=flag_match.group(2),
                    stage=line_stage,
                    source=f"{rel_path}:{line_num}",
                )

    # Deduplicate and compare using exact canonical Fraction signatures.
    deduplicated_params: dict[str, list[dict[str, Any]]] = {}
    conflicts: list[dict[str, Any]] = []
    equivalent_units: list[dict[str, Any]] = []

    def _canonical_sig(occurrence: dict[str, Any]) -> tuple[str, str]:
        if occurrence["is_numeric"]:
            return (occurrence["canonical_dimension"], occurrence["canonical_value_exact"])
        return ("string", occurrence["raw_value"].lower())

    for param_key, occurrences in sorted(raw_records.items()):
        unique_occs: list[dict[str, Any]] = []
        seen_signatures: set[tuple[str, str, str]] = set()
        for occurrence in occurrences:
            dedup_key = (occurrence["raw_value"], occurrence["source"], occurrence["origin_stage"])
            if dedup_key not in seen_signatures:
                seen_signatures.add(dedup_key)
                unique_occs.append(occurrence)
        deduplicated_params[param_key] = unique_occs

        distinct_sigs = {_canonical_sig(occurrence) for occurrence in unique_occs}
        distinct_raw_vals = sorted({occurrence["raw_value"] for occurrence in unique_occs})
        distinct_stages = sorted({occurrence["origin_stage"] for occurrence in unique_occs})

        if len(distinct_sigs) == 1:
            if len(distinct_raw_vals) > 1:
                canonical_sig = next(iter(distinct_sigs))
                first_occ = unique_occs[0]
                equivalent_units.append({
                    "parameter": param_key,
                    "status": "equivalent_units_no_conflict",
                    "raw_values": distinct_raw_vals,
                    "canonical_dimension": canonical_sig[0],
                    "canonical_value_exact": canonical_sig[1],
                    "canonical_unit": first_occ.get("canonical_unit", ""),
                    "origin_stages": distinct_stages,
                    "occurrences": unique_occs,
                })
        else:
            planned_sigs = {_canonical_sig(occurrence) for occurrence in unique_occs if occurrence["origin_stage"] == "planned"}
            observed_sigs = {_canonical_sig(occurrence) for occurrence in unique_occs if occurrence["origin_stage"] == "observed"}
            numeric_dims = {sig[0] for sig in distinct_sigs if sig[0] != "string"}

            if planned_sigs and observed_sigs and planned_sigs != observed_sigs:
                conflict_kind = "planned_vs_observed_drift"
                severity_level = "high"
            elif len(numeric_dims) > 1:
                conflict_kind = "unit_dimension_mismatch"
                severity_level = "high"
            elif distinct_stages == ["planned"]:
                conflict_kind = "cross_config_conflict"
                severity_level = "high"
            else:
                conflict_kind = "cross_run_variance"
                severity_level = "medium"

            conflicts.append({
                "parameter": param_key,
                "conflict_type": conflict_kind,
                "severity": severity_level,
                "raw_values": distinct_raw_vals,
                "origin_stages": distinct_stages,
                "planned_values": sorted({occurrence["raw_value"] for occurrence in unique_occs if occurrence["origin_stage"] == "planned"}),
                "observed_values": sorted({occurrence["raw_value"] for occurrence in unique_occs if occurrence["origin_stage"] == "observed"}),
                "occurrences": unique_occs,
            })

    return {
        "scanned_files": scanned_files,
        "parameter_count": len(deduplicated_params),
        "parameters": deduplicated_params,
        "conflicts": conflicts,
        "equivalent_units_no_conflict": equivalent_units,
        "artifact_numbers": sorted(artifact_numbers_raw),
        "artifact_canonical_quantities": sorted([list(sig_pair) for sig_pair in artifact_canonical_sigs]),
    }


def render_param_table(facts: dict[str, Any]) -> str:
    """Format extracted parameters into a Markdown Planned-vs-Observed comparison table."""
    table_lines = [
        "| Parameter | Planned Value(s) | Observed Value(s) | Canonical (SI) | Source(s) | Status |",
        "|---|---|---|---|---|---|",
    ]
    conflict_map = {item["parameter"]: item["conflict_type"] for item in facts.get("conflicts", [])}
    equiv_set = {item["parameter"] for item in facts.get("equivalent_units_no_conflict", [])}

    for param_key, occurrences in (facts.get("parameters") or {}).items():
        planned_str = ", ".join(sorted({occurrence["raw_value"] for occurrence in occurrences if occurrence["origin_stage"] == "planned"})) or "-"
        observed_str = ", ".join(sorted({occurrence["raw_value"] for occurrence in occurrences if occurrence["origin_stage"] == "observed"})) or "-"
        canonical_str = "-"
        for occurrence in occurrences:
            if occurrence.get("is_numeric"):
                canon_unit = occurrence.get("canonical_unit", "")
                canonical_str = f"{occurrence['canonical_value_exact']} {canon_unit}".strip()
                break
        sources_str = ", ".join(occurrence["source"] for occurrence in occurrences[:4])
        if param_key in conflict_map:
            status_label = f"CONFLICT ({conflict_map[param_key]})"
        elif param_key in equiv_set:
            status_label = "EQUIVALENT_UNITS"
        else:
            status_label = "OK"
        table_lines.append(
            f"| `{param_key}` | `{planned_str}` | `{observed_str}` | `{canonical_str}` | `{sources_str}` | {status_label} |"
        )
    return "\n".join(table_lines) + "\n"


def _infer_missing_field(line: str, explicit_tag: str | None) -> str:
    """Infer the field name associated with a `[MISSING: author_confirm]` placeholder."""
    if explicit_tag and explicit_tag.strip():
        return explicit_tag.strip()
    # Look for "field_name: [MISSING..." or "| `field_name` | [MISSING..."
    table_match = re.search(r"\|\s*`?([A-Za-z0-9_\-\s\u4e00-\u9fff]{2,36})`?\s*\|[^|]*\[MISSING:", line)
    if table_match:
        return table_match.group(1).strip()
    kv_match = re.search(r"([A-Za-z0-9_\-\u4e00-\u9fff]{2,36})\s*[:=：]\s*\[MISSING:", line)
    if kv_match:
        return kv_match.group(1).strip()
    return "unspecified_field"


def audit_draft(
    facts: dict[str, Any],
    draft: str,
    case_doc: dict[str, Any] | None = None,
    result_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Audit drafted Methods & Experiments against 6 pillars, exact SI provenance, leakage red flags, and clarification queue."""
    errors: list[str] = []
    warnings: list[str] = []

    # 1. Six mandatory reproducibility pillars
    pillar_coverage: dict[str, bool] = {}
    for pillar_key, pillar_regex in MANDATORY_PILLARS:
        is_covered = bool(pillar_regex.search(draft))
        pillar_coverage[pillar_key] = is_covered
        if not is_covered:
            errors.append(f"Missing mandatory reproducibility pillar: {pillar_key}")

    # 2. Unaddressed cross-file & planned-vs-observed conflicts
    unaddressed_conflicts: list[dict[str, Any]] = []
    draft_lower = draft.lower()
    for conflict_item in facts.get("conflicts") or []:
        param_key = conflict_item["parameter"]
        if param_key not in draft_lower and param_key.replace("_", " ") not in draft_lower:
            unaddressed_conflicts.append(conflict_item)
            warnings.append(
                f"Unaddressed {conflict_item['conflict_type']} on '{param_key}' "
                f"(planned={conflict_item.get('planned_values')}, observed={conflict_item.get('observed_values')})."
            )

    # 3. Ungrounded prose-number detector (exact Fraction + SI equivalence aware)
    known_canon: set[tuple[str, str]] = {
        (str(sig_pair[0]), str(sig_pair[1]))
        for sig_pair in (facts.get("artifact_canonical_quantities") or [])
    }
    known_raw_fracs: set[str] = set()
    for raw_num_str in facts.get("artifact_numbers") or []:
        try:
            known_raw_fracs.add(frac_to_clean_str(f=Fraction(raw_num_str)))
        except Exception:
            pass

    ungrounded_prose_numbers: list[dict[str, Any]] = []
    seen_ungrounded: set[tuple[int, str]] = set()
    if known_canon or known_raw_fracs:
        for line_num, line_text in enumerate(draft.splitlines(), start=1):
            stripped_line = line_text.strip()
            if not stripped_line or stripped_line.startswith("#"):
                continue
            # Strip code-style provenance paths like config.yaml:12 or run_01.log:4 so line numbers aren't flagged.
            clean_line = re.sub(r"[A-Za-z0-9_./\-]+\.[a-zA-Z]{1,6}:\d+", " ", line_text)
            for qty_match in QTY_INLINE_RE.finditer(clean_line):
                num_text = qty_match.group(1)
                unit_text = qty_match.group(2) or ""
                if unit_text == "%":
                    raw_token = f"{num_text}%"
                elif unit_text:
                    raw_token = f"{num_text} {unit_text}".strip()
                else:
                    raw_token = num_text
                prefix = clean_line[: qty_match.start()]
                if IGNORE_PROSE_NUM_CTX_RE.search(prefix):
                    continue
                # Skip bare citation years like (2024) or [2024].
                if not unit_text and re.fullmatch(r"(?:19|20)\d{2}", num_text):
                    trailing_ctx = clean_line[qty_match.end() : qty_match.end() + 2]
                    if prefix.endswith(("(", "[", ", ")) or trailing_ctx.startswith((")", "]")):
                        continue
                # Skip trivial small bare integers 0..10 and 100 ONLY when dimensionless (no unit).
                if not unit_text and re.fullmatch(r"\d+", num_text) and (int(num_text) <= 10 or int(num_text) == 100):
                    continue

                parsed_qty = parse_quantity(raw_str=raw_token)
                if parsed_qty is None:
                    continue
                is_grounded = False
                if (parsed_qty["dimension"], parsed_qty["canonical_fraction"]) in known_canon:
                    is_grounded = True
                elif not unit_text and parsed_qty["raw_fraction"] in known_raw_fracs:
                    is_grounded = True
                elif unit_text == "%" and parsed_qty["raw_fraction"] in known_raw_fracs:
                    is_grounded = True
                elif unit_text == "%":
                    # Also match decimal fraction in artifacts (e.g. 91.2% matches 0.912).
                    try:
                        percent_as_decimal = frac_to_clean_str(f=Fraction(num_text) / Fraction(100))
                        if percent_as_decimal in known_raw_fracs or ("dimensionless", percent_as_decimal) in known_canon:
                            is_grounded = True
                    except Exception:
                        pass

                if not is_grounded and (line_num, raw_token) not in seen_ungrounded:
                    seen_ungrounded.add((line_num, raw_token))
                    ungrounded_prose_numbers.append({
                        "line": line_num,
                        "raw_text": raw_token,
                        "dimension": parsed_qty["dimension"],
                        "canonical_value_exact": parsed_qty["canonical_fraction"],
                        "canonical_unit": parsed_qty["canonical_unit"],
                        "context": stripped_line[:140],
                    })

    if ungrounded_prose_numbers:
        preview_tokens = [item["raw_text"] for item in ungrounded_prose_numbers[:10]]
        warnings.append(
            f"Found {len(ungrounded_prose_numbers)} ungrounded prose number(s) with no match in source/log facts: {preview_tokens}"
        )

    # 4. Train/val/test leakage & separation detector
    leakage_warnings: list[dict[str, Any]] = []
    for line_num, line_text in enumerate(draft.splitlines(), start=1):
        for leak_kind, leak_regex in LEAKAGE_PATTERNS:
            if leak_regex.search(line_text):
                leakage_warnings.append({"kind": leak_kind, "line": line_num, "context": line_text.strip()[:140]})
                warnings.append(f"Data leakage red flag ({leak_kind}) at line {line_num}: {line_text.strip()[:100]}")

    if ("train" in draft_lower or "训练" in draft) and not re.search(r"\b(test|eval|validation|val)\b|测试|验证|评估", draft, re.I):
        leakage_warnings.append({
            "kind": "missing_eval_separation",
            "line": 0,
            "context": "Training protocol described without explicit validation/test separation.",
        })
        warnings.append("Training is mentioned without explicit validation/test protocol separation.")

    # 5. Boilerplate limitations warning
    if BOILERPLATE_LIMITATION_RE.search(draft):
        warnings.append("Generic boilerplate limitation phrase detected; replace with concrete failure modes and operating bounds.")

    # 6. Structured author clarification queue from [MISSING: author_confirm] + unresolved conflicts
    clarification_questions: list[dict[str, Any]] = []
    question_num = 1
    seen_fields: set[str] = set()
    for line_num, line_text in enumerate(draft.splitlines(), start=1):
        for marker_match in MISSING_MARKER_RE.finditer(line_text):
            target_field = _infer_missing_field(line=line_text, explicit_tag=marker_match.group(1))
            if target_field in seen_fields:
                continue
            seen_fields.add(target_field)
            clarification_questions.append({
                "question_id": f"Q{question_num}",
                "severity": "blocking",
                "field": target_field,
                "line": line_num,
                "reason": "Marked [MISSING: author_confirm] in draft because value was absent from provided artifacts.",
                "source_context": line_text.strip()[:140],
                "question": f"Please confirm the exact value, unit, and source provenance for '{target_field}' (line {line_num}).",
            })
            question_num += 1

    for conflict_item in facts.get("conflicts") or []:
        if conflict_item["conflict_type"] in ("planned_vs_observed_drift", "cross_config_conflict", "unit_dimension_mismatch"):
            target_field = conflict_item["parameter"]
            if target_field in seen_fields:
                continue
            seen_fields.add(target_field)
            clarification_questions.append({
                "question_id": f"Q{question_num}",
                "severity": "blocking",
                "field": target_field,
                "line": None,
                "reason": (
                    f"Detected {conflict_item['conflict_type']} across input artifacts: "
                    f"planned={conflict_item.get('planned_values')}, observed={conflict_item.get('observed_values')}."
                ),
                "source_context": ", ".join(occ["source"] for occ in conflict_item["occurrences"][:4]),
                "question": (
                    f"Which value of '{target_field}' governed the final reported experiments "
                    f"(planned={conflict_item.get('planned_values')} vs observed={conflict_item.get('observed_values')})?"
                ),
            })
            question_num += 1

    # 7. Optional Harbor output_contract basic check (full recursive check via verify_contract.py)
    if case_doc and result_doc is not None:
        output_contract = case_doc.get("output_contract")
        required_fields = output_contract.get("required_fields", []) if isinstance(output_contract, dict) else []
        for req_field in required_fields:
            if req_field not in result_doc:
                errors.append(f"Missing output_contract field in result.json: {req_field}")

    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "pillar_coverage": pillar_coverage,
        "errors": errors,
        "warnings": warnings,
        "ungrounded_prose_numbers": ungrounded_prose_numbers,
        "unaddressed_conflicts": [item["parameter"] for item in unaddressed_conflicts],
        "leakage_warnings": leakage_warnings,
        "author_clarification_questions": clarification_questions,
    }


def run_self_test() -> int:
    """Adversarial self-test covering SI Fraction equivalence, genuine conflicts, planned vs observed separation, ungrounded prose numbers, leakage red flags, and clarification queue."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        work_root = Path(tmp_dir)
        (work_root / "logs").mkdir()
        (work_root / "config.yaml").write_text(
            "timeout: 6 s\n"
            "weight_decay: 0.001\n"
            "lr: 1e-4\n"
            "window: 6 s\n"
            "batch_size: 64\n"
            "epochs: 50\n",
            encoding="utf-8",
        )
        (work_root / "logs" / "run_01.log").write_text(
            "[INFO] timeout=6000 ms weight_decay=1e-3 lr=3e-4 window=12 s batch_size=64 val_acc=0.912\n",
            encoding="utf-8",
        )

        facts = extract_facts(input_dir=work_root)
        equiv_keys = {item["parameter"] for item in facts["equivalent_units_no_conflict"]}
        conflict_map = {item["parameter"]: item for item in facts["conflicts"]}

        # 1. Exact SI equivalence: 6 s == 6000 ms AND 0.001 == 1e-3 -> NO conflict!
        assert "timeout" in equiv_keys and "timeout" not in conflict_map, f"Expected timeout equivalence: {facts}"
        assert "weight_decay" in equiv_keys and "weight_decay" not in conflict_map, f"Expected weight_decay equivalence: {facts}"

        # 2. Real conflicts & planned vs observed separation: lr (1e-4 vs 3e-4) and window (6 s vs 12 s)
        assert "learning_rate" in conflict_map and conflict_map["learning_rate"]["conflict_type"] == "planned_vs_observed_drift", conflict_map
        assert "window" in conflict_map and conflict_map["window"]["conflict_type"] == "planned_vs_observed_drift", conflict_map
        lr_stages = {occ["origin_stage"] for occ in facts["parameters"]["learning_rate"]}
        assert lr_stages == {"planned", "observed"}, lr_stages

        # 3. Clean grounded draft covering all 6 pillars + [MISSING: author_confirm]
        good_draft = (
            "## Problem and Method\nStep 1: Preprocess input sequence -> encode -> stop at 50 epochs.\n"
            "## Dataset and Splits\nTrain/validation/test split; sample_count: [MISSING: author_confirm].\n"
            "## Baselines and Fair Budget\nCompare against matched-budget baseline with identical compute.\n"
            "## Hyperparameters and Seeds\n"
            "learning_rate=3e-4 observed in run_01.log (planned 1e-4 in config.yaml), batch_size=64, "
            "weight_decay=0.001, timeout=6 s (logged as 6000 ms), window=12 s vs planned 6 s. "
            "random_seed: [MISSING: author_confirm].\n"
            "## Metrics and Statistics\nValidation accuracy reached 91.2%; statistical significance test: [MISSING: author_confirm].\n"
            "## Compute and Environment\nHardware GPU model: [MISSING: author_confirm]; failure bound above 50 epochs.\n"
        )
        clean_report = audit_draft(facts=facts, draft=good_draft)
        assert clean_report["passed"], f"Expected pass, got {clean_report}"
        assert len(clean_report["ungrounded_prose_numbers"]) == 0, f"Unexpected ungrounded numbers: {clean_report['ungrounded_prose_numbers']}"
        assert len(clean_report["leakage_warnings"]) == 0, clean_report["leakage_warnings"]
        assert len(clean_report["author_clarification_questions"]) >= 4, clean_report["author_clarification_questions"]

        # 4. Adversarial draft with ungrounded numbers (60 s, 99.7%), data leakage, and missing pillars
        bad_draft = (
            "## Method\nWe trained with timeout 60 s and achieved 99.7% accuracy.\n"
            "Hyperparameters were tuned on the test set to maximize score.\n"
            "Future work will improve performance.\n"
        )
        bad_report = audit_draft(facts=facts, draft=bad_draft)
        assert not bad_report["passed"] and bad_report["error_count"] >= 3, bad_report
        ungrounded_tokens = {item["raw_text"] for item in bad_report["ungrounded_prose_numbers"]}
        assert "60 s" in ungrounded_tokens and "99.7%" in ungrounded_tokens, ungrounded_tokens
        assert any(leak_entry["kind"] == "test_set_tuning_leakage" for leak_entry in bad_report["leakage_warnings"]), bad_report["leakage_warnings"]

    print("methods_extractor_auditor.py V3 self-test PASSED")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for extract, audit, and self-test."""
    parser = argparse.ArgumentParser(
        description="Methods & Experiments fact extractor (planned vs observed + SI Fraction equivalence) & 6-pillar auditor (Writing-09 V3)."
    )
    subparsers = parser.add_subparsers(dest="cmd")

    extract_parser = subparsers.add_parser(
        "extract",
        help="Extract parameters (planned vs observed), SI equivalences, and conflicts with file:line provenance",
    )
    extract_parser.add_argument("--input-dir", required=True, help="Directory containing source configs, code, scripts, logs, and notes")
    extract_parser.add_argument("--out-json", required=True, help="Path to write extracted_facts.json")
    extract_parser.add_argument("--out-table", help="Optional path to write provenance Markdown parameter table")

    audit_parser = subparsers.add_parser("audit", help="Audit drafted Methods & Experiments section against extracted facts")
    audit_parser.add_argument("--facts", required=True, help="Path to extracted_facts.json")
    audit_parser.add_argument("--draft", required=True, help="Path to drafted Methods & Experiments file (.md or .tex)")
    audit_parser.add_argument("--case", help="Optional path to /input/case.json")
    audit_parser.add_argument("--result", help="Optional path to /app/output/result.json")
    audit_parser.add_argument("--report", help="Optional path to write audit_report.json")

    parser.add_argument("--self-test", action="store_true", help="Run built-in adversarial self-test")
    return parser


def main() -> int:
    """CLI entrypoint supporting `extract`, `audit`, and `--self-test` subcommands."""
    parser = build_arg_parser()
    parsed_args = parser.parse_args()

    if parsed_args.self_test:
        return run_self_test()

    if parsed_args.cmd == "extract":
        facts = extract_facts(input_dir=Path(parsed_args.input_dir))
        Path(parsed_args.out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(parsed_args.out_json).write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")
        if parsed_args.out_table:
            Path(parsed_args.out_table).parent.mkdir(parents=True, exist_ok=True)
            Path(parsed_args.out_table).write_text(render_param_table(facts=facts), encoding="utf-8")
        print(
            f"Scanned {len(facts['scanned_files'])} files, {facts['parameter_count']} params, "
            f"{len(facts['conflicts'])} conflicts, {len(facts['equivalent_units_no_conflict'])} SI equivalences."
        )
        return 0

    if parsed_args.cmd == "audit":
        facts = json.loads(Path(parsed_args.facts).read_text(encoding="utf-8"))
        draft = Path(parsed_args.draft).read_text(encoding="utf-8", errors="replace")
        case_obj = json.loads(Path(parsed_args.case).read_text(encoding="utf-8-sig")) if parsed_args.case and Path(parsed_args.case).is_file() else None
        result_obj = json.loads(Path(parsed_args.result).read_text(encoding="utf-8-sig")) if parsed_args.result and Path(parsed_args.result).is_file() else None
        audit_report = audit_draft(facts=facts, draft=draft, case_doc=case_obj, result_doc=result_obj)
        report_json = json.dumps(audit_report, ensure_ascii=False, indent=2)
        if parsed_args.report:
            Path(parsed_args.report).parent.mkdir(parents=True, exist_ok=True)
            Path(parsed_args.report).write_text(report_json, encoding="utf-8")
        print(report_json)
        return 0 if audit_report["passed"] else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
