---
name: atomic-paper-assertions
description: 从科研文献提取可独立核验的原子化科学断言（Nanopublication / 三元组），将每条主谓宾陈述及条件范围绑定到精确原文锚点与最短逐字引文，并支持 RDF/TriG 四图结构（head/assertion/provenance/publication-info）及 JSON 账本校验。通过脚本 check_assertions.py 对 JATS XML（jats_id、jats_path、table_id+cell）、JSON Pointer（json_pointer）及 UTF-8 行号（lines）与源文件 SHA-256 进行确定性核验。适用场景：科学命题拆解、Nanopublication 知识抽取、断言-证据绑定与来源溯源核查（含 atomic assertions、provenance review），即使任务未指定具体工具名。不适用于整篇文献翻译或版面重排编译。
---

# 原子化科学断言抽取与 Nanopublication 溯源（`atomic-paper-assertions`）

> 面向“Nanopublication”任务实现**拆得细**（单一可判定真伪的原子陈述）、**对得上**（最短充分证据与精确选择子）、**追得回**（完整来源元数据、版本与 SHA-256 校验链）与**读得懂**（严格对齐 `output_contract` 与 Nanopublication 图结构规范）。

## 任务解析与输入盘点

执行前先通读 `/input/case.json`、配套 `task.md` 及实际提供的输入文献，明确 `case_id`、`output_contract` 字段定义、期望序列化格式（如 JSON 断言账本或 RDF/TriG）以及要求覆盖的文献范围。探索性账本与中间文件存放在 `/app/work`，最终对齐契约的 `result.json` 及规定输出产物统一交付至 `/app/output`。核心校验脚本与配套说明见 [workflow.md](workflow.md) 与 [README.md](README.md)。

---

## 四步标准提取流程

### 1. 建立来源记录与格式对齐定位
为每篇输入文献建立独立 `sources` 条目，真实保留原文题名、作者、年份、版本号与 DOI（或稳定来源标识），同一论文的不同格式表征共享来源归属：
- **JATS XML**：优先引用原文段落、单元格或题注自带 ID（`{"jats_id": "..."}`）；若节点缺少 ID，使用从根节点出发的 1-based 索引路径选择子（`{"jats_path": "front[1]/article-meta[1]/abstract[1]/p[1]"}`），核对原 XML 正文并保留原始路径。
- **UTF-8 纯文本 / JSON**：分别按 1-based 闭区间行号（`{"lines": [12, 14]}`）或 RFC 6901 JSON Pointer（`{"json_pointer": "/paragraphs/0/text"}`）精准定位；紧缩单行 JSON 同样可由 `json_pointer` 解析单字符串，并列保留原段落 ID 以便复核。
- **PDF 输入**：直接从输入文件生成逐页文本提取作为中间工作副本，遇到模糊片段、特殊符号或表头时务必对照渲染页核实，并在最终证据中区分**原始物理 PDF 页码**与用于自动核验的**派生文本行位置**。

### 2. 原子化拆解断言与角色分类
将复合长句拆分为**可独立判定真伪的原子断言**，切忌把整段摘要塞进单一断言：
- **核心三元组与限定域**：明确写出单个 `subject`、有向 `predicate` 以及 `object`/数值；根据原文必要语义补充计量单位、对比基准（comparator）、研究人群/材料、测定方法及时间条件，并将否定词和限定范围精确绑定到各自所修饰的断言上，切勿张冠李戴。
- **事实角色严格分离**：清晰区分**本研究实测结果**、**文中引述的他人工作**、**作者机制推论**以及**提取者自身的归纳判断**；相互矛盾的发现、不同来源条件及版本差异须分开保留。

### 3. 绑定最短充分证据与表注协同定位
- **最短完整引文**：绑定恰好能支撑断言主体及所有限定条件的最小原文片段；当数值依据依赖表头、基线条件、方法描述或关联脚注时，附加独立 `evidence` 条目分别定位。
- **直引、间接与存疑说明**：写清每条证据的角色及判定理由（直接支撑 / 间接支撑 / 冲突 / 依据不足）。对无法证实的候选主张说明具体原因并**剔除出已确立结论集合**；注意“原文存在某关键词句”并不等同于“支持该断言”（例如引文的时间点不同或该数据实际属于引述他人研究）。

### 4. 账本核验、复审与 Nanopublication 导出
通过确定性校验后，对每条通过校验的断言及其全部引文再做一次人工语义终审（复查主宾方向、限定词、物理单位与范围归属）：
- **序列化规范**：按任务指定形态交付结果；JSON 断言账本需清晰区分断言本体、来源依据（provenance）与发布元数据（publication metadata）。
- **RDF / TriG 规范**：当任务要求 RDF/TriG 导出时，依照 Nanopublication 四图规范（Nanopublication Guidelines）明确划分 `head`、`assertion`、`provenance` 与 `publication-info` 四个命名图（科学断言归属写入 provenance，本次抽取记录的创建元数据写入 publication-info）。本地辅助 ID 仅限本地使用，仅在原文献或任务清单明确已知时才填写版本关联或替代链接（supersession link）。

---

## 本地工作账本规范与校验脚本（`check_assertions.py`）

校验脚本基于 **Python 3.9+ 标准库**运行。工作账本 `/app/work/assertions.json` 为 JSON 对象，包含 `sources` 与 `assertions` 两部分：

| 顶层字段 | 必需子字段与定位规范 |
|---|---|
| `sources[]` | `id`、`title`、相对源目录的 `path`（开启 `--source-root` 时校验未越界及可选 `sha256`）以及 `passages` 映射表（键为自定义 `locator`，值为五类选择子之一） |
| `assertions[]` | 唯一 `id`、`subject`、`predicate`、`object`、可选字符串 `scope`、可选 `required_quotes`（短字面必现清单），以及 `evidence[]`（每项含 `source_id`、`locator` 与字面 `quote`） |

支持在 `passages` 中声明的 5 类确定性选择子格式：
- `{"jats_id": "Par21"}`（匹配唯一 `p`、`td`、`th`、`caption`、`fn` 节点）
- `{"jats_path": "front[1]/article-meta[1]/abstract[1]/p[1]"}`（1-based 路径）
- `{"table_id": "T1", "cell": [2, 3]}`（含表头的 1-based XML 行与实际 `th`/`td` 子格序号；含合并跨度时位置按存储格计，须单独核对视觉列归属）
- `{"json_pointer": "/paragraphs/0/text"}`（RFC 6901 指针）
- `{"lines": [12, 14]}`（UTF-8 文件的 1-based 闭区间行号）

```sh
python3 /skills/weekly-skill/scripts/check_assertions.py /app/work/assertions.json --source-root /input
```

### 校验问题排查与异常处理
- **定位与引文错误修正**：对照原文排查脚手架返回的 `invalid_source_anchor`、`unresolved_locator`、`quote_mismatch`、`duplicate_assertion` 与 `required_quote_missing`；若提供方清单按 SHA-256 指明源文件版本，务必把该校验和填入 `sources[].sha256`，脚本会在接受引文前核对文件原始字节（`source_unavailable` / 校验不匹配时保留未验证标记）。
- **部分可用降级**：若某篇材料确实缺失或不可读，保留其余已验证文献的有效断言，并将受影响记录如实标记为 `partial` 或待定（undetermined）；当输入为非本地文件目录的早期旧版内联文本账本时，省略 `--source-root` 可做一致性初检。
- **交付终检**：写出 `/app/output/result.json` 与所要求导出文件后，再次打开逐键核查 `output_contract`，确认每条断言均指向正确的来源与限定条件，并保留更完整的原始出处与参考文献信息。

---

## 最小示意（合成样例，仅作结构演示）

- **正例拆解**：若来源 `paper-a` 定位 `P9` 原文为 `At 20 °C, membrane B retained 95% after 30 cycles.`，应拆解为主谓宾 `membrane B → retained → 95%`，限定域 `scope` 为 `20 °C; after 30 cycles` 并引述该行原文；讨论节中关于机理的解释性语句须作为独立条目并标注为作者解释。
- **JATS 表格脚注联动**：当表格数值受已关联的 JATS 脚注约束时，将数值单元格与该脚注作为两条独立 `evidence` 条目一并引用（`jats_id` 支持直接解析 `fn` ID 及其内部段落文本），核对呼出标记（callout）确认该限定条件确属目标数据行。
- **关键片段必现约束**：可为原子断言增设 `required_quotes` 数组（如关键条件、表名或限定短语），强制校验所引文本必须显式命中这些字面细节，缺失时保留在 `issues` 报告中以防过宽提取。
