---
name: paper-knowledge-graph-builder
description: 文献知识图谱构建：从一组科研论文中抽取受控实体（10 类受控类型）与语义关系（受控词表），完成逐字证据绑定与原文回查、别名对齐及合并记录、跨文献冲突清单整理、四格式图谱导出（CSV/GraphML/JSON-LD/JSON）、四模板查询（实体邻居/关系实例/文档贡献/两跳路径）与增量更新（保留既有编号）。当任务涉及基于论文构建图谱、抽取实体与关系、别名归一、来源绑定、图谱查询或增量合并时触发。严禁凭常识补全实体，不将共现直接当作关系，不擅自裁决文献冲突。
---

# 文献图谱构建台（paper KG builder）

将一组论文整理为**抽得准、连得对、对得齐、查得到回得去**的证据绑定知识图谱。核心机制为**受控 Schema + 逐字证据回查 + 别名对齐 + 冲突双边保留**：图谱应作为原文证据的精确索引，而非模型的自由联想。

## 适用边界

- 适用范围：单篇或多篇论文的实体/关系抽取、别名归一、来源绑定、图谱导出检索及新文献增量合并。
- 不适用范围：缺少原文材料的开放概念发散、单纯共现连边、依据模型记忆进行的“领域常识”补全。
- 输入定位：读取 `/input/case.json` 与 `/input/task.md` 并定位论文材料（PDF 须先提取全文文本，每篇以 `<dockey>.txt` 存入语料目录）。若缺乏有效输入材料，应标为 `blocked`。

## 阶段 0：语料准备与抽取（脚本 + 模型）

- 将每篇论文的全文文本导出并保存为 `<dockey>.txt`（`dockey` 取稳定引用键或文件名主干）；
- 由模型逐篇抽取 `graph.json` 片段（具体 Schema 见 `references/schema.md`）：包括节点字段（`name`/`type`/`aliases`/`source_doc`/`evidence_quote`/`loc`）与边字段（`subject`/`predicate`/`object`/`qualifier`/`source_doc`/`evidence_quote`/`evidence_type`/`confidence`）；
- **抽取纪律**：每个实体都必须真实出自对应的来源文档；每条边均须提供逐字证据片段；共现句不建边；无法充分确认的边标注 `confidence=low` 并写明 `confidence_basis`。

**预算规则**：每篇论文至多消耗 10 次模型请求（其中抽取占 6–8 次，校验修订占 2 次）；调用时附带 Schema 与既有实体表，避免重复新建节点。

## 阶段 1：机器校验与对齐检查（脚本执行，零模型请求）

```bash
python3 /skills/weekly-skill/scripts/graph_validate.py work/graph.json <语料目录> --vocab /skills/weekly-skill/references/relations.csv --out work/validate.json
```

覆盖八类规则核验：`schema`（类型枚举与必填字段）、`verbatim`（边证据须在对应文档中逐字命中）、`relation`（受控关系词表）、`entity_real`（节点名或别名必须在文档中出现）、`direction`（端点存在性校验）、`conflict`（同主谓跨文档指向不同宾语，双边保留）、`merge_candidate`（规范化名同形，输出合并候选）。其中 `needs_human` 汇总 `verbatim`/`relation`/`entity_real`/`conflict` 四类人工复核项。

## 阶段 2：图谱查询与多格式导出（脚本执行，零模型请求）

```bash
python3 /skills/weekly-skill/scripts/query_graph.py work/graph.json queries.json --out work/answers.json
python3 /skills/weekly-skill/scripts/graph_export.py work/graph.json --outdir /app/output
```

- 支持四类查询模板（`entity`/`relation`/`document`/`path2`），每条命中结果均附证据片段；未命中查询须如实标记 `answerable=false` 并写明原因；
- 统一导出 `nodes.csv`、`edges.csv`、`graph.graphml` 与 `graph.jsonld`。

## 阶段 3：增量合并更新（存在新论文时）

```bash
python3 /skills/weekly-skill/scripts/incremental.py work/graph.json work/new_paper_graph.json --out work/graph_merged.json --report work/merge_report.json
```

保持既有节点编号不变，别名合并须记录对齐依据，跨文献冲突双边保留，并将 `merge_report` 的四类变动清单（`added`/`merged`/`conflicts`）写入 `change_records`。

## 阶段 4：成果交付（必须完成）

`/app/output/` 目录下应包含：`graph.json`、四格式导出文件、`queries.json`/`answers.json`、`validate.json`、`merge_report.json`（若有）及 `result.json`（含 `case_id`、`output_contract`、`status`、`uncertainty` 与 `change_records`）。

**预算兜底**：若请求额度耗尽，应交付已完成抽取和校验的部分图谱，设置 `status: "partial"`，并将未覆盖到的文献列入 `uncertainty`。

## 失败自查清单

- [ ] 每个节点名称或别名是否均在其 `source_doc` 中真实出现？每条边的证据是否逐字命中原文？
- [ ] 所有关系词是否均来自受控词表？是否杜绝了共现建边？
- [ ] 所有别名合并是否均有据可查？同名异物对象是否保持分离？
- [ ] 跨文献冲突是否做到双边保留并记入冲突清单？
- [ ] 四种查询模板是否均配有具体示例及证据？未命中的查询是否注明原因？
- [ ] 增量更新过程是否完整保留了既有编号？
