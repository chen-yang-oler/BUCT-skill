# 写作 08｜本地校验器与真实论文自测验证记录

> **说明**：以下指标均来自本地合成测试集与本地公开论文实测验证，**并非**玻尔平台正式评测成绩。

## 1. 本地自测套件（`scripts/self_test.py`，6/6 套件 + 姓氏解析 + 7/7 故障注入全部通过）

| 测试套件 | 验证范围 | 实测结果 |
|---|---|---|
| `t1_en_twocol_docx` | 双栏 PDF（`parse_pdf.py` 栏序保持）+ BibTeX 覆盖早期 PDF 预印本年份与全大写标题（`2024` 覆盖 `2022`）+ `.md` 与 `.docx` 研究记录；`doc_id:anchor` 与 `source_id` 证据检索；数字制引文渲染；原生 `python-docx` 导出（`11,101` 字节） | **Pass**（`citation_coverage_ratio=1.0`，`must_fix=0`） |
| `t2_zh_observational` | 中文稿件 + GB/T 风格引文 + 观察性研究解释边界 | **Pass**（`must_fix=0`） |
| `t3_revision_no_false_block` | 定向 `related_work_only` 修订与 `change_records` 记录；无四节结构误报阻断 | **Pass**（`must_fix=0`） |
| `t4_closed_contract` | 封闭式 `output_contract`（`additionalProperties: false`、`status.enum`、`answer.json` 自定义数组字段） | **Pass**（`0` 契约错误） |
| `t5_fault_injection` 与 `t5b_surname_parsing` | 编造引文（`unverified_quote`）、未知引用 `[@nonexistent_key]`、`[TODO]` 占位符、空话开场、弱拼接、编造数值（`9.9%`）、空语料（`status="unable"`）；双字母姓氏（`Jimmy Ba` -> `Ba`、`Wei Li` -> `Li`）与缩写名（`Smith AB` -> `Smith`）解析 | **7/7 + 4/4 检出** |
| `t6_worked_example` | 端到端运行 `examples/example_case.json` + `literature.json` + `field_protocol.md` + `example_draft.md` + `example_ledger.json` + `example_answer.json` | **Pass**（`must_fix=0`，`warnings_count=0`） |

## 2. 真实公开论文实测（`N19-1423.pdf` + `ba2016-layer-normalization.pdf` + `adam.pdf` + `.bib` + 研究记录）

- **测试语料**：三篇真实公开论文 PDF（BERT 16 页双栏、LayerNorm 14 页、Adam 15 页）与 `.bib` 元数据无损融合（由 5 条原始记录去重归并为 **3** 篇规范论文，并以权威 `.bib` 年份与标题覆盖早期 PDF 推断），另附合成作者研究记录（`own_study.md`）。
- **执行结果**：`finalize.py` 以 `pass: true`、`status: "success"`、`must_fix: []`、`warnings_count: 0` 通过全部校验。
- **产出指标**：正确渲染作者-年份制引文（`(Devlin et al., 2019; Ba et al., 2016)`、`(Kingma & Ba, 2015)`）与规范大小写标题 `"Adam: A Method for Stochastic Optimization"`，`citation_coverage_ratio=1.0`（3/3 覆盖），`verified_quotes_count=4`（100% 逐字溯源至 PDF 文本块、`tab_3` 及研究记录行），`cross_work_comparisons=[["ba2016", "devlin2019", "kingma2015"]]`，并输出完整 `comparison_matrix.md`。
