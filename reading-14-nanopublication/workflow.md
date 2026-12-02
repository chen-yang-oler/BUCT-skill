# 操作速查：`atomic-paper-assertions`

> 本文件为 [SKILL.md](SKILL.md) 的账本格式与 CLI 速查；完整规范、RDF/TriG 划分及故障说明见主文档。

## 一、校验命令（Python 3.9+ 标准库）

```sh
# 对实际输入目录核验全部锚点、文件 SHA-256、逐字引文与 required_quotes
python3 -B /skills/weekly-skill/scripts/check_assertions.py /app/work/assertions.json --source-root /input

# 若仅检查自包含内联 passages 账本（无源文件目录），可省略 --source-root
python3 -B /skills/weekly-skill/scripts/check_assertions.py /app/work/assertions.json
```

## 二、`/app/work/assertions.json` 账本模板

```json
{
  "sources": [
    {
      "id": "paper-a",
      "title": "Sample Membrane Study",
      "path": "paper-a.xml",
      "sha256": "<可选：64位小写SHA-256>",
      "passages": {
        "P9": {"jats_id": "Par21"},
        "T1_cell": {"table_id": "T1", "cell": [2, 3]},
        "T1_fn": {"jats_id": "fn1"}
      }
    }
  ],
  "assertions": [
    {
      "id": "A1",
      "subject": "membrane B",
      "predicate": "retained",
      "object": "95%",
      "scope": "20 °C; after 30 cycles",
      "required_quotes": ["20 °C", "30 cycles"],
      "evidence": [
        {
          "source_id": "paper-a",
          "locator": "P9",
          "quote": "At 20 °C, membrane B retained 95% after 30 cycles."
        }
      ]
    }
  ]
}
```

## 三、常见错误码排查速查

| `issues[].kind` | 含义与排查要点 |
|---|---|
| `source_unavailable` | 文件不存在、路径越界或实际字节 SHA-256 与声明不符 |
| `invalid_source_anchor` | 选择子键名或坐标非法（XML 坐标/行号从 1 起，JSON Pointer 须 `/` 开头） |
| `unresolved_locator` | `evidence[].locator` 未在对应 `sources[].passages` 中定义 |
| `quote_mismatch` | `quote` 未在该锚点正文连续出现（检查数字边界防截断或 NFC 空格归一化） |
| `required_quote_missing` | 所绑引文缺少 `required_quotes` 声明的关键限定片段 |
| `duplicate_assertion` | 相同 `(subject, predicate, object, scope, source_ids)` 已存在重复条目 |
