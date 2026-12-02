# 使用说明：paper-knowledge-graph-builder

## 核心定位与功能

本 Skill 用于将一组科研论文整理为附带可核验依据的知识图谱：涵盖 10 类受控实体类型与 33 项受控关系词表（词表详见 `references/relations.csv`）。每个节点名称或别名须在其来源文档中真实出现，每条边的证据均须逐字回查；别名合并须保留对齐依据；跨文献冲突保持双边留存；支持 CSV、GraphML、JSON-LD 与 JSON 四种格式导出；支持实体、关系、文档与两跳路径四类带证据查询；新增论文时可在保留既有编号的基础上完成增量合并。

## 与基础 Agent 的能力对比

| 维度 | 基础 Agent | 本 Skill |
|---|---|---|
| 实体 | 容易凭常识自行补全（如“Adam 优化器”） | 名称或别名必须命中原文，否则触发 `entity_real` 违例 |
| 关系 | 使用自由文本且易出现方向错位 | 采用受控关系词表与端点存在性双重校验 |
| 证据 | 仅模糊标注“见论文” | 依据逐字片段回查对应文档，不匹配即报 `verbatim` 违例 |
| 别名 | 易产生重复节点 | 规范化名称归一并留存合并依据 |
| 冲突 | 往往静默二选一裁决 | 保持双边留存并生成冲突清单，不做擅自裁决 |
| 查询 | 仅提供口头文字描述 | 通过四模板脚本检索，命中附带证据，未命中说明原因 |

## 标准调用步骤

```bash
# 0. 准备语料：每篇论文导出至 corpus/<dockey>.txt
# 1. 模型抽取（依据 schema.md）→ 生成 work/graph.json
# 2. 确定性校验（零模型请求）
python3 scripts/graph_validate.py work/graph.json corpus/ --vocab references/relations.csv --out work/validate.json
# 3. 图谱查询与多格式导出（零模型请求）
python3 scripts/query_graph.py work/graph.json queries.json --out work/answers.json
python3 scripts/graph_export.py work/graph.json --outdir output/
# 4. 增量合并（存在新论文时）
python3 scripts/incremental.py work/graph.json work/new_paper.json --out work/graph_merged.json --report work/merge_report.json
```

## 运行依赖

- Python 3.9+ 标准库环境，不依赖第三方库；
- 仅阶段 0 需要调用模型请求。

## 输入要求

- 每篇论文需对应一份独立全文文本（PDF 请先提取全文），并保持 `dockey` 命名稳定；
- 图谱 JSON 字段契约以 `references/schema.md` 为准。

## 输出契约

- `graph.json` 与四类衍生导出：`nodes.csv`、`edges.csv`、`graph.graphml`、`graph.jsonld`；
- `queries.json`/`answers.json`、`validate.json`、`merge_report.json` 及汇总结果 `result.json`。

## 异常处理策略

- 某篇文档全文缺失时，该文档名下的边均会在 `verbatim` 检查中标注为“无法回查”；
- 同名实指不同对象时，拆分为双节点并补充 `disambiguation_note`；
- 出现受控词表之外的关系词时，触发 `relation` 违例，须经人工复核后再决定是否新增词条。

## 维护信息

版本 1.0。受控关系词表与 Nanopublication 任务保持共用。
