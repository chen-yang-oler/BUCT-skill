# 写作13｜LaTeX 写作与编译（重做实构建版）

本 Skill 面向实际科研 LaTeX 工程的任务改写、模板适配与编译排错修复。其工作流引导模型先完成可编辑源码工程，再依托安全副本构建、真实日志驱动的最小修复以及重编译闭环验证；既不将静态诊断冒充任务答案，也不在缺少 TeX 环境时虚构 PDF 产物。

## 组成

- `SKILL.md`：四条核心命令的工作流程、修复准则、交付清单与如实状态约束。
- `resources/latex_build.py`：仅依赖 Python 标准库；负责文件清点、哈希校验、安全复制、静态引用分析、真实编译、日志解析、副本重建与证据归档。
- `resources/harbor_case.py`：按赛题契约设计的 Harbor 输入清点及 `result.json` 合同收尾适配器。
- `resources/selftest_latex.py`：不依赖 TeX 的正向与负向自测套件；亦支持通过参数触发真实 TeX 正向编译验证。
- `resources/template/`、`case.example.json`、`task.example.md`：均为 **synthetic example**，仅用于演示接口格式。
- `resources/fixtures/synthetic.tex.log`：明确标注的 **synthetic bad log**，并非真实编译输出记录。

本仓库不包含正式评测案例、预制答案、对照白板或测评分数。

## 环境与可复现性

运行脚本需配备 Python 3，无需任何第三方 Python 包，且不执行自动安装。实际编译环节依赖运行环境中已就绪的 `latexmk` 或 `pdflatex`/`xelatex`/`lualatex`；传统 BibTeX 文献表需 `bibtex`，`biblatex` 流程需 `biber`。本 Skill 不自带 TeX 发行版、宏包或字体。

当环境存在 `latexmk` 时，构建器依据所选引擎传入 `-pdf`/`-xelatex`/`-lualatex`，并启用非交互模式、遇错即停（`-halt-on-error`）、`file-line-error` 与 `-recorder`，最多自动迭代五轮。若 `latexmk` 因缺少 Perl 等脚本引擎无法启动，而所请求的 TeX 引擎本身可用，构建器会保留该失败命令记录并标记为 `superseded`，随即自动回退至直接调用引擎的构建流程。直接流程首先执行一轮 TeX 引擎，再根据 `.bcf` 或 `.aux` 自动调用 `biber`/`bibtex`，之后按日志中的 `rerun` 提示最多重编四遍引擎。每条实际命令均会留存参数列表、工作目录、真实退出码、超时状态及合并控制台输出；原始引擎 `.log`、分遍日志及 `.fls`（如有生成）集中保存于 `logs/<attempt>/`，引擎、宏包与字体版本应以这些原始记录为准。

## 调用

在官方容器布局下，按 `SKILL.md` 中的四条命令依次执行。首次构建命令如下：

```bash
python3 /skills/weekly-skill/resources/latex_build.py \
  --project /input/project --main main.tex \
  --case /input/case.json --task /input/task.md \
  --outdir /app/output --engine pdflatex --attempt initial
```

模型随后直接编辑 `/app/output/source-copy` 完成写作任务并依据日志做最小修复，再调用同一构建脚本，追加 `--rebuild --attempt final`。`--rebuild` 会校验副本归属标记并保留既有编辑，不会用原始工程覆盖修改。如需多轮迭代，请改用新的 `attempt` 标识以保留每轮完整证据。注意输出目录与原工程不得相互包含；已存在的 `source-copy` 仅在具备本工具安全标记且源工程路径一致时方可使用或替换，且复制过程不跟随符号链接。

若任务指定了编译引擎则优先遵循。`--no-compile` 参数仅用于明确只需静态核查或跑通自测的场景，此时状态固定为 `skipped`；正常交付流程切勿使用该参数掩盖环境缺失问题。

## 产物与字段

典型输出目录包含以下产物：

- `source-copy/`：最终可编辑的 `.tex`、`.bib`、类/样式文件及配套资源；`main_tex` 字段指向主入口路径。
- 根目录 `<主文件名>.pdf`：仅在真实编译生成且通过 `%PDF-` 文件头签名核验后才会产出。
- `logs/initial/`、`logs/final/` 等：各轮真实命令的控制台日志、原始 TeX `.log` 以及合并后的 `build.log`。
- `attempts/<attempt>/`：对应轮次的结果快照、引用映射以及（若已生成的）PDF 副本。
- `latex-map.json`：最终副本的标签、交叉引用、文献引用、bib/bibitem 定义、环境匹配问题、源哈希差异及已知限制。
- `result.json`：真实编译状态、合同字段、来源定位、修改记录、不确定项及产物清单。
- `CHANGES.md`、`SOURCES.md`：由模型依据实际改写与材料手工填写，逐项对应任务要求与事实出处。

`compile_status` 取值为 `success`、`failed`、`skipped` 或 `unavailable`。其中 `success=true` 仅表明真实编译过程成功、最终日志无已解析 TeX 错误且已收敛，并不代表写作任务自动完成。只有当模型进一步逐项核验任务要求、交叉引用与参考文献后，方可设为 `status=complete`；若缺少工具、编译失败、未收敛或存在未填合同字段，均须如实标为 `partial`。编译失败不会阻断源码和日志交付；Harbor `finalize` 若因尚存空合同字段返回 1，同样不会删除已有产物。

静态分析支持常见 `ref`/`cite` 命令识别、重复标签排查、未解析引用/文献检测、缺失或重复 `.bib` 键检查、`bibitem` 提取以及环境配对校验。由于它并非完整 TeX 宏展开器，动态路径、条件分支及未被直接引用的文件仍可能出现不确定项，须结合最终日志人工核判。

## 最小 synthetic 示例

以下示例仅用于演示命令行接口，不代表正式案例结果；`--no-compile` 明确指定跳过编译、不生成 PDF：

```bash
python3 resources/latex_build.py \
  --project resources/template --main main.tex \
  --case resources/case.example.json --task resources/task.example.md \
  --outdir .example-output --no-compile
```

对应的 **synthetic 示意输出**如下：

```json
{"case_id":"synthetic-latex-positive","compile_status":"skipped","success":false,"pdf":null}
```

移除 `--no-compile` 后才会探测并实际调用本机 TeX 工具链；若环境中未找到可用工具，真实状态会如实记为 `unavailable`，同样不输出 PDF。

## 自测

在 Skill 根目录运行以下两条命令：

```bash
python3 resources/selftest_latex.py
python3 resources/harbor_case.py selftest
```

前者涵盖：正向 synthetic 工程的安全复制、引用映射、编辑保留与原工程字节不变校验；负向 synthetic 工程的重复标签、未解析引用/文献及环境错配校验；坏日志解析分类；未知合同字段的 `null` 披露；缺少 TeX 时的 `unavailable` 与零伪造 PDF 校验（有 TeX 时负向工程可真实编译失败）。默认模式不声称实际编译。若本机已安装 TeX 并希望额外验证真实正向 PDF 编译，可运行：

```bash
python3 resources/selftest_latex.py --with-tex
```

该模式会真实执行首次构建以及修改源码后的 `--rebuild` 流程，核查 BibTeX 执行、编译收敛、PDF 签名、编辑保留与 initial/final 日志归档。本次 MiKTeX 实测记录详见 `TEST_RESULTS.md`。

自测均在临时目录中运行，不会写回工程目录，也不会安装软件。后续维护调整后应重新运行上述两组自测，并检查 `SKILL.md` 行数、frontmatter 规范、UTF-8 文件数及体积上限。

## 限制与失败处理

当缺少文档类、宏包、字体、参考文献事实或模板说明时，严禁私自安装或凭空补造；应保留可编辑源码、真实报错日志与待人工确认项。命令超时时退出码为 `null`，不得伪填为 `0`。对于权限受限、非 UTF-8 编码源码、符号链接、动态宏定义及模板专属校验均如实披露限制。本构建器主要面向常规文章/书籍与 `bibtex`/`biber` 工作流，不保证直接适配任意自定义构建脚本、外部图形生成或复杂的 `shell-escape` 流水线；遇到此类场景时，须依据任务说明明确记录为未验证或部分完成。
