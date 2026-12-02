# Six-Pillar Rubric, Provenance Parameter Table & Clarification Schema (`writing-methods-experiments` V3)

## 1. Six Mandatory Reproducibility Pillars (Aligned with `audit`)

| # | Pillar Key (`audit_report.json`) | Required Content | Anti-Fabrication & Guardrail Rule |
|---|---|---|---|
| 1 | `problem_and_method` | Ordered executable steps (`Input -> Operation -> Output -> Stop Condition`) alongside objective/loss formulation | Never collapse multi-step procedures into a single vague sentence |
| 2 | `dataset_and_splits` | Dataset identity, exact version, sample counts, preprocessing order, and train/val/test split ratios with randomization rules | Never assume standard splits when unstated, and never fit scalers before splitting |
| 3 | `baselines_and_fair_budget` | Baseline names and versions together with matched compute/budget/tuning fairness disclosures | Explicitly flag unequal tuning budgets or external figures copied from papers |
| 4 | `hyperparameters_and_seeds` | `Planned` vs `Observed` parameter table with units, `file:line` provenance, random seeds, and repetition counts | Surface `planned_vs_observed_drift` and `cross_config_conflict`; mark absent seeds `[MISSING: author_confirm]` |
| 5 | `metrics_and_statistics` | Primary and secondary evaluation metrics, mean/std or CIs, and statistical significance tests | Never fabricate confidence intervals or unreported decimal metrics |
| 6 | `compute_and_environment` | Hardware specs (GPU/CPU/RAM), software/library versions, reproduction CLI commands, and concrete failure-mode boundaries | Mark missing hardware or versions `[MISSING: author_confirm]`; avoid generic *"future work"* boilerplate |

## 2. Provenance Parameter Table Template (`Planned` vs `Observed`)

| Parameter | Planned (`config`/`code`) | Observed (`log`/`metrics`) | Unit / Canonical SI | Scope | Source (`file:line`) | Status |
|---|---|---|---|---|---|---|
| `learning_rate` | `1e-4` | `3e-4` | - | Training | `config.yaml:3`, `logs/run_01.log:1` | `CONFLICT (planned_vs_observed_drift)` |
| `timeout` | `6 s` | `6000 ms` | `6 s` | Evaluation | `config.yaml:1`, `logs/run_01.log:1` | `EQUIVALENT_UNITS` |
| `random_seed` | `[MISSING: author_confirm]` | `[MISSING: author_confirm]` | - | All runs | `author_confirm` | `MISSING` |

## 3. Author Clarification Question Schema (`author_clarification_questions[]`)

```json
{
  "question_id": "Q1",
  "severity": "blocking",
  "field": "random_seed",
  "line": 24,
  "reason": "Marked [MISSING: author_confirm] in draft because value was absent from provided artifacts.",
  "source_context": "random_seed: [MISSING: author_confirm]",
  "question": "Please confirm the exact value, unit, and source provenance for 'random_seed' (line 24)."
}
```
