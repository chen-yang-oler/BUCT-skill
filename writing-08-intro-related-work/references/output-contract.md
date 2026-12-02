# Output Contract Checklist

## 最小可运行示例

在当前 Skill 根目录下直接运行随附的示例输入文件：

```bash
python scripts/introduction_workbench.py finalize examples/case.json examples/input.json --input-root examples --output-root demo-output
```

生成的 `introduction.md` 包含全部四个章节。在 `claim-evidence-map.json` 中，研究空白 G1 关联至比较论断 R1，贡献 K1 则对应作者稿证据；若移除 G1 的依赖项，校验审计脚本会明确提示缺失依赖错误。

## 字段和验收

- Retain `case_id` alongside every runtime `output_contract` key, and write an initial `result.json` scaffold before processing the draft.
- `deliverable` must hold complete prose covering background, related work, research gap, and contributions rather than merely a file reference or bulleted outline.
- `evidence_map` links every substantive claim to its source, locator, and concise excerpt; `change_log` records drafting and verification steps, while `preserved_facts` retains quoted source facts verbatim.
- Each research gap must carry supporting evidence, a clearly bounded scope, and explicit dependencies on comparison claims; each contribution must cite manuscript evidence and declare whether its status is completed or planned.
- Preserve editable outputs (`introduction.md`, `claim-evidence-map.json`, `comparison-matrix.tsv`, and `intro-audit.json`); any unverified claim keeps the final status at partial.
