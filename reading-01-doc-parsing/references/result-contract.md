# 结果、证据与变更记录合同

本文件约定通用的后备结果结构。实际 `/input/case.json` 中的 `output_contract` 始终具有最高优先级：字段名、字段层级、必需键、状态枚举及文件格式均须严格按原合同执行，不得为套用本示例而删除或重命名原合同字段。

## 1. 最终文件

每个案例至少写入 `/app/output/result.json`，并将任务要求的结构化产物或可编辑产物存放于 `/app/output`。解析工作文件可暂存于 `/app/work`，但最终交付所引用的文件必须复制或生成至 `/app/output`，并使用真实存在的相对路径。

`result.json` 必须是 UTF-8 编码、无注释、无 `NaN`/`Infinity` 的有效 JSON。数组为空仅表示不存在该项，严禁用空数组掩盖未执行的检查；未执行或无法判断的内容应记入 `uncertainty` 并如实反映在 `status` 中。

## 2. 原合同未规定时的后备结构

```json
{
  "case_id": "来自 case.json 的实际标识",
  "status": "success | partial | unreadable | refused",
  "result": {
    "answer": "按 task.md 组织的实际答案、翻译、提取字段或知识结构"
  },
  "sources": [
    {
      "pdf": "实际文件名.pdf",
      "sha256": "实际输入文件的 SHA-256",
      "page": 1,
      "block_id": "p0001_b001",
      "line_id": "p0001_b001_l01",
      "bbox": [0.0, 0.0, 100.0, 20.0],
      "quote": "支持该结论的逐字原文",
      "source_type": "pdf_text_layer | ocr | rendered_page",
      "verification": "text_only | visually_verified | unresolved"
    }
  ],
  "uncertainty": [
    {
      "item": "未解决的具体字段、页码或结构",
      "reason": "未报告、不可读、工具缺失、材料冲突或尚未核验",
      "pages": [1],
      "effect": "对结论或交付范围的实际影响"
    }
  ],
  "artifacts": [
    {
      "path": "parsed/document.json",
      "kind": "structured_extraction",
      "sha256": "实际输出文件的 SHA-256"
    }
  ],
  "change_records": [
    {
      "target": "实际区块、表格或输出文件",
      "operation": "ocr | reading_order_inference | table_transcription | latex_transcription | translation | normalization",
      "detail": "简述可审计操作及未解决项，不记录隐含思维过程"
    }
  ]
}
```

若原合同要求 `answer`、`tables` 或其他键位于顶层，须直接置于顶层，不要额外包裹进 `result`。可按需补充 `sources`、`uncertainty`、`artifacts` 和 `change_records`，但不得替代原合同要求的内容字段。

## 3. 证据粒度

- 每条关键数值、结论、提取字段或翻译段落至少绑定一个直接来源。多项结论源自不同页码时须分别给出对应来源，不得以单一总页码笼统覆盖。
- `page` 为从 1 开始的 PDF 物理页码。`bbox` 来自解析记录，采用应用旋转后的可见页面左上角坐标系（`displayed_page_top_left`）；若由人工视觉补充且缺乏可靠坐标，应省略 `bbox`（严禁编造坐标），并将 `source_type` 设为 `rendered_page`。
- `quote` 必须逐字支持对应结论。概括或推断可写入答案正文，但须明确标注为概括或推断；引文不得以译文、摘要或模型记忆替代。
- 表格证据须补充 `table_id`、`row`、`column`（均从 1 开始）及对应 `source_line_ids`，优先从 `cell_objects` 读取。若 OCR 后的来源行属于 `original_text_blocks_preserved`，应在该保留集合中定位。跨页续表中的单行若跨越多个页面，须列出全部来源。
- 公式证据须补充 `source_line_id` 及公式编号（仅当原文可见）。LaTeX 属于转写结果，不得冒充 PDF 中的原始字符串。
- OCR 证据保留 `source_type: "ocr"` 与置信度（若有）；当置信度较低或关键字符尚未经过视觉复核时，`verification` 不得标为 `visually_verified`。

## 4. 状态和变更

`success` 仅表示任务范围已完成且关键项均已核验，并不意味着论文结论本身为真。`partial` 须明确说明缺失部分是否影响最终答案。`unreadable` 或 `refused` 仍须保留 `case_id`、具体原因以及真实生成的诊断产物。

变更记录面向可审计操作，而非推理日志。至少须记录 OCR、人工表格转录、跨页表格合并、公式 LaTeX 转写、去连字符、阅读顺序人工调整，以及任何对原始提取值的解释性展开；未作修改的原始提取无需逐行记录。

## 5. 最小调用示例（合成接口示意，非正式案例结果）

示意输入：`/input/case.json` 包含 `case_id: "synthetic-demo"`，并要求顶层字段 `answer` 与 `sources`；`/input/demo.pdf` 为实际待解析文件。

```text
python "/skills/weekly-skill/scripts/parse_pdf.py" --input "/input/demo.pdf" --output "/app/work/parsed" --ocr auto --ocr-lang eng
```

以下示意输出仅用于展示接口结构，尖括号内占位符须由实际运行结果替换：

```json
{
  "case_id": "synthetic-demo",
  "status": "partial",
  "answer": "<根据实际 demo.pdf 和 task.md 生成；此处不是答案>",
  "sources": [],
  "uncertainty": [
    {
      "item": "示意：尚未执行解析",
      "reason": "这是接口示例而非正式案例运行",
      "pages": [],
      "effect": "不能据此形成科研结论"
    }
  ],
  "artifacts": [],
  "change_records": []
}
```

## 6. 写回前检查

1. 重新读取原始 `case.json`、`task.md` 与最终 `result.json`，逐键核对 `output_contract`。
2. 核查所有必填字段、状态枚举值、文件扩展名与嵌套层级，确认 `case_id` 与当前案例完全一致。
3. 逐一打开关键证据所在区块，复核引文、页码、坐标及答案；逐一确认 `artifacts` 路径真实存在且哈希对应最终版本。
4. 确认未报告项与失败页未被写成事实，关键表格和公式已完成视觉核验或明确标为未核验。
5. 最终回复仅概述交付状态、主要产物与尚存限制，严禁虚构平台分数、隐藏案例表现或基准提升。

## 从引文查回页面区块

运行 `python scripts/find_evidence.py --document /app/work/parsed/document.json --quote 'known excerpt' --limit 12`，可返回文件哈希、PDF 物理页码、区块 ID、行 ID、文字来源及边界框；也可附加 `--first-page` 与 `--last-page` 限定检索范围。查询支持折叠空白并忽略大小写，仅匹配同一区块内的连续文字。遇到重名、混栏、OCR、跨块引文或表格数值时，仍须对照渲染页复核。应优先保存检索到的确切来源行，再判断其是否足以支撑答案。

表格坐标按引擎实际行序导出并保留缺位单元格。同一区域存在两个不一致的结果时，`fallback_review_candidate` 会保存备选结果，须对照原页裁定。不同区域的表格各自使用独立的页内 ID。
