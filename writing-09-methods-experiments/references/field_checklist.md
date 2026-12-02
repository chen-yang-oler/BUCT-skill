# 边界现场核对卡 — Writing-09（计划/实测分离、精确 SI 等价与防泄漏审计）

- **典型陷阱（虚构示意）**：
  1. 配置文件写 `timeout: 6 s`（`planned`），运行日志记录 `timeout=6000 ms`（`observed`）—— 朴素字符串比对容易误判为冲突；而正文中混入毫无源码或日志出处的 `60 s`、`99.7%` 等数字却往往被遗漏。
  2. `config.yaml` 记载 `lr: 1e-4` 而实际运行日志 `run_01.log` 记录 `lr=3e-4` —— 若将计划参数与实测结果混为一谈，会导致读者依据错误超参复现失败。
  3. 稿件中出现“在测试集上选择超参”或“划分前对全量数据归一化”等数据泄漏表述，或用“未来工作将进一步改进”等套话替代具体局限性分析。
- **脚本自动处理（`scripts/methods_extractor_auditor.py`）**：
  1. `extract` 扫描 `.py/.yaml/.yml/.json/.toml/.ini/.cfg/.sh/.log/.txt/.csv/.md`，构建带 `file:line` 溯源与 `origin_stage`（`planned` vs `observed`）的事实账本，并用 `fractions.Fraction` 执行精确 SI 换算（将 `6 s == 6000 ms`、`0.001 == 1e-3` 归入 `equivalent_units_no_conflict[]` 避免误报；真实偏差如 `1e-4` vs `3e-4`、`6 s` vs `12 s` 立即标为 `planned_vs_observed_drift`）。
  2. `audit` 自动核查 6 大可复现支柱、检索 `ungrounded_prose_numbers[]`（支持 SI 换算与百分比/小数等价匹配）、拦截 `leakage_warnings[]` 与空泛局限套话，并为每处 `[MISSING: author_confirm]` 及未决冲突生成 `author_clarification_questions[]`。
- **Agent 必须处理的语义与契约裁定**：
  1. 缺失的随机种子、硬件型号、数据集版本、重复次数等信息切勿凭经验臆补，一律标注 `[MISSING: author_confirm]` 并写入追问清单。
  2. 最终交付前务必运行 `scripts/verify_contract.py /input/case.json /app/output/result.json` 完成契约核验。
