# 修改记录、术语表与审计合同

## 1. 逐句修改记录

`change-log.jsonl` 采用 UTF-8 编码，每个非空行均为一条独立 JSON 对象，外层不得使用 JSON 数组包裹。每个原文单元须且仅出现一次，并严格依原文顺序排列。

必需字段：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `id` | string | 稳定的单元编号，如 `S001`；组记录可使用 `G001` |
| `source_ref` | string | 实际来源定位，如 `source.md / Introduction / P02` 或 PDF 页码与段落 |
| `source` | string | 与该单元完全一致的原文，不得预先清洗、规范化或润色 |
| `polished` | string | 该单元在完整改稿中的对应文本；未改动时须与 `source` 完全一致 |
| `action` | string | `edit` 或 `keep` |
| `categories` | array[string] | 修改类别；未修改时记为 `["none"]` |
| `reason` | string | 具体且可核验的修改理由；`keep` 时可为空字符串 |
| `uncertainty` | string | 待人工确认的事项；无此类事项时为空字符串 |

可扩展添加的字段包括 `terms`、`sources`、`merged_ids`、`notes`、`source_occurrence` 与 `target_occurrence`，但均不得取代上述必需字段。`sources` 仅登记实际查阅的材料及定位，严禁写入未曾读取的文献。同一句在原文或改稿中多次出现时，应分别通过从 1 起算的 `source_occurrence`、`target_occurrence` 指明出现次序，以免定位误落至前一次出现的同文句。

允许使用的类别如下：`grammar`、`syntax`、`spelling`、`collocation`、`punctuation`、`terminology`、`style`、`concision`、`cohesion`、`formatting`、`translation`、`none`。单条记录可包含多个类别，但每项类别均须在理由中有所呼应说明。

修改记录示意（虚构示例）：

```json
{"id":"S001","source_ref":"example / abstract / sentence 1","source":"The results suggests that the treatment significantly reduce inflammation in 8 of 10 mice, which may indicates a potential therapeutic effect [4].","polished":"The results suggest that the treatment significantly reduces inflammation in 8 of 10 mice, which may indicate a potential therapeutic effect [4].","action":"edit","categories":["grammar"],"reason":"Correct subject–verb agreement and verb forms: results suggest, the treatment reduces, and may indicate.","uncertainty":""}
```

未修改句记录示意：

```json
{"id":"S002","source_ref":"example / abstract / sentence 2","source":"No significant difference was detected under the tested conditions.","polished":"No significant difference was detected under the tested conditions.","action":"keep","categories":["none"],"reason":"","uncertainty":""}
```

上述示例仅作接口格式演示，不属于任何正式评测案例。

## 2. 可选术语表

`--termbase` 接收 UTF-8 编码 JSON 文件，顶层包含 `terms` 数组：

```json
{
  "terms": [
    {
      "canonical": "machine learning model",
      "aliases": ["machine-learning model"],
      "full_form": "machine learning",
      "abbreviation": "ML"
    }
  ]
}
```

`canonical` 为必填字段，`aliases` 可省略。审计脚本会将改稿中仍残留的别名判定为错误。仅当同时提供 `full_form` 与 `abbreviation` 时，方才核查英文首现定义；未知全称请留空或省去，严禁凭空猜测。

若术语表存在内部冲突、同一别名指向多个规范词、某规范词被列作另一规范词的别名、同一缩写对应多个全称或全称并不可靠，均不得执行强制替换。脚本会将可明确识别的结构冲突标注为 `termbase_conflict`；同时须把冲突写入 `uncertainty`，必要时仅完成其余无冲突的安全修订。

## 3. 审计命令与退出码

```bash
python "<skill-dir>/scripts/fidelity_audit.py" \
  --source "<原文 UTF-8 文件>" \
  --target "<完整改文 UTF-8 文件>" \
  --edits "<逐句 JSONL>" \
  --report "<输出 JSON>" \
  --termbase "<可选术语 JSON>" \
  --require-full-coverage \
  --strict-warnings
```

`--edits`、`--termbase` 与 `--require-full-coverage` 在命令行语法上属可选参数，但正式交付必须提供逐句记录并开启完整覆盖核验。`--strict-warnings` 会把限定语、否定词及记录顺序等警告计入退出码判断，正式交付前应当启用。

退出码定义：

- `0`：所执行的全部自动检查均通过；
- `1`：至少存在一项保真、覆盖、记录规范或严格警告检查未通过；
- `2`：文件路径缺失、JSON/JSONL 格式无效、UTF-8 解码失败或参数不合法导致无法执行。

报告中的 `status` 取值为 `pass`、`fail` 或 `error`。`pass` 仅表明确定性的文本检查通过，既不证明科学内容无误，也不等同于正式评测得分。

## 4. 自动检查范围

审计脚本主要覆盖以下校验项：

- 数字、科学计数法、数值及其常见单位构成的多重集合差异；
- 行内/独立公式及常见数学环境的逐字差异（仅归一化换行符），以及 LaTeX/Bohr 引用键差异；
- 数字引用与常见图、表、公式文字指向的有序差异；
- 每条修改记录的原文与改文是否均能在相应全文中唯一定位、编号是否不重复、`keep` 记录是否确未改动文本；
- 开启完整覆盖后，记录是否覆盖原文及改稿的所有非空白字符，是否存在漏记的新增内容或遗漏段落；
- 可选术语的别名残留、术语表内部结构冲突以及英文缩写的首次出现定义；
- 常见中英文限定语、否定表达及关系词的数量变动，并输出作为须回读复核的警告。

为防止全文总量掩盖局部错位，脚本还会按逐条记录比对数字、公式、引用与指向。发现任何局部差异时均应回到对应原句排查，不得依靠另一句中的相同符号互相抵消。

## 5. 已知限制与必须人工回读的事项

该脚本并非语义理解模型，亦不宣称能够证明语义绝对等价。中文数词、复杂统计排版、作者—年份引文的各类变体、自定义数学宏、跨句否定作用域（scope）、因果逻辑以及代词指代关系仍须逐句人工回读。即使数字或限定词计数相同，也不代表原句逻辑未发生偏移。

如确因格式转换等需求而需要变动受保护文本，应暂停常规自动润色流程并确认任务授权；严禁通过删减检查项、放宽脚本规则或手工编造假报告来制造通过假象。确系无法消解的差异须保留在审计报告和 `result.json` 的不确定性字段内。

## 6. 平台结果文件

`/app/output/result.json` 须实际读取并严格遵循当前 `/input/case.json` 的 `output_contract`，保留全部原始合同字段以及准确的 `case_id`。常见要求涵盖主结果路径、状态、来源、不确定性、修改记录与审计报告，但具体字段键名、嵌套结构及状态枚举一律以赛题约定为准。

若输出合同规定内嵌完整正文，应在内嵌的同时保存独立的可编辑文件；若要求填写文件路径，则填入实际生成的文件路径。材料缺漏时须交付诚实的部分结果，不得为凑齐字段校验而编造内容。材料缺失、无法判断与运行失败应分别记为 `material_missing`、`needs_human_review`、`execution_error` 或合同指定的等价状态，并说明受影响范围。平台会自行生成对照基线与评测评分，本技能不生成基准分、白板或任何所谓官方案例答案。

## 7. 用同一份逐句记录生成改稿

```bash
python "<skill-dir>/scripts/fidelity_audit.py" \
  --source "/app/work/original.md" \
  --edits "/app/output/change-log.jsonl" \
  --target "/app/output/polished.md" \
  --report "/app/output/fidelity-audit.json" \
  --assemble --strict-warnings
```

拼装生成改稿时须使用全新的输出路径，原稿支持 UTF-8 或带 BOM 的 UTF-8，行尾换行符将统一为 LF。每条 `source` 必须与该原稿快照中的文本严格一致；需保持原样的标题、表格、代码与未改句亦须悉数纳入记录，单元间的原始空白会自动保留继承。候选改稿须在通过全量审计后方才写出，任何漏项、乱序、目标文件已存在或无效记录均会阻断写出并指明故障位置。

`edit_claim_scope` 会按句列出限定词、否定词及关系词的变化情况，复核时应重点核查实际主语、作用范围、因果强度与否定归属。图表分图编号及 LaTeX 引用命令的前后修饰选项亦纳入比对。原稿字节哈希记于 `inputs.source.original_bytes_sha256`，逐句记录字节哈希记于 `inputs.edits_sha256`。

交付文件齐全后，在常规审计命令中追加 `--case` 与 `--result` 参数，核查实际 `case_id` 及所有声明的顶层字段（包括 schema 中的可选字段）。具体字段类型、嵌套约束与主产物内容仍须对照原合同逐项核验。
