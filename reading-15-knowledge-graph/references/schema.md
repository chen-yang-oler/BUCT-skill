# 图谱 Schema（`graph_validate.py` 的核心判定依据）

## 节点类型（受控枚举）

`researcher` / `method` / `material` / `task` / `dataset` / `metric` / `conclusion` / `concept` / `tool` / `institution`

约束规则：
- 实体须在其 `source_doc` 文本中真实出现（`name` 或任一 `alias` 经规范化后命中原文），以防止模型仅凭常识自行补全；
- 同一实体的别名、缩写与全称统一放入 `aliases` 列表；单纯大小写或连字符差异不拆分新节点；
- 同名指代不同物理对象时（如两位“Zhang”），须保持两个独立节点，通过 `institution` 或论文语境加以区分，并填写 `disambiguation_note`。

## 边（关系定义）

- `predicate` 必须取自 `references/relations.csv` 规定的受控词表；
- `direction`：`subject → object` 的方向必须忠实于原文陈述（例如 `A outperforms B` 不可颠倒为反向）；
- `qualifier`：补充成立条件、数据集、基线方法或预算限制；属于 `indirect` 类型的边须同时写出推断依据（`confidence_basis`）；
- `evidence_quote`：保留逐字摘录的原文片段，校验脚本将回查 `source_doc` 全文，非逐字匹配即判定违例。

## 证据强度分级

`direct` 表示原文直接陈述；`indirect` 表示由图表数值或多处信息拼合得出（要求 `confidence ≤ medium`）。

**仅在同一句共现但缺乏明确语义关系的实体对严禁建边。**

## 冲突处置原则

当同一对 `(subject, predicate)` 在不同文献中指向不同 `object` 时，应保持**双边留存 + 标注 `conflict` + 不作裁决**，并将冲突详情记录到冲突清单。

## 增量更新规范

- 既有节点的 `id` 保持永久不变；新导入节点发生 `id` 冲突时由脚本自动重编；
- 实体对齐以规范化名称（`name`/`alias`）一致为依据，全部合并操作均须写入 `merge` 审计记录；
- 具体执行逻辑详见 `scripts/incremental.py`。
