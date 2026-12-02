# 操作速查：从精读到可复用交付

> 适用场景：快速查阅五步执行命令、扫描件转录声明规范以及 `case_output.py` 的结果绑定格式；完整规则、枚举取值与边界处理说明见 [SKILL.md](SKILL.md)。

## 一、执行原则

1. 先读 `/input/case.json`、配套 `task.md` 与实际论文材料，明确目标语言、回答问题、篇幅、原始 `case_id`、`output_contract` 及要求产出的文件类型。
2. 开篇先点出读者关注的核心问题，再用 2–3 句概括论文做了什么、最可靠的结论以及成立前提；正文卡片严格按原论文章节顺序组织，若任务聚焦特定子问题，优先完整作答这些核心问题。

## 二、标准五步命令流

在已安装本技能的目录（平台环境为 `/skills/weekly-skill`）下执行：

```sh
SKILL=/skills/weekly-skill
mkdir -p /app/work /app/output

# 1. 多格式建索引（可同时传入主文 PDF/JATS/DOCX/MD 与补充材料/转录文本）
python3 "$SKILL/scripts/source_index.py" /input/paper.pdf -o /app/work/index.json

# 2. 按任务关键词定位候选块，再回读上下文、表头与人群边界
python3 "$SKILL/scripts/notes.py" find /app/work/index.json "论文中的确切术语"

# 3. 撰写 /app/output/notes.json 后校验，通过后自动导出 notes.md 与 notes.tsv
python3 "$SKILL/scripts/notes.py" check /app/work/index.json /app/output/notes.json \
  --report /app/work/check.json \
  --markdown /app/output/notes.md \
  --tsv /app/output/notes.tsv

# 4. 用实际追问验证笔记可检索性与证据链回读
python3 "$SKILL/scripts/notes.py" ask /app/work/index.json /app/output/notes.json \
  "本研究中哪项测量回答了原问题？" --kind finding

# 5. 将核验后的内容与并列交付路径映射并写入 /app/output/result.json，再执行终检
python3 "$SKILL/scripts/case_output.py" --case /input/case.json --result /app/output/result.json --map /app/work/fields.json
python3 "$SKILL/scripts/check_case.py" /input/case.json /app/output/result.json
```

## 三、写卡核对清单

- **单卡结构**：每条卡片写全 `id`、`section`、`kind`、`claim`、`conditions`、`status`、`evidence`；每条证据包含 `anchor` 与该块内连续逐字出现的 `quote`。允许单卡绑定多条证据，综合解释须分别保留各自研究对象与条件。
- **量化与分母**：量化结果必须写清单位、分母、比较对象与误差定义；凡有稳定原文数值者，使用 `measurements` 单独绑定 `value_anchor` 与 `denominator_anchor`。
- **边界分离**：明确区分原作者表述（`supported`）、读者推算与单位换算（`inference` + 写清公式与舍入的 `boundary`）、正文已检索但未报告项（`not_reported`）、受阻不可读材料（`inaccessible`）以及相互矛盾的双方证据（`conflicting` + ≥2 条双方原文）。
- **可检索设计**：根据任务要求补充 `tags`、`aliases`、跨章节关系 `links` 与 `reader_questions`，确保 `ask` 命令能精准召回。

## 四、扫描件与图表手工转录规范

遇到无可用文字层的扫描 PDF 图表，先用 `pdftoppm` 渲染原页查看后再行转录；将转录保存为 UTF-8 Markdown 时须遵守以下头部与物理页标记，并与原 PDF 一同传入 `source_index.py`：

```markdown
# Visual Transcription Notes
Parent: 原文件.pdf. SHA-256: <原件64位小写SHA-256哈希>

## Physical page 3, printed 170, Table 1 / row 2
<按原图逐字记录的表头与数据文本>
```

> 索引器会核验原件文件名、SHA-256 及物理页码是否越界；图表中无法看清或存在歧义的数值须如实标注为 `inaccessible` 或保留估读范围，原始测量值始终以原图为准。JATS XML 中的上下标和分式同样需对照原始页面检查排版效果。

## 五、交付结果映射示意（`/app/work/fields.json`）

`case_output.py --map` 支持 `$json`（JSON Pointer 切片读取）、`$text`（纯文本嵌入）、`$artifact`（验证并填入相对输出目录的路径）以及字面值，同时会保留独立的 `notes.json` 与 `notes.md` 并列文件：

```json
{
  "status": "success",
  "answer": "基于已校准传感器组（n=18）的明确回答与出处边界说明...",
  "notes": {"$json": "notes.json#/notes"},
  "reading_copy": {"$text": "notes.md"},
  "artifacts": [
    {"name": "structured_notes", "path": {"$artifact": "notes.json"}},
    {"name": "readable_notes", "path": {"$artifact": "notes.md"}}
  ],
  "uncertainties": ["已查章节与未报告项摘要"]
}
```
