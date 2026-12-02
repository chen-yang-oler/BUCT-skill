---
name: weekly-skill
description: 针对真实 LaTeX 工程执行任务改写与模板适配、安全副本编译、基于编译日志的最小修复与多遍重编，交付可继续编辑源码、实编 PDF 与日志、引用及参考文献核验、来源映射与变更记录；缺少 TeX 环境时如实降级。
---

# 写作13｜LaTeX 写作与编译

## 目标与优先级

先读取 `/input/case.json`、`/input/task.md` 及实际输入材料，并在 `/app/output` 交付**已完成任务的完整工程**，切忌仅输出诊断报告。执行优先级依次为：任务要求与科学事实 > 完整可编辑源码 > 真实编译与排错修复 > 引用、参考文献与收敛核验 > 结构化证据。严禁修改 `/input`，严禁私自安装依赖，严禁将示例当作正式案例答案。

## 正常流程（四条命令）

1. 清点真实输入与输出契约：

   ```bash
   python3 /skills/weekly-skill/resources/harbor_case.py inspect --case /input/case.json --task /input/task.md --out /app/work/context.json
   ```

   通读 `task.md`、`context.json` 与实际工程文件。若任务明确指定主文件则直接采用，否则查找包含 `\documentclass` 的入口文件并结合 `\input`/`\include` 引入关系确定根目录，切忌仅凭文件名猜测正文内容；同时记录所用模板、编译引擎、字体、参考文献方式及交付约束。

2. 建立安全副本并执行首次真实构建（按实际路径替换工程与主文件）：

   ```bash
   python3 /skills/weekly-skill/resources/latex_build.py --project /input/project --main main.tex --case /input/case.json --task /input/task.md --outdir /app/output --engine pdflatex --attempt initial
   ```

   若任务或模板指定了编译引擎则优先遵循；涉及中文、`ctex` 或 `fontspec` 时通常选用 `xelatex`，切勿为绕过报错擅自更换模板。构建器会先安全复制并校验源文件哈希，再仅针对 `/app/output/source-copy` 执行编译；默认优先调用 `latexmk`，否则依次执行指定引擎、所需的 `biber`/`bibtex` 以及至多四遍引擎重编。若 `latexmk` 因缺少 Perl 等脚本引擎而无法启动，则保留该失败记录并标记为 `superseded`，并在目标引擎可用时自动回退为直接调用引擎构建。即便编译失败，也会完整保留源码与日志，以便继续排错修复。

3. **直接编辑 `source-copy` 完成任务修改与报错修复，随后重建现有副本：**

   ```bash
   python3 /skills/weekly-skill/resources/latex_build.py --project /input/project --main main.tex --case /input/case.json --task /input/task.md --outdir /app/output --engine pdflatex --rebuild --attempt final
   ```

   `--rebuild` 参数不会重新覆盖已做出的源码修改。如仍需继续修复，请直接再次编辑副本并以 `repair2` 等新的 `attempt` 名称执行重建，切勿重新运行初始复制以免丢失改动。每次重建后均须对照真实的最终日志核验，不可只看命令退出码。

4. 补全结果字段与说明后，绑定全部实际交付产物：

   ```bash
   python3 /skills/weekly-skill/resources/harbor_case.py finalize --case /input/case.json --task /input/task.md --output-dir /app/output
   ```

   若 `finalize` 因尚有未填合同字段返回 1，已生成产物仍会完整保留；补全对应字段后重新执行即可，切忌伪造字段值或删减已有证据。

## 在首次与最终构建之间必须做的工作

- 首先逐项落实任务要求的写作、改写、公式、表格、模板必填项、双语或结构化修改；诊断结果不能替代交付产物。注意保持工程目录结构、可维护宏定义以及必需的 `.bib`/类/样式/图片等资源。
- 仔细阅读 `result.json` 中的 `errors`、`warnings`、`static_issues` 与 `artifacts.analysis_log`，优先从最早根因及后续独立报错入手；打开日志指向的实际源文件及上下文，实施最小且保持原意的修复后立即重编译验证。
- **未定义命令**：核查命令拼写、参数形式与宏包加载情况，不私造空宏来掩盖报错。**缺文件**：核对相对路径与已有输入材料；若缺失文档类、宏包或字体，严禁自行安装，应保留原始日志并标注环境限制。
- **数学公式、括号与环境**：修复真实的定界符、括号配对和表格列对齐问题，严禁改变原有符号含义、实验数值或编号意图；处理宽表时不可靠缩放或裁切掩盖溢出错误。
- **引用与文献**：存在重复 `\label` 时须连同全部对应引用一并修改；缺失引文仅可使用输入材料中已有的条目或明确标注缺口，严禁编造文献。仔细核对 `.aux`/`.bbl`、最终日志中的 `undefined`/`rerun` 提示以及静态映射结果；多遍编译后仍未收敛须如实标记 `partial`。
- 若报错属于级联效应，应先修复根因再重新编译，避免逐条盲目修改。脚本给出的建议仅作候选参考，由模型负责实际编辑判断；任何脚本运行失败都不能成为不交付可编辑源码的理由。

## 完整交付与真实状态

务必保留 `source-copy/`（完整可编辑工程）、`latex-map.json`、`result.json`、`attempts/` 及真实 `logs/`。同时编写 `/app/output/CHANGES.md` 与 `/app/output/SOURCES.md`，逐项对应任务要求，列明原文件行号或页码、修改后文件行号、事实与数值出处、`.bib` 引用键、人工确认项及未覆盖约束；严禁新增材料之外的事实。

最终重建完成后同步更新 `result.json`，保留构建器原始证据，并确保满足以下条件：

- 为每项原始 `output_contract` 字段填入可靠取值或真实产物的相对路径；已填入字段须从 `unpopulated_contract_fields` 中移除，无法确定的字段保留 `null` 并说明原因。
- `sources` 记录事实来源定位，`changes` 记录实质性修改及哈希变更，`uncertainty` 记录材料缺口、冲突、环境限制与待决问题。
- 仅当所有任务要求均已逐项完成、最终真实编译命令成功、PDF 文件头签名有效、无最终 TeX 报错、引用与参考文献均无未决项且编译已收敛时，方可设置 `status="complete"`、`task_complete=true`、`verification.task_requirements_reviewed=true`；否则一律设为 `partial` 并指明缺失项。
- `success` 仅反映真实构建核验状态，严禁手动篡改为 `true`。只有在找到 TeX 工具且完成实际编译后，才可交付根目录 PDF；缺少 TeX 时须标为 `compile_status="unavailable"`、`success=false`、`pdf=null`。显式传入 `--no-compile` 时状态只能为 `skipped`。严禁伪造 PDF、编译日志、工具版本或虚假编译成功记录。

## 边界

静态检查并非完整的 TeX 宏展开器，动态标签、条件编译分支以及未被直接引用的文件可能需要人工核判。最终交付结论须结合实编日志、来源映射与任务原文共同确定。`resources/template`、示例元数据及 `fixtures/synthetic.tex.log` 均属 **synthetic** 示例资源，仅用于接口演示与自测。
