# Writing-09: `writing-methods-experiments` (V3)

面向科研论文“方法与实验（Methods & Experiments）”章节的确定性要素抽取、计划与实测分离、精确 SI 单位对齐及反编造审计 Skill。

## 核心能力与开源方法综合

参考借鉴 `SakanaAI/AI-Scientist`（基于真实脚本与日志的反幻觉写作及评审清单）与 `going-doer/Paper2Code`（单源配置锚定、显式 `Anything UNCLEAR` 缺口追踪与可复现偏差分级）的设计思路，在 V3 中构建零第三方依赖的确定性工程闭环：

1. **多格式抽取与 `planned` / `observed` 严格分离 (`extract`)**：扫描 `.py` / `.yaml` / `.yml` / `.json` / `.toml` / `.ini` / `.cfg` / `.sh` / `.log` / `.txt` / `.csv` / `.md`，为每条参数建立精确到 `file:line` 的溯源记录，并依据来源文件区分 `planned`（配置、代码默认值与启动脚本）和 `observed`（运行日志、评估指标与实测结果）。
2. **精确有理数 `Fraction` SI 单位等价与冲突检测**：支持时间（`s/ms/us/min/h`）、质量（`g/mg/ug/kg`）、体积（`L/mL/uL`）、长度（`m/cm/mm/um/nm`）、电压（`V/mV/kV`）、功率（`W/mW`）、压强（`Pa/kPa/MPa/GPa`）、频率（`Hz/kHz/MHz/GHz`）、内存（`MB/GB/MiB/GiB`）及浓度单位换算；将 `6 s == 6000 ms`、`0.001 == 1e-3` 准确归为 `equivalent_units_no_conflict`（避免误报），并及时捕获 `planned_vs_observed_drift` 与真实数值冲突（如 `1e-4` vs `3e-4`、`6 s` vs `12 s`）。
3. **六支柱可复现审计 + 无出处数值检测 + 数据泄漏红旗 + 作者追问队列 (`audit`)**：
   - 逐项核验全部 6 大支柱：`problem_and_method`、`dataset_and_splits`、`baselines_and_fair_budget`、`hyperparameters_and_seeds`、`metrics_and_statistics`、`compute_and_environment`。
   - 扫描草稿正文中的所有数值，并在 SI 等价空间内与源码及日志对照，定位 `ungrounded_prose_numbers[]`。
   - 自动识别测试集调参、划分前归一化等数据泄漏红旗（`leakage_warnings[]`），并为每处 `[MISSING: author_confirm]` 占位与未解决冲突生成结构化的 `author_clarification_questions[]`。
4. **Harbor 契约递归校验 (`verify_contract.py`)**：校验 `/app/output/result.json` 与 `/input/case.json` 之间 `case_id` 及 `output_contract` 的结构与字段一致性。

## 环境与依赖

- **Python 3.9+ 标准库**（纯 stdlib，零外部 `pip` 依赖）。

## 目录结构

- `SKILL.md`：Agent 执行入口规范与端到端 SOP。
- `scripts/methods_extractor_auditor.py`：核心 CLI（`extract` / `audit` / `--self-test`）。
- `scripts/verify_contract.py`：Harbor `output_contract` 递归校验器。
- `references/field_checklist.md`：边界现场核对卡。
- `references/methods_checklist_and_templates.md`：六支柱核查表、参数表模板与追问清单 Schema。
- `examples/minimal_example.md`：合成最小调用示例（示例 — 非正式评测答案）。

## 快速自检

```bash
python3 -B scripts/methods_extractor_auditor.py --self-test
python3 -B scripts/verify_contract.py --self-test
```
