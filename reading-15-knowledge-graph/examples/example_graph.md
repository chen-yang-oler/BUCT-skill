# 最小调用示例（仅作输出结构示意，非正式测试结果）

假设语料目录包含 `corpus/zhang2023.txt` 与 `corpus/mou2024.txt` 两份论文全文文本：

```bash
# 阶段 1（完成抽取后）→ 输入 work/graph.json
python3 scripts/graph_validate.py work/graph.json corpus/ --vocab references/relations.csv --out work/validate.json
# 预期回显示意：nodes=14 edges=18 issue_kinds={merge_candidate:1} pass=1.0
python3 scripts/query_graph.py work/graph.json queries.json --out work/answers.json
# 预期回显示意：queries=4 answerable=4
python3 scripts/graph_export.py work/graph.json --outdir output/
# 预期回显示意：exported nodes=14 edges=18 (csv/graphml/jsonld)
python3 scripts/incremental.py work/graph.json work/new_paper.json --out work/graph_merged.json --report work/merge_report.json
# 预期回显示意：added n=6 e=9 merged=1 conflicts=0
```

`graph.json` 片段示意：

```json
{"nodes":[
  {"id":"N001","name":"ControlNet","type":"method","aliases":["control net"],
   "source_doc":"zhang2023","evidence_quote":"We present a neural network structure, ControlNet",
   "loc":{"page":1,"block":"B0005"}},
  {"id":"N002","name":"Stable Diffusion","type":"method","aliases":["SD"],
   "source_doc":"zhang2023","evidence_quote":null,"loc":{"page":1}}],
 "edges":[
  {"id":"E001","subject":"N001","predicate":"enables",
   "object":"N002","qualifier":"without retraining the base model",
   "source_doc":"zhang2023",
   "evidence_quote":"ControlNet, to control pretrained large diffusion models",
   "evidence_type":"direct","confidence":"high"}]}
```

`queries.json` 条目示意：`[{"id":"Q1","question":"ControlNet 有哪些能力？","type":"entity","param":"ControlNet"}]`
