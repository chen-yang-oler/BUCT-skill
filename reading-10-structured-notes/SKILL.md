---
name: section-evidence-notes
description: 科研文献阅读、按论文原章节与论证顺序构建可检索结构化笔记、论文卡片、知识点条目、跨章节关联与可核验问答。支持 PDF、JATS XML、DOCX、UTF-8 Markdown 及纯文本；将每条论断、定量数值与分母、成立条件和局限精确绑定原文块锚点与页码，产出可审计的 notes.json、notes.md、notes.tsv 及对齐 output_contract 的 result.json。适用场景：用户提供论文或科研病例材料要求做文献总结、章节摘要、paper card、跨篇或跨节比较、数据核验、记录未报告/冲突/不可读边界，或回答带出处依据的科研问题（含 literature summary、structured notes、evidence grounding、section-aligned reading 等英文任务），即使未明确提到“笔记”或“卡片”。不适用于纯全文翻译或 LaTeX 排版编译。
---

# 从章节到证据的科研笔记（`section-evidence-notes`）

> 将科研文献整理为**对得上**（原章节顺序）、**留得住**（方法/数值/分母/成立条件与局限）、**找得回**（块锚点/页码/坐标/图表位置）且**用得上**（可检索、可复用、跨节可追问）的证据型笔记与任务交付物。

## 运行环境与入口定位

- **路径变量**：评测环境将本技能挂载于 `/skills/weekly-skill`；本地调用时将 `$SKILL` 指向本文件所在目录。脚本基于 **Python 3.9+** 离线运行，不依赖网络或外部模型服务。
- **事实优先级**：先读取 `/input/case.json` 与配套 `task.md`，以实际问题、输入清单和 `output_contract` 决定笔记语言、详略、必填字段与交付形式，不要凭文件名称猜测正文内容。
- **辅助文档导航**：
  - 快速操作清单、手工转录模板与 `fields.json` 映射示例见 [workflow.md](workflow.md)（执行常规案例时快速查阅）。
  - 最小可运行输入与输出示例见 [examples/demo.md](examples/demo.md)（首次了解接口格式或跑通示例前阅读）。
  - 目录结构、依赖条件、字段字典与限制说明见 [README.md](README.md)。

---

## 第一步：建立材料索引并识别输入边界

在撰写任何摘要或回答前先建索引，是为了给每个段落、表行和公式分配稳定的可验证锚点（`<文件SHA256前12位>-<四位序号>`），并自动按文件摘要去重，避免后续因页码混淆或版本变动导致引文脱链。

```sh
SKILL=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL/scripts/source_index.py" /input/实际论文.pdf /input/实际附录.docx -o /app/work/index.json
python3 "$SKILL/scripts/notes.py" find /app/work/index.json "研究问题关键词"
```

- **材料适配与格式支持**：
  - 命令参数替换为真实输入路径（支持单篇或多篇混传）。JATS XML（`.xml`/`.nxml`）、Word（`.docx`）、UTF-8 Markdown（`.md`）与纯文本（`.txt`）直接使用 Python 标准库解析。
  - 数字 PDF 首选 Poppler `pdftotext -bbox-layout`，缺失时自动降级为 `pdfplumber` 逐行提取（已在 `0.11.9` 验证）；若缺少可用依赖，依据环境资源清单使用已安装工具，在具备安装权限时可选安装 `pdfplumber==0.11.9`。
- **块定位与来源隔离**：
  - 索引保留原文、章节路径、XML XPath 路径、DOCX 段落/表行序号、文本行范围，以及 PDF 物理页码与页面坐标；印刷页码与 PDF 物理页码需分别记录。
  - 从正文核对文献作者、标题、版本与 DOI，并将主文和补充材料的文件名及 SHA-256 存入结果。
  - 先用 `notes.py find` 检索候选段落，再回读完整上下文、前后相邻段落与对应表头，重点核查“**谁被初步筛选、谁最终进入分析、哪个样本子集支撑该比例**”。严格区分目录项、引述他人工作、新闻摘要与本研究自身的实验结果。

---

## 第二步：按原章节构建结构化笔记（`/app/output/notes.json`）

撰写结构化笔记时遵循以下结构与证据规范，保证既能还原作者原始论证脉络，又能经受 `notes.py check` 确定性校验：

### 1. 章节对齐（对得上）
- **保留真实标题树**：按论文实际节序逐节记录“本节解决什么问题、提供了什么证据、如何承接下一节”；非 IMRaD 论文保持原作者的论证结构，勿套用通用摘要模板重排顺序。
- **多篇与无标题处置**：多篇来源分别建树；无章节标题的短文本/材料按物理页与首句边界切分，并注明“编辑分段”。

### 2. 条目粒度、字段与状态（留得住、找得回）
每条卡片仅承载**一项可独立核查的论断**，必要字段与枚举如下：

| 字段 | 规范与取值 | 说明与原因 |
|---|---|---|
| `id` | 唯一稳定字符串（如 `Q1`、`M1`、`R1`、`L1`） | 不可缺失或重复，供 `links` 与 `reader_questions` 精确引用 |
| `section` | 字符串数组（如 `["2 Results"]`） | 须与 `index.json` 中的章节路径一致，不一致会触发章节错配警告 |
| `kind` | `question` \| `data` \| `method` \| `finding` \| `interpretation` \| `limitation` \| `recommendation` | 严格区分研究问题、样本数据、方法条件、直接发现、作者解释、局限与建议 |
| `status` | `supported` \| `inference` \| `not_reported` \| `inaccessible` \| `conflicting` | 将原文直接报告、读者推算、未报告、受阻不可读及文献冲突显式分离 |
| `claim` | 目标语言简洁陈述 | 用病例/任务要求语言概括，**必须完整保留**原文数字、单位、比较符号、否定词、近似词与不确定区间 |
| `conditions` | 适用前提说明 | 建议写全人群/样本/数据集、实验时段、模型、对照组、单位或适用范围（`finding` 类缺失会告警） |
| `boundary` | 适用范围、推论算式或缺失原因 | **`inference`、`not_reported`、`inaccessible`、`conflicting` 四类必填**：`inference` 写明公式、分母、单位与舍入；`not_reported` 说明已检索范围；`inaccessible` 写清阻碍与待补看物理页；`conflicting` 先排除人群或版本差异 |
| `evidence` | `[{"anchor": "...", "quote": "..."}]` | `supported` / `inference` 至少 1 条；`conflicting` 须含 **≥ 2 条不同 `(anchor, quote)` 双方原句**。`quote` 须为对应锚点块中连续出现的逐字原文（含原文符号与否定词，译文只放在 `claim`） |
| `tags` / `aliases` | 关键词与缩写/别名列表 | 方便按术语或缩写检索复用；同名术语在不同语境含义不同时拆分建卡 |

### 3. 定量数值与分母分开核验
出现计数、比例或定量测量结果时，建议在卡片内增设 `measurements` 数组。论文常在同一段落或跨节同时给出“初筛人数”与“进入分析/校准人数”，把 `value_anchor` 与 `denominator_anchor` 分开绑定后，脚本可在各自指定引文内独立校验，防止张冠李戴；对于原文未给出明确分母的比例，必须在 `boundary` 如实注明，**切勿根据百分比倒推虚假样本数**。

```json
"measurements": [
  {
    "value": "5",
    "unit": "sensors",
    "population": "calibrated sensors",
    "value_anchor": "<hash12>-0004",
    "denominator": "6",
    "denominator_anchor": "<hash12>-0002"
  }
]
```

### 4. 跨章节关联与追问复用（用得上）
- **原题追问（`reader_questions`）**：将原任务中的核心追问存入顶层 `reader_questions`，如 `{"question": "两种拟合的条件有何不同？", "notes": ["R1", "M2"]}`，生成结果时会自动把问题、证据、分母与关联卡片串联输出。
- **跨章节推理链（`links`）**：用 `{"from": "R1", "to": "M1", "relation": "qualifies", "reason": "..."}` 显式说明两条原文证据如何相互支撑、限定或对比；`relation` 取值为 `supports`、`qualifies`、`contrasts`、`depends_on` 或 `uses`。

### 5. `notes.json` 最小结构示例
```json
{
  "case_id": "<原 case.json 中的 case_id>",
  "title": "论文标题或笔记主题",
  "lang": "zh",
  "overview": "2–3 句概括研究目的、最核心发现及主要前提条件。",
  "reader_questions": [
    {"question": "任务核心追问？", "notes": ["R1"]}
  ],
  "notes": [
    {
      "id": "R1",
      "section": ["2 Results"],
      "kind": "finding",
      "status": "supported",
      "claim": "在 25 °C、72 h 测试中，18 个已校准传感器中有 15 个基线漂移控制在 1.5 mV 以内。",
      "conditions": "仅统计通过前期机械筛选的 18 个已校准传感器（25 °C，72 h）",
      "evidence": [
        {"anchor": "<hash12>-0002", "quote": "only the 18 calibrated sensors entered drift testing at 25 °C over 72 h."},
        {"anchor": "<hash12>-0003", "quote": "15 of the 18 calibrated sensors maintained baseline drift within 1.5 mV."}
      ],
      "measurements": [
        {
          "value": "15",
          "unit": "sensors",
          "population": "calibrated sensors within 1.5 mV",
          "value_anchor": "<hash12>-0003",
          "denominator": "18",
          "denominator_anchor": "<hash12>-0002"
        }
      ],
      "tags": ["sensor drift", "calibration"],
      "aliases": ["baseline drift"]
    }
  ],
  "links": [
    {"from": "R1", "to": "M1", "relation": "depends_on", "reason": "R1 的分母 18 由 M1 排除 6 个不合格传感器后确定。"}
  ]
}
```

---

## 第三步：核验、追问与跨节审读

```sh
python3 "$SKILL/scripts/notes.py" check /app/work/index.json /app/output/notes.json \
  --report /app/work/check.json \
  --markdown /app/output/notes.md \
  --tsv /app/output/notes.tsv
python3 "$SKILL/scripts/notes.py" ask /app/work/index.json /app/output/notes.json "读者的实际问题" --limit 3
```

- **处理校验结果**：建议先落盘阶段性可用结果以保护预算。当 `check` 返回非零状态时，重点排查重复 ID、非法 `kind`/`status`、断裂锚点、引文未命中、`measurements` 值与锚点不符或缺失 `boundary`。只有 `passed: true` 时才会导出 `notes.md` 与 `notes.tsv`。
- **注意脚本边界（逐字核验 ≠ 逻辑成立）**：对数值未出现在引文、`finding` 缺条件或章节路径偏离等警告，务必对照原文逐条核对；若原文使用英文数词（如 *five/six*）而笔记改写为阿拉伯数字，或存在单位换算，请改标 `inference` 并在 `boundary` 写清依据（`measurements` 亦须与指定锚点原句的数字/字面量及大小写一致）。脚本只能证明引文逐字存在，**论断是否真的能由证据推出仍须人工审读**——重点复核否定词、因果措辞、分母归属、物理单位与误差线定义，跨图表综合结论须关联多处来源。

---

## 第四步：按原合同组装并校验最终交付（`/app/output/result.json`）

```sh
python3 "$SKILL/scripts/case_output.py" --case /input/case.json --result /app/output/result.json --map /app/work/fields.json
python3 "$SKILL/scripts/check_case.py" /input/case.json /app/output/result.json
```

- **对齐 `output_contract`**：必须保留原 `case_id`、全部声明字段、嵌套结构及规定数据类型；结果中应真实体现主结果、来源与文件摘要定位、运行状态、未决边界、`notes.json` / `notes.md` 相对路径及必要的修订记录（参考结果格式说明见 [workflow.md](workflow.md)）。
- **处理封闭合同与复杂 Schema**：若合同设置 `additionalProperties: false` 禁止附加字段，请勿强行塞入未声明键，而是将完整笔记保留在并列输出文件（`notes.json`、`notes.md`）；若 `check_case.py` 返回的 `manual_checks` 提示组合 schema 或文字化要求，对照原题面逐一核实每问是否已作答、是否覆盖必答章节或写明缺失范围。基于真实运行情况诚实报告完成状态，无需编造对照基准得分。

---

## 第五步：疑难版式、图表转录与长文策略

- **双栏 PDF 与图像渲染查看**：阅读顺序存疑时，运行 `pdftoppm -f N -l N -r 140 -png paper.pdf page` 渲染原页图像，按栏序与跨栏标题人工确认区块边界。
- **扫描件、OCR 与可溯源转录**：
  - 可先检查可用语言包（如执行 `tesseract --list-langs` 确认是否包含 `chi_sim`），再运行 `tesseract page-N.png stdout -l eng`（或可用中文包）辅助识别；公式上下标与小数点必须对照原图逐项核对。
  - 若将手工/OCR 转录保存为 UTF-8 Markdown 并重新建索引，须在首行之后按格式声明原件文件名与 64 位 SHA-256（如 `Parent: 原件.pdf. SHA-256: <64位哈希>`），并在每个区域以 `## Physical page N, printed ..., Table 1 / row ...` 作标题，`source_index.py` 会自动绑定原件及物理页码校验。图像中估读的数字须注明精度范围，工具缺失或图像读不清时如实标为 `inaccessible` 并保留部分可用结果。
- **复杂表格与公式**：DOCX 合并单元格、PDF 多栏表、矢量图标签与无文字层公式需结合原页渲染图复核；JATS XML 表格保留原单元格行序，遇多层表头时同时引用表头行与对应数据行；遇到 `[MathML: inspect original ... layout]` 标记或 PDF 未识别节标题时，按页区块确认并注明依据。
- **长文读取与版本重索引**：面对超长文献，先通读目录、摘要、各节首尾与核心图表说明，再围绕任务问题用 `find` 检索局部并随读随存卡片；一旦输入材料修订或补充转录，**必须重建 `index.json` 并重跑 `notes.py check`**，因为摘要哈希前缀改变会使旧锚点失效。
- **开发评测对照建议**：修改或扩展笔记方法后，运行 `python3 scripts/selftest.py` 校验负例与版本失效测试；可在固定同语料与同解析器条件下，对照评估逐条有据率、分母准确数、缺失/冲突标注完整性与待人工修正条目数，并如实记录实测预算与原始输出。
