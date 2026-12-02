# 阅读 01｜文献文档解析

本目录提供可复用的科研 PDF 解析 Skill，入口文件为 `SKILL.md`，Skill 标识名为 `literature-document-parser`（平台评测将其安装至 `weekly-skill` 目录时，目录名可与该名称不同）。

运行命令：`python scripts/parse_pdf.py --input <actual.pdf> --output <fresh-empty-directory> --ocr auto`
维护测试：`python tests/test_parser.py`

运行依赖 Python 3.10+，并需至少配备 PyMuPDF 或 Poppler `pdftotext` 之一；可选 `pdfplumber` 与 Tesseract 能力按实际运行环境自动检测，脚本本身不联网安装任何依赖。

主要产物包括 `document.json`、`document.md`、`sections.json`、`tables.json`、`tables.md`、`formulas.json`、`figures.json`、`qc_report.json` 与 `manifest.json`。所有页码均采用 PDF 物理页序；几何推断与结构候选仍须按 `SKILL.md` 规范进行视觉核实。

随附示例与测试均采用合成材料，不包含任何正式案例答案。赛事背景、提交交接及实际验证记录均保存在提交目录之外的同题文件夹中。
