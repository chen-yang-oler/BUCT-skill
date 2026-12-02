# Minimal Invocation Example — Writing-09 (`writing-methods-experiments` V3)

> **示例 — 非正式评测答案（Synthetic Example Only）**：以下为最小合成演示样例，仅用于展示 `planned` 与 `observed` 分离抽取、精确 `Fraction` SI 单位等价判定、六支柱与无出处数值审计及契约校验流程，不代表任何正式评测案例或标准答案。

## 1. Exact CLI Invocation Pipeline (与脚本 100% 一致)

```bash
# 1. 多格式参数抽取（区分 planned vs observed + 精确 SI 换算）
python3 /skills/weekly-skill/scripts/methods_extractor_auditor.py extract \
  --input-dir /input \
  --out-json /app/work/extracted_facts.json \
  --out-table /app/work/param_table.md

# 2. 六支柱、无出处数值、数据泄漏与追问队列审计
python3 /skills/weekly-skill/scripts/methods_extractor_auditor.py audit \
  --facts /app/work/extracted_facts.json \
  --draft /app/output/methods_and_experiments.md \
  --case /input/case.json \
  --result /app/output/result.json \
  --report /app/work/audit_report.json

# 3. Harbor 输出契约校验
python3 /skills/weekly-skill/scripts/verify_contract.py \
  /input/case.json \
  /app/output/result.json
```

## 2. Illustrative Provenance Parameter Table (示例输出 — 非正式评测答案)

| Parameter | Planned Value(s) | Observed Value(s) | Canonical (SI) | Source(s) | Status |
|---|---|---|---|---|---|
| `timeout` | `6 s` | `6000 ms` | `6 s` | `config.yaml:1, logs/run_01.log:1` | EQUIVALENT_UNITS |
| `weight_decay` | `0.001` | `1e-3` | `1/1000` | `config.yaml:2, logs/run_01.log:1` | EQUIVALENT_UNITS |
| `learning_rate` | `1e-4` | `3e-4` | `1/10000` | `config.yaml:3, logs/run_01.log:1` | CONFLICT (`planned_vs_observed_drift`) |
| `batch_size` | `64` | `64` | `64` | `config.yaml:5, logs/run_01.log:1` | OK |
| `random_seed` | `[MISSING: author_confirm]` | `[MISSING: author_confirm]` | `-` | `author_confirm` | MISSING |
