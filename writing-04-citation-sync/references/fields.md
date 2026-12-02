# 字段与编号示例

工具接收 UTF-8 编码的工作稿与 CSL-JSON 数组作为输入。库中每条文献记录均应包含唯一 `id` 与 `title`，并可按需附带 `type`、`author`（含 `given`、`family` 或机构名称 `literal`）、`issued.date-parts`、`container-title`、`volume`、`issue`、`page`、裸 DOI 或 DOI 链接以及 `URL`，此外可另行保留实际出处链接与核验说明。原始 CSL 字段会完整写入审计输出。

同步器可识别 `[@first]`、`[@first; @second]`、`[@first, p. 4]` 以及配备明确映射表的 `[3]`、`[2, 4–6]`。每一旧编号仅绑定至单一文献键，严禁按排序后的文献库下标逆推旧号；并列引组遵循组内书写先后赋予首引序号。围栏代码块、行内反引号代码、常用数学定界符区域以及行内 Markdown 超链接均自动跳过；对于结构更复杂的出版模板、叙述式引文或 Word 域代码，应先在原生格式解析器或语法树上核实后，再转换为清晰的待同步引用文本。

生成的 `audit.json` 记录了工作稿、文献库与旧编号映射表各自的文件名及 SHA-256 校验值，并列明每一正文引文的所在位置、解析键名、规范作品身份、重排新号、兼容去重归并情况、元数据矛盾以及闲置未用记录。坐标采用原稿 1 起始行列号与 0 起始字符切片 `[start, end)`。状态取值 `ready` 表示机制同步通过，`blocked` 表示保留原稿未改并挂起待查；对应输出文件为 `body.md`、`references.md` 与 `manuscript.md`。当状态处于阻塞态时，`references.md` 维持空内容，审计报告内出现的局部计划编号仅供诊断参考，不得用于正式交稿。

## 合成最小示例

假设 `body.md` 内容为 `Method B is documented [@b]. Method A is documented [@a]. The second mention of B [@b].`

```json
[
  {"id":"a","type":"report","title":"Synthetic Method A","author":[{"literal":"Example Lab"}],"issued":{"date-parts":[[2025]]}},
  {"id":"b","type":"report","title":"Synthetic Method B","author":[{"literal":"Example Lab"}],"issued":{"date-parts":[[2025]]}}
]
```

经由 Skill 指定命令运行后，正文三处引用位点依次转为 `[1]`、`[2]`、`[1]`；文末书目第 1 条对应文献 B，第 2 条对应文献 A。倘若旧稿中出现 `[7]`，只需通过映射 `{"7":"b"}` 即可绑定至文献 B。以上数据仅作演示用途。
