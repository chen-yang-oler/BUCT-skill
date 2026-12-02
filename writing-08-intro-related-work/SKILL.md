---
name: evidence-led-introduction
description: "Compose a complete introduction and related work backed by source-linked claims, shared-axis comparisons, scoped research gaps, and manuscript-grounded contributions."
---

# 引言与相关工作写作

## 快速开始

建议先运行附带示例，直观查看相关工作、研究空白与稿内贡献之间的逐条对应关系，详见[最小可运行示例](references/output-contract.md#最小可运行示例)。

操作时应先核对任务合同、作者文稿与参考材料并完成初稿落盘，随后参照完整示例补齐四部分正文、证据条目、比较矩阵及依赖关联；比较维度需先从现有材料中提取，再逐项核验适用条件是否具备可比性。

```bash
python scripts/introduction_workbench.py scaffold /input/case.json
```

运行以下命令生成最终产物：

```bash
python scripts/introduction_workbench.py finalize /input/case.json /app/work/introduction.json --input-root /input --output-root /app/output
```

生成产物涵盖完整成稿 `introduction.md`、`claim-evidence-map.json`、`comparison-matrix.tsv`、`intro-audit.json`，以及符合合同规范的 `result.json`。

## 论证规则

1. 研究背景须聚焦具体的研究对象、核心任务与关键条件；相关工作应按研究问题或技术路线归类组织，并在统一比较轴上对照各工作的研究对象、前提假设、数据集、实验结果、适用条件与局限性。
2. 每一条外部实质性论断均须关联至最贴近的原始来源、精确位置与简短摘录；严禁仅凭摘要或主题相近，对数值指标、统计显著性、方法命名及适用边界作主观外推。
3. 研究空白须按照“目标场景 → 已有覆盖 → 未解决约束”的逻辑链组织，通过 `depends_on` 关联至对应比较论断，并使用 `scope` 将结论严格约束在现有文献与给定条件之内。
4. 各项贡献须逐一对应作者稿中的方法设计、数据、图表或实验结果；其关联证据须标注 `source_kind: manuscript|author_material`，贡献本身须标注 `work_status: completed|planned`，严禁将计划中的工作表述为已验证结果。
5. 四个章节均应达到可直接发表的连贯论文正文标准，避免仅以提纲替代；同时须保留比较矩阵与论断—证据对照表，便于人工核查。

详细合同约束请参阅 [references/output-contract.md](references/output-contract.md)。凡出现章节缺失、外部论断缺乏证据、研究空白未建立比较依赖或贡献缺少稿内证据等情况，均不得判定为成功。
