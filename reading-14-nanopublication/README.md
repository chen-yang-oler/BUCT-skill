# 阅读 14｜Nanopublication（`atomic-paper-assertions`）

> 从科研论文中拆分出可独立判定真伪的原子科学断言，绑定最短充分证据与精确原文选择子，并支持按 Nanopublication 四图结构（`head` / `assertion` / `provenance` / `publication-info`）与 `output_contract` 交付机器可读结果，实现**拆得细、对得上、追得回、读得懂**。

---

## 一、目录与组件说明

| 路径 | 用途与说明 |
|---|---|
| [SKILL.md](SKILL.md) | 技能本体：任务解析、原子断言四步提取规范、Nanopublication 图划分、五类锚点选择子及样例 |
| [workflow.md](workflow.md) | 操作速查：`check_assertions.py` 调用命令、`assertions.json` 账本模板及常见错误码排查 |
| `scripts/check_assertions.py` | 确定性断言账本校验器（Python 3.9+ 标准库；校验相对路径防逃逸、文件 SHA-256、五类原生选择子解析、`quote` 字面与数字边界对齐、`required_quotes` 必现及去重） |

---

## 二、运行环境与能力边界

- **依赖环境**：纯 **Python 3.9+ 标准库**（无需安装第三方依赖，完全离线执行）。
- **原生支持源格式**：JATS XML（`jats_id` / `jats_path` / `table_id + cell`）、UTF-8 Markdown/文本（`lines` 闭区间）与 JSON（RFC 6901 `json_pointer`）。
- **边界说明**：若原始输入为 PDF，须先完成逐页文本抽取并在最终产物中保留原始物理 PDF 页码与渲染页核验记录；脚本校验引文是否真实存在于对应选区，**主谓宾方向准确性、实验条件归属及是否属引述他人观点仍需结合上下文复核**。
