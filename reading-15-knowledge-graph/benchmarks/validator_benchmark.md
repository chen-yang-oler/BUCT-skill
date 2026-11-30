# 阅读 15｜本地校验器与真实论文自测验证记录

> **说明**：以下指标均来自本地合成测试集与本地公开论文实测验证，**并非**玻尔平台正式评测成绩。

## 1. 本地自测套件（`scripts/self_test.py`，8/8 通过）

| 测试套件 | 验证范围 | 实测结果 |
|---|---|---|
| `t1_revised_manifest` | Harbor 修订清单（`corpus-manifest.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml`）、同名缩写 `AP` 冲突隔离、通过 `instance_of` 拆分 `MaterialInstance`、`pdf_page=null`、GraphML XML 往返解析、PNG 预览、12 个可重放查询（`relation_evidence_probe` forward=1 / reverse=0、`cross_paper_comparison`、`path_search`） | **Pass** |
| `t2_order_invariance` | 反转清单顺序后生成完全一致的 `do_not_merge_records` 与缩写隔离结果 | **Pass** |
| `t3_multiformat_dedup` | 同篇论文 JSON 与 Markdown 自动去重（`paper_count=1`，`duplicate_formats_skipped=1`） | **Pass** |
| `t4_incremental_and_conflict` | `--base-kg` 增量更新 100% 保留原有 `node_id`，并检出跨篇谓词矛盾 | **Pass** |
| `t5_closed_contract` | 封闭式 `output_contract`（`additionalProperties: false`、`status.enum`、`answer.json` 覆盖）实现 0 契约错误 | **Pass** |
| `t6_fault_injection` | 编造引文（`unverified_quote` 阻断）、单位不匹配 `450 nm` 与 `450 um`（`unit_mismatch`）、遗漏推测限定（`hedge_dropped`）、加密 PDF（`status="unable"`） | **4/4 检出** |
| `t7_worked_example` | 端到端运行 `examples/example_case.json` 与 `examples/example_kg_draft.json` | **Pass** |
| `t8_flexible_schema_and_status` | 别名字段（`type` 与 `entity_type`、嵌套 `evidence[].anchor`）与非阻断性 `scope_note` 不确定项保持 `status="success"` | **Pass** |

## 2. 真实公开论文实测（`N19-1423.pdf` + `ba2016-layer-normalization.pdf`）

- **测试语料**：16 页双栏 BERT 论文（`N19-1423.pdf`，284 个文本块 + 8 张表格，`status="success"`）与 14 页 Layer Normalization 论文（`ba2016-layer-normalization.pdf`，397 个文本块 + 3 张表格，因第 5、13、14 图表页触发 `garbled_font_cid` 与 `ocr_unavailable` 而呈 `status="partial"`）。
- **执行结果**：`finalize.py` 以 `must_fix: []`、`pass: true` 及诚实状态 `status: "partial"` 完成执行，完整保留第 `[5, 13, 14]` 页的溯源说明。
- **产出指标**：22 个已核验节点、12 条实质有向边（全部逐字溯源至 PDF 文本块与 `tab_3`）、12 个已执行可重放查询（覆盖 `paper_1`、`paper_2`、`cross_paper_comparison`、`path_search`、`conflict_and_boundary_audit`），并生成合法的 GraphML XML、DOT、Markdown 报告与 `graph_preview.png`。
