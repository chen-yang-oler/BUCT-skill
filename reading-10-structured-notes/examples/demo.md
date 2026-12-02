# 最小调用示例（合成示例，非正式测试案例）

> 本文档展示一份最小可运行合成样例，用于说明输入材料、`source_index.py` / `notes.py` 调用方式与校验后的输出结构，不代表或冒充平台正式测试案例。

## 一、一键运行内置自检

在 Skill 根目录执行以下命令，脚本会在临时目录自动生成测试输入，依次运行建索引、检索、错例负例测试、Markdown 导出及合同类型检查，并在结束后自动清理临时目录：

```sh
python3 scripts/selftest.py
```

预期输出两行 `PASS:` 汇总信息且退出码为 `0`。

## 二、示例输入材料

1. 合成文献 `toy.md`：
   ```markdown
   # Observation

   Eight sensors were screened. Six sensors passed calibration.

   # Response

   Five of six calibrated sensors stayed within 2 mV.
   ```
2. 合成案例 `case.json`：
   ```json
   {
     "case_id": "demo",
     "output_contract": {
       "type": "object",
       "required": ["case_id", "status", "answer"],
       "properties": {
         "case_id": {"type": "string"},
         "status": {"type": "string", "enum": ["success", "partial", "unable"]},
         "answer": {"type": "string"}
       }
     }
   }
   ```

## 三、完整调用流程

```sh
python3 scripts/source_index.py toy.md -o work/index.json
python3 scripts/notes.py find work/index.json "within"
python3 scripts/notes.py check work/index.json out/notes.json \
  --report work/check.json \
  --markdown out/notes.md \
  --tsv out/notes.tsv
python3 scripts/notes.py ask work/index.json out/notes.json "How many calibrated sensors stayed within 2 mV?" --kind finding
python3 scripts/case_output.py --case case.json --result out/result.json --map work/fields.json
python3 scripts/check_case.py case.json out/result.json
```

## 四、示意输出（`out/notes.json` 与 `out/notes.md`）

> 以下 `anchor` 前缀 `<hash12>` 在实际运行时由 `toy.md` 的 SHA-256 前 12 位动态生成；初筛总数 `8`（锚点 `<hash12>-0001`）与最终测试分母 `6`（`<hash12>-0001` / `<hash12>-0002`）分别建卡引用，避免混用分析样本集。

### `out/notes.json` 片段（示意输出）
```json
{
  "case_id": "demo",
  "title": "Sensor note",
  "lang": "zh",
  "overview": "说明通过校准的传感器在响应测试中稳定在 2 mV 以内的比例及筛选边界。",
  "reader_questions": [
    {"question": "How many calibrated sensors stayed within 2 mV?", "notes": ["R1"]}
  ],
  "notes": [
    {
      "id": "O1",
      "section": ["Observation"],
      "kind": "data",
      "status": "inference",
      "claim": "初筛共 8 个传感器，其中 6 个通过校准。",
      "conditions": "筛选与校准阶段全部样品",
      "boundary": "原文以英文数词 Eight / Six 记录样本数（对应阿拉伯数字 8 与 6），无额外推算。",
      "evidence": [
        {"anchor": "<hash12>-0001", "quote": "Eight sensors were screened. Six sensors passed calibration."}
      ],
      "tags": ["screening", "calibration"]
    },
    {
      "id": "R1",
      "section": ["Response"],
      "kind": "finding",
      "status": "supported",
      "claim": "通过校准的传感器（five of six）在响应测试中保持在 2 mV 以内。",
      "conditions": "只包含通过校准的传感器（Six sensors passed calibration）",
      "evidence": [
        {"anchor": "<hash12>-0001", "quote": "Six sensors passed calibration."},
        {"anchor": "<hash12>-0002", "quote": "Five of six calibrated sensors stayed within 2 mV."}
      ],
      "measurements": [
        {
          "value": "Five",
          "unit": "sensors",
          "population": "calibrated sensors within 2 mV",
          "value_anchor": "<hash12>-0002",
          "denominator": "Six",
          "denominator_anchor": "<hash12>-0001"
        }
      ],
      "tags": ["calibration", "2 mV"]
    }
  ],
  "links": [
    {
      "from": "R1",
      "to": "O1",
      "relation": "depends_on",
      "reason": "R1 的分母 6 来自 O1 中通过校准的传感器子集，而非初筛的 8 个样品。"
    }
  ]
}
```

### `out/notes.md` 渲染片段（示意输出）
```markdown
**R1 · finding · supported**  
通过校准的传感器（five of six）在响应测试中保持在 2 mV 以内。

conditions: 只包含通过校准的传感器（Six sensors passed calibration）

- Five sensors (calibrated sensors within 2 mV) [<hash12>-0002](#passage-2)
  - denominator: Six [<hash12>-0001](#passage-1)

> Five of six calibrated sensors stayed within 2 mV.
> toy.md · lines 7-7 · <hash12>-0002
```
