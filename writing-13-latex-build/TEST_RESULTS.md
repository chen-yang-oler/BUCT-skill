# 写作13 实测记录

## 环境

- Windows x86_64，仅依赖 Python 标准库脚本。
- MiKTeX 25.12；实际调用 pdfTeX 4.23、BibTeX 与直接引擎回退流程（direct-engine fallback）。
- 全部测试输入均取自本 Skill 自带的 synthetic 示例，不包含任何正式案例或 Benchmark 数据。

## 命令

```bash
python resources/selftest_latex.py --with-tex --engine pdflatex
python resources/harbor_case.py selftest
```

## 实测结果

`--with-tex` 模式退出码为 0，共 **43 项检查全部通过**。除静态分析与负向用例外，测试真实执行了首次 PDF 编译、BibTeX 文献处理、后续多遍引擎重编，以及修改 `source-copy/main.tex` 后的 `--rebuild` 流程。最终产出的 PDF 具备有效 `%PDF-` 文件头签名，文献引文与交叉引用均正确解析，且完整留存 initial/final 日志。

本次测试亦验证了一个真实的 Windows 工具链适配场景：当 MiKTeX 下的 `latexmk` 因缺少 Perl 无法启动时，失败命令会被保留并标记为 `superseded`，随后自动回退调用 `pdflatex` 完成编译。同时，辅助文件与 PDF 均采用主文件替换扩展名后的规范路径（如 `main.aux`、`main.pdf`），而非错误拼接为 `main.tex.aux`、`main.tex.pdf`。

上述结果仅用于验证 synthetic 示例工程的构建流程与工具行为，不代表官方竞赛评分，亦不代表已覆盖所有外部模板、宏包或字体环境。
