---
name: writing-methods-experiments
description: "Draft, align, and reproducibly audit academic Methods and Experiments chapters (写作09｜方法与实验章节写作) using scattered code, YAML/JSON/TOML/INI/Shell configurations, run logs, CSV tables, and author notes. Deterministically extracts file:line-anchored parameters while separating origin_stage (planned configs vs observed run logs), applies exact fractions.Fraction SI unit normalization so dimensional equivalents (6 s == 6000 ms, 0.001 == 1e-3) map to equivalent_units_no_conflict while catching genuine numeric conflicts and planned-vs-observed drift, checks all 6 reproducibility pillars (problem_and_method, dataset_and_splits, baselines_and_fair_budget, hyperparameters_and_seeds, metrics_and_statistics, compute_and_environment), detects ungrounded prose numbers and train/val/test leakage red flags, produces a structured [MISSING: author_confirm] clarification queue, and validates /app/output/result.json with verify_contract.py. Activate for Methods/Experiments authoring or Harbor Writing-09 tasks."
---

# Writing-09: 方法与实验章节写作与溯源审计 (`writing-methods-experiments` V3)

## 1. 适用范围与核心目标 / Purpose & Trigger Scope

- **何时触发 (Activate when)**：用户或 Harbor 评测要求基于代码、配置文件、实验日志、数据说明或原始笔记，撰写、补全、对齐或核查学术论文的“方法与实验（Methods & Experiments）”章节、参数溯源表、复现清单与局限性讨论。
- **何时不触发 (Do NOT activate when)**：仅涉及引言/相关工作综述或纯语言润色，且无需从实验材料中抽取要素与对齐参数的任务。

### 四大核心工程支柱 / Four Evaluation Pillars
结合 `SakanaAI/AI-Scientist`（基于真实日志/脚本的反幻觉写作与双阶段精修）与 `going-doer/Paper2Code`（单源配置锚定、显式 `Anything UNCLEAR` 缺口追踪与可复现性偏差分级）的设计准则：

1. **写得全（Six Mandatory Reproducibility Pillars）**：全面覆盖并逐项校验以下六大支柱：
   - `problem_and_method`（问题定义与有序可执行步骤：Input -> Operation -> Output -> Stop Condition）
   - `dataset_and_splits`（数据集名称/版本/规模、预处理流程、训练/验证/测试划分比例及随机机制）
   - `baselines_and_fair_budget`（基线名称、版本及同算力/同预算公平对照说明）
   - `hyperparameters_and_seeds`（计划与实测对照的溯源参数表、随机种子与重复次数）
   - `metrics_and_statistics`（评价指标、均值/标准差、置信区间或统计显著性检验）
   - `compute_and_environment`（硬件/软件环境版本、复现命令以及指向具体失效边界的局限性，杜绝空泛套话）
2. **写得准（Planned vs Observed Separation & Exact SI Fraction Equivalence）**：
   - 抽取阶段严格隔离 `origin_stage: "planned"`（YAML/JSON/TOML/INI/CFG/Python 默认值/Shell 脚本）与 `origin_stage: "observed"`（`.log`/运行输出/指标 JSON/结果 CSV），严禁将计划超参混同为实际运行观测值。
   - 借助精确有理数 `fractions.Fraction` 执行 SI 单位换算（覆盖时间/质量/体积/长度/电压/功率/压强/频率/内存/浓度）：将 `6 s == 6000 ms`、`0.001 == 1e-3` 归类为 `equivalent_units_no_conflict`（避免误报），同时及时标红实质数值冲突（如 `1e-4` vs `3e-4`、`6 s` vs `12 s` 或 `planned_vs_observed_drift`）。
3. **做得着（Executable Reproducibility & Leakage Guard）**：
   - 自动扫描草稿正文里的**无出处数值**（`ungrounded_prose_numbers[]`）与**数据泄漏红旗**（`leakage_warnings[]`，如在测试集上调参/早停、划分前全量归一化或训练/评测未隔离）。
4. **说得住（Anti-Fabrication Gap-Query Protocol）**：
   - 严禁为追求行文流畅而臆造缺失的随机种子、GPU 型号、数据集版本或实验指标。所有缺失必填项均须在正文与表格中标注 `[MISSING: author_confirm]`，并自动归集为结构化 `author_clarification_questions[]` 交由作者核实。

---

## 2. Harbor 契约优先工作流 / Contract-First Runtime Rules

1. **优先读取真实契约与材料**：先核对 `/input/case.json`、`task.md`（或 `/input/task.md`）以及 `/input/` 目录下的全部 `.py`/`.yaml`/`.yml`/`.json`/`.toml`/`.ini`/`.cfg`/`.sh`/`.log`/`.txt`/`.csv`/`.md` 文件，绝不依据猜测标签补造信息。
2. **研读边界核对卡与模板**：起草前阅读 `references/field_checklist.md`（计划/实测分离与 SI 等价陷阱）及 `references/methods_checklist_and_templates.md`（六支柱与追问清单模板）。
3. **工作区与交付路径**：
   - 中间产物（`extracted_facts.json`、`param_table.md`、`audit_report.json`）存放于 `/app/work/`。
   - 最终交付物存放于 `/app/output/`：
     - `/app/output/methods_and_experiments.md`（或题目指定的 `.tex`）— 可编辑的完整方法与实验章节，嵌入计划/实测参数溯源表、复现清单与作者确认清单。
     - `/app/output/result.json` — 写入精确的 `case_id`、全部原始 `output_contract` 字段、诚实 `status`（`completed` | `partial` | `unverifiable` | `refused`）、`sources`、`uncertainty`、`change_records` 与 `author_clarification_questions`。
4. **预算纪律（64 次模型请求 / 900 秒 / 16,384 tokens）**：
   - 第 1 步即运行 `extract` 生成完整的 `file:line` 事实账本。
   - 形成首版草稿后立即保存诚实的 `/app/output/result.json` 检查点，随后执行 `audit` 与 `verify_contract.py` 完成精准修订。

---

## 3. 端到端执行 SOP / End-to-End Execution Pipeline

> 下述全部命令均与 `scripts/methods_extractor_auditor.py` 及 `scripts/verify_contract.py` 的真实 CLI 参数严格一致。

### Step 1: 多格式事实抽取、计划/实测分离与 SI 冲突检测 (`extract`)
```bash
python3 /skills/weekly-skill/scripts/methods_extractor_auditor.py extract \
  --input-dir /input \
  --out-json /app/work/extracted_facts.json \
  --out-table /app/work/param_table.md
```
重点查看输出中的三张核心清单：
- `parameters`：各参数条目附带 `origin_stage`（`planned` | `observed`）、`source`（`file:line`）及精确 SI 规范值。
- `equivalent_units_no_conflict`：同量纲等价单位（如 `6 s` 与 `6000 ms`），行文时可统一单位并注明原始写法，勿误判为冲突。
- `conflicts`：实质性冲突（尤其是 `planned_vs_observed_drift` 与 `cross_config_conflict`），应在正文中如实说明并以实测日志或作者确认为准，切勿静默择一覆盖。

### Step 2: 基于事实账本起草方法与实验章节
参照 `references/methods_checklist_and_templates.md` 撰写 `/app/output/methods_and_experiments.md`：
1. 完整覆盖全部 6 大支柱（`problem_and_method`、`dataset_and_splits`、`baselines_and_fair_budget`、`hyperparameters_and_seeds`、`metrics_and_statistics`、`compute_and_environment`）。
2. 将多步算法拆解为有序的 `输入 -> 操作 -> 输出 -> 终止条件`，避免把核心流程压缩成泛泛一句。
3. 清晰区分训练（Training）、验证（Validation）与测试（Test）环节，严防测试集调参或划分前全量归一化等泄漏行为。
4. 嵌入 `Planned vs Observed` 溯源参数表（`Parameter | Planned | Observed | Unit | Scope | Source (file:line)`），确保正文全部数值与表格、日志一致。
5. 对材料缺失的必填项写入 `[MISSING: author_confirm]`（建议注明字段名，例如 `random_seed: [MISSING: author_confirm]`）；局限性须具体到真实失效条件与适用边界，禁用“未来工作将进一步改进”等空泛表达。

### Step 3: 确定性六支柱、无出处数值与泄漏审计 (`audit`)
```bash
python3 /skills/weekly-skill/scripts/methods_extractor_auditor.py audit \
  --facts /app/work/extracted_facts.json \
  --draft /app/output/methods_and_experiments.md \
  --case /input/case.json \
  --result /app/output/result.json \
  --report /app/work/audit_report.json
```
核查 `audit_report.json`：
- 若 `pillar_coverage` 出现 `false`，补全对应缺失支柱（材料不足处以 `[MISSING: author_confirm]` 占位，切勿臆造）。
- 逐条核对 `ungrounded_prose_numbers[]`：对未在源码或日志中出现的虚构数字，立即删去或回溯至真实出处。
- 逐条排查 `leakage_warnings[]` 与 `unaddressed_conflicts[]`。
- 将自动汇总的 `author_clarification_questions[]` 同步整理进稿件附录与 `/app/output/result.json`。

### Step 4: Harbor 输出契约递归验收 (`verify_contract.py`)
正式提交交付前务必运行并确认通过：
```bash
python3 /skills/weekly-skill/scripts/verify_contract.py \
  /input/case.json \
  /app/output/result.json
```

---

## 4. 异常与边界处理 / Edge-Case Handling

- **配置与日志冲突（`planned_vs_observed_drift`）**：例如 `config.yaml` 记载 `lr: 1e-4` 而 `run_01.log` 记录 `lr=3e-4` —— 正文应以实际运行的 `observed` 值（`3e-4`）为准，显式说明其与配置文件的偏差，并同步记入 `author_clarification_questions[]`。
- **材料严重缺失或仅含片段**：如实标定 `status: "partial"`（若材料完全不足以支撑则标为 `"unverifiable"`），完整列出全部 `[MISSING: author_confirm]` 项与阻塞性追问，切勿主观补全硬件、种子或划分比例。

---

## 5. 随附资源 / Bundled Resources

- `scripts/methods_extractor_auditor.py`：零依赖 Python 3 多格式抽取器（`planned`/`observed` 分离 + 精确 `Fraction` SI 换算）与六支柱/无出处数值/泄漏审计器（`extract` / `audit` / `--self-test`）。
- `scripts/verify_contract.py`：零依赖递归式 Harbor `output_contract` 与 `case_id` 校验器（`--self-test`）。
- `references/field_checklist.md`：边界现场核对卡（计划/实测分离、精确 SI 等价及反编造规范）。
- `references/methods_checklist_and_templates.md`：六支柱核查表、`Planned vs Observed` 参数表模板及作者追问 Schema。
- `examples/minimal_example.md`：合成最小调用示例（**示例 — 非正式评测答案**）。
- `README.md`：架构说明、依赖条件与快速自检指引。
