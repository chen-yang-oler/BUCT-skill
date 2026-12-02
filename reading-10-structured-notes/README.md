# 阅读 10｜从章节到证据的科研笔记（`section-evidence-notes`）

按论文真实的章节树与论证顺序制作可检索结构化笔记，并将每一条关键论断、定量数值及分母、适用条件、文献冲突和未报告边界精确回链至原文锚点，助力实现科研阅读“**对得上、留得住、找得回、用得上**”。

---

## 一、核心设计与文件结构

本 Skill 将“文献理解与写作”交由执行 Agent 完成，同时用一组零网络、零外部模型依赖的确定性 Python 脚本确保**原句定位、数值/分母核对、跨章节追问与 JSON Schema 契约交付**的严谨性。

| 文件路径 | 用途与说明 | 何时查阅 / 调用 |
|---|---|---|
| [SKILL.md](SKILL.md) | 技能本体：触发条件、五步阅读与写卡规范、疑难版式/扫描件处置及预算注意事项 | 任务触发后首先精读 |
| [workflow.md](workflow.md) | 操作速查：五步命令清单、写卡核对项、扫描件 `Parent`/`SHA-256` 转录规范与 `fields.json` 映射示例 | 日常执行或快速核查参数格式时 |
| [examples/demo.md](examples/demo.md) | 最小调用示例：合成样例 `toy.md`、完整 CLI 调用与 `notes.json`/`notes.md` 示意输出 | 首次使用或核对最小格式时 |
| `scripts/source_index.py` | 多格式原文解析与分块建索引（PDF / JATS XML / DOCX / UTF-8 Markdown / TXT），按摘要去重并绑定扫描件物理页转录 | 第 1 步建立 `index.json` |
| `scripts/notes.py` | 提供 `find`（段落定位检索）、`check`（引文/数值/分母/状态/条件/关联校验与 `notes.md`/`notes.tsv` 导出）、`ask`（按词表/问题/上下文加权召回证据卡片） | 第 2–4 步检索、核验与追问 |
| `scripts/case_output.py` | 支持 `$json`/`$text`/`$artifact` 绑定，依据 `output_contract`（优先 `jsonschema`，缺失时用内置 `portable_check`）校验并原子写入 `result.json` | 第 5 步契约映射与交付 |
| `scripts/check_case.py` | 独立复检已生成的 `result.json`、原 `case_id`、`output_contract` 约束及产物路径有效性 | 交付前终检 |
| `scripts/selftest.py` | 内置自检套件（含正常链路及锚点错误、数值篡改、单侧冲突、版本哈希失效、文件缺失与嵌套契约反例） | 修改说明或环境部署后验证 |

---

## 二、运行环境与依赖条件

- **基础运行环境**：**Python 3.9+**（标准库即可运行 JATS XML / `.nxml`、DOCX、Markdown、纯文本建索引，以及 `notes.py`、`case_output.py`、`check_case.py` 和 `selftest.py`）。
- **PDF 与视觉可选依赖**：
  - 文本型 PDF 首选系统工具 Poppler `pdftotext`（`-bbox-layout`）；缺失时自动回退至 Python `pdfplumber`（在 **`pdfplumber==0.11.9`** 上验证，环境允许时可通过 `python3 -m pip install pdfplumber==0.11.9` 安装）。
  - 复杂双栏、图像表与扫描页辅助检查可选 `pdftoppm`（如 `pdftoppm -f N -l N -r 140 -png`）与 `tesseract`（如 `-l eng` 或确认 `tesseract --list-langs` 含 `chi_sim`）。
  - 合同校验优先调用 `jsonschema` + `referencing`，未安装时自动启用 `case_output.py` 内置全功能校验器（支持 `$ref`、`allOf`/`anyOf`/`oneOf`/`not`、`if`/`then`/`else`、`patternProperties`、`additionalProperties`、`uniqueItems` 等）。

---

## 三、核心字段字典与锚点约定

- **区块锚点（`anchor`）**：由 `source_index.py` 生成 `<文件SHA-256前12位>-<4位序号>`（如 `3a9f0c12d4b8-0002`）。当源文件改动时哈希前缀自动变更，强迫重索引以防止旧锚点失效。
- **卡片类型（`kind`）**：`question` \| `data` \| `method` \| `finding` \| `interpretation` \| `limitation` \| `recommendation`。
- **依据状态（`status`）**：
  - `supported`：原文直接报告，须附逐字 `evidence`；
  - `inference`：读者基于原文推导或单位换算，须附 `evidence` 与写明公式/分母/单位/舍入的 `boundary`；
  - `not_reported`：已在明确范围检索但未报告，须在 `boundary` 说明检索范围；
  - `inaccessible`：受加密、缺页或图像模糊等客观条件限制无法读取，须说明阻碍与待核物理页；
  - `conflicting`：存在相互矛盾的结论或数值，须至少保留 **2 条不同 `(anchor, quote)` 的双方原句**并在 `boundary` 排除人群/版本差异。
- **跨节关联（`links[].relation`）**：`supports` \| `qualifies` \| `contrasts` \| `depends_on` \| `uses`。

---

## 四、适用范围、已知限制与自检方法

- **适用范围**：单篇或多篇混传科研文献的结构化笔记生成、定量测量（含分子/分母）精准溯源、文献冲突保留、跨章节问答与基于 JSON Schema `output_contract` 的结构化交付。
- **已知限制**：
  1. 严格离线运行，不访问外部数据库补充未提供的文献元数据。
  2. 文本逐字核验仅确认引文真实存在于对应区块中；**论断逻辑推演、否定词保真、图表误差线解读与无文字层公式符号**仍须结合原页渲染图像由阅读者复核。
- **安装后快速自检**：
  ```sh
  python3 scripts/selftest.py
  ```
  预期输出两行 `PASS:` 汇总日志且退出码为 `0`（版本：`v1.0`）。
