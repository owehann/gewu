---
name: gewu-method-forge
description: End-to-end CompBio/ML method design, 3-tier validation ladder, leave-one-component-out ablation pruning, label-shuffle leakage gate, and anti-HARKing rebuttal workflow for Gewu (格物).
---

# Gewu Method Forge (`gewu-method-forge`)

Use this skill when designing, benchmarking, ablating, or revising computational biology and machine-learning methods under **格物 (`gewu`)**.

## 1. CompBio/ML Day-0 Method Design
1. **L0.5 Bottleneck Diagnosis (`scripts/domain_kb.py`)**:
   - Condense baseline failure modes and literature gaps into `domain_problems` and `domain_insights` in `00_governance/research_world.sqlite` before writing model code.
   - Verify cited baseline limitations via `cite-check --dois-file`.
2. **Split-Unit & Leakage Lock (`00_governance/DAY0_CONTRACT.md`)**:
   - Declare `# UNIT_OF_INFERENCE: donor_or_patient_or_slide` in every training/evaluation script.
   - **Strictly ban** cell-, spot-, pixel-, or ROI-level random train/test splits when multiple observations belong to the same donor, patient, or slide (`audit-code --strict` catches pre-split leakage & pseudoreplication).
   - Fit all scalers, PCA/HVG selectors, batch-harmonizers, and target encoders **strictly inside training folds**.
3. **Matched Hyperparameter Tuning Budget**:
   - Register identical search-space cardinality, optimization budget (max trials / wall-time), CV fold indices, and early-stopping criteria across all baseline and proposed methods before benchmarking.

## 2. Three-Tier CompBio Method Validation Ladder
- **Tier 1 — Controlled Simulation (`# SIMULATION_ONLY:`)**:
  - Planted ground-truth signal across varying effect sizes, sparsity, and batch shifts, paired with an explicit negative-control null simulation (zero planted signal).
- **Tier 2 — Multi-Cohort Real Biological Benchmarks**:
  - Donor/slide-grouped cross-validation (`donor_or_patient_or_slide`) plus cross-platform and cross-center out-of-distribution (OOD) cohorts registered via `world-register-cohort` (`DISCOVERY`, `VALIDATION_LOCKED`, `SPECIFICITY_CONTROL`).
- **Tier 3 — Orthogonal Rediscovery & Scaling Profiling**:
  - Independent orthogonal biological rediscovery (unseen markers, perturbation/spatial concordance) plus scaling benchmarks across `10k -> 100k -> 1M` cells/spots recording wall-time (`runtime_sec`) and peak RSS/VRAM (`memory_mb`).
  - Detailed tier thresholds and schemas: [references/compbio_ml_benchmark_gates.md](references/compbio_ml_benchmark_gates.md).

## 3. Iterative Component Ablation & Pruning (`PRUNE_COMPONENT`)
Run leave-one-component-out ablation on the locked validation split and audit via `verify-recompute`:
```bash
python3 scripts/gewu_cli.py verify-recompute \
  --raw-data results/cohort_eval.tsv --group-col arm --control-level ctrl --treated-level trt \
  --value-col score --unit-col donor_id \
  --ablation-table results/ablation.tsv --ablation-min-delta 0.005 --strict-ablation
```
- `contribution < 0` -> `NEGATIVE_CONTRIBUTION` (`HIGH`; removing component improves metric).
- `0 <= contribution < min_delta` -> `PRUNE_COMPONENT` (`WARNING`, or `HIGH` under `--strict-ablation`).
- Prune dead-weight or harmful modules before locking final architecture.

## 4. Label-Shuffle Permutation Null Gate (`LABEL_SHUFFLE_LEAKAGE`)
Before claiming any performance gain, re-run the complete pipeline (preprocessing + feature selection + training + scoring) on permuted outcome labels across multiple seeds and audit:
```bash
python3 scripts/gewu_cli.py verify-recompute \
  --raw-data results/cohort_eval.tsv --group-col arm --control-level ctrl --treated-level trt \
  --value-col score --unit-col donor_id \
  --label-shuffle-metrics results/label_shuffle.json --shuffle-max-auroc 0.58 --shuffle-max-abs-r 0.15
```
- Any run exceeding `AUROC > 0.58`, `|r| > 0.15` (`pearson_r`, `spearman_r`, `r2`), or `AUPRC - baseline > 0.15` raises `CRITICAL` `LABEL_SHUFFLE_LEAKAGE` (`REJECTED`).

## 5. Method–Code Alignment, Packaging & Rebuttal Loop
- **Manuscript Method–Code Alignment**: Before manuscript export, run `python3 scripts/gewu_cli.py audit-lineage --scripts-dir scripts/ --manuscript manuscript.md` to enforce ScientistTwo-style `Method–Code Alignment` and hyperparameter drift checks (`MANUSCRIPT_METHOD_CODE_DISCONNECT`, `HYPERPARAM_PROSE_CODE_DRIFT`).
- Enforce deterministic RNG seeds, pinned dependencies (`pyproject.toml`/lockfile), zero-hardcoded-path entrypoints, and clean `audit-privacy`.
- **Rebuttal Ticket Loop (Contract E)**: Ingest `REBUTTAL_EXPERIMENT_REQUIRED` tickets (with optional `rebuttal_spec`) into `research_world.sqlite`, tag claims with `post_hoc_rebuttal: true` + `rebuttal_ticket_id`, and disclose post-hoc rebuttal analyses (`verify-evidence-binding` rejects disguised `"preregistered"` / `"Day-0 primary"` claims as `CRITICAL` `POST_HOC_DISGUISED_AS_PREREGISTERED`).
