# 阅读03：文献翻译

本仓库为玻尔产品周赛 `product-arena-01-5a9928c1`「阅读03｜文献翻译」的参赛作品，提供一个可被 Agent 调用的科研文献翻译 Skill（`literature-translation`），用于将真实科研论文转化为附带页码、段落定位、义项级术语表与量化核验报告的双语对照结果。

## 作品入口

- [`SKILL.md`](SKILL.md)：六步主工作流，涵盖范围裁剪、分批翻译、选择性严谨与结构化结果输出。
- [`USAGE.md`](USAGE.md)：完整调用步骤、输入输出说明、关键方法、适用限制与失败处置。
- [`examples/minimal-example.md`](examples/minimal-example.md)：最小输入、调用流程与示意输出（仅作接口示例，非正式案例结果）。
- [`references/`](references/)：输出契约、分段对齐、术语表、固定表达、命名实体、核验与异常处理规范。
- [`assets/`](assets/)：双语对照段模板、术语表模板与 `result.json` 骨架文件。
- [`scripts/`](scripts/)：六个仅依赖 Python 标准库的确定性校验脚本。
- [`tests/`](tests/)：最小回归测试集与夹具，用于固化关键边界修复。

## 方法概览

1. **范围裁剪**：任务指定页码或章节时只处理该范围，避免把预算浪费在范围外内容上。
2. **段落完整**：建立段号清单，合并跨页/跨栏接续段，校验原文与译文段号一一对应；inventory 侧重复段一并判错。
3. **术语稳定**：使用义项级术语表锁定译名，同形异义词按上下文分别处理；`translate` 术语空译名、非法 `retention`、列数错误等结构问题由脚本兜底。
4. **选择性严谨**：每段保留定位、原文与译文；含否定、数字、公式、引用或义项消歧的高风险段必须说明译法依据。
5. **量化核验**：自动汇总术语一致率、段落完整率、字面量保留率和关系保留率及失败明细，写入 `result.json.verification`；第六个脚本校验 `output_contract` 完备性与结果结构。

## 本地脚本校验

在作品根目录准备好 `work/terms.tsv`、`work/inventory.json` 和 `work/segments.json` 后运行：

```bash
python3 scripts/check_terms.py --terms work/terms.tsv --segments work/segments.json --json-out work/terms.report.json
python3 scripts/check_segments.py --inventory work/inventory.json --result work/segments.json --json-out work/segments.report.json
python3 scripts/check_literals.py --segments work/segments.json --json-out work/literals.report.json
python3 scripts/check_relations.py --segments work/segments.json --json-out work/relations.report.json
python3 scripts/build_verification.py --terms-report work/terms.report.json --segments-report work/segments.report.json --literals-report work/literals.report.json --relations-report work/relations.report.json --out work/verification.json
python3 scripts/check_contract.py --result result.json --case /input/case.json --json-out work/contract.report.json
```

前四个脚本分别检查术语一致（含结构预检）、段落完整（含 inventory 侧重复）、字面量保留（图表/引用/作者-年份/关系符号为硬校验，复合单位/上标为软校验）和关系保留（否定/限定/因果/让步/指代五类，软校验）；第五个脚本生成可并入 `result.json` 的 `verification` 对象；第六个脚本校验契约字段与结构。回归测试：

```bash
python3 tests/run_checks.py
```

所有脚本仅使用 Python 标准库，无需安装第三方依赖。

## 真实 PDF 验证

两篇真实科研 PDF 的范围限定本地验证记录见 [`VALIDATION.md`](VALIDATION.md)。测试覆盖双栏抽取、区间引用、多图编号、Unicode 负号、上下标恢复、作者-年份引用、复合单位、术语表结构预检及量化报告生成。该记录为本地回归证据，不代表平台正式案例结果或官方评分。

## 适用范围与限制

适用于单篇科研论文的全文或指定区间双语对照翻译。扫描件依赖 OCR 精度；公式、表格图片转写及无法判断的内容必须明确标注，不能写成确定事实。脚本内置的确定性检查面向英文源、中文目标，其他语言需切换对应线索词典与单位表。仓库示例均为接口示意，不代表平台正式案例、白板或评测成绩。
