# CompBio & ML Benchmark Gates Reference (`gewu-method-forge`)

Detailed schemas, statistical invariants, and acceptance thresholds for computational biology and ML method development under **格物 (`gewu`)**.

---

## 1. Day-0 Split-Unit & Tuning Parity Contract
- **Experimental Unit Declaration**: Every analytical and ML script must declare `# UNIT_OF_INFERENCE: donor_or_patient_or_slide` (or study-specific biological unit, e.g., `mouse`, `patient`, `slide`).
- **Banned Leakage Patterns**:
  1. Splitting cells/spots from the same donor/slide across train and validation/test folds (`GroupKFold` / `StratifiedGroupKFold` by donor/slide is mandatory).
  2. Computing global HVGs, z-score normalization, PCA, Harmony/scVI integration, or target-guided feature selection before fold splitting (`ML_PREPROCESSING_LEAKAGE`).
  3. Asymmetric hyperparameter tuning: proposed models receiving 100+ Bayesian trials while baseline methods run with default parameters. Record identical trial budgets, grid sizes, and early-stopping criteria in `00_governance/DESIGN_AUDIT.json`.

---

## 2. Three-Tier Validation Ladder Specifications

| Tier | Scope | Required Controls | Exit Gate |
| :--- | :--- | :--- | :--- |
| **Tier 1: Controlled Simulation** | Planted synthetic ground truth (`# SIMULATION_ONLY:`) | Positive effect gradient + negative-control zero-signal null | Recovers planted truth monotonically; null run shows zero false-positive inflation |
| **Tier 2: Multi-Cohort Real Benchmarks** | Multiple real cohorts (`world-register-cohort`) | Donor-grouped CV + unseen cross-platform & cross-center OOD | Consistent direction across cohorts; OOD beats matched-budget baselines without fold leakage |
| **Tier 3: Orthogonal Rediscovery & Scaling** | Unseen biological ground truth + compute profiling | Independent assay/marker rediscovery + `10k -> 100k -> 1M` cells/spots scaling table | Orthogonal concordance preserved; `runtime_sec` & peak `memory_mb` (RSS/VRAM) bounded and logged |

---

## 3. Ablation Table Schema (`--ablation-table`)
Accepted formats: CSV or TSV (`.csv`, `.tsv`, `.txt`, optionally `.gz`).

| Column | Required | Description |
| :--- | :--- | :--- |
| `variant` | Yes | Model identifier (e.g., `full`, `no_spatial_prior`, `no_attention`) |
| `component_removed` | Yes | Removed module name (`none` or empty for full model) |
| `metric_value` | Yes | Locked validation-split metric (e.g., AUROC, Pearson r, RMSE) |
| `is_full_model` | Optional | Boolean (`true`/`1`/`yes`) marking reference full architecture |
| `runtime_sec` | Optional | Wall-clock runtime in seconds (for Tier 3 scaling/efficiency checks) |
| `memory_mb` | Optional | Peak RSS/VRAM in megabytes |

### Decision Rules (`evaluate_ablation_table`)
- Let `contribution = full_metric - ablated_metric` (`--ablation-direction maximize`) or `ablated_metric - full_metric` (`minimize`).
- `contribution < 0`: **`NEGATIVE_CONTRIBUTION`** (`HIGH`) — removing the module improves validation performance; add to `prune_candidates`.
- `0 <= contribution < min_delta` (default `0.005`): **`PRUNE_COMPONENT`** (`WARNING`, or `HIGH` if `--strict-ablation`) — module provides negligible gain; add to `prune_candidates` and simplify architecture.

---

## 4. Label-Shuffle Null Schema (`--label-shuffle-metrics`)
Accepted formats: CSV, TSV, or JSON (list of run objects or `{"runs": [...]}`).

| Field | Required | Description |
| :--- | :--- | :--- |
| `metric_type` | Yes | One of `auroc`, `auprc`, `pearson_r`, `spearman_r`, `r2` |
| `observed_null_value` | Yes | Metric observed when outcome labels are randomly permuted prior to pipeline execution |
| `seed` | Optional | Permutation RNG seed |
| `baseline_random` / `baseline_prevalence` | Optional | Positive-class prevalence / theoretical chance baseline (required for `auprc` excess check) |

### Leakage Gates (`evaluate_label_shuffle_null`)
- `auroc`: flag **`LABEL_SHUFFLE_LEAKAGE`** (`CRITICAL`) if `observed_null_value > max_auroc` (default `0.58`).
- `pearson_r`, `spearman_r`, `r2`: flag **`LABEL_SHUFFLE_LEAKAGE`** (`CRITICAL`) if `abs(observed_null_value) > max_abs_r` (default `0.15`).
- `auprc`: when `baseline_random` or `baseline_prevalence` is provided, flag **`LABEL_SHUFFLE_LEAKAGE`** (`CRITICAL`) if `(observed_null_value - baseline) > max_abs_r`.

---

## 5. Rebuttal Loop & Anti-HARKing Contract (`REBUTTAL_EXPERIMENT_REQUIRED`)
1. Reviewer/Steward issues a Contract E `suite.defect_ticket.v1.1` ticket with:
   - `"category": "REBUTTAL_EXPERIMENT_REQUIRED"`
   - Optional `"rebuttal_spec": {"question": "...", "required_cohort": "...", "unit_of_inference": "..."}`
2. Ticket is validated via `export-evidence-pack --defect-tickets ...` / `verify-evidence-binding --defect-tickets ...` and persisted in `research_world.sqlite` (`defect_tickets` table).
3. Any new claim produced in response to the rebuttal MUST carry in `claim_meta_json` / `evidence_bundle.json`:
   - `"post_hoc_rebuttal": true`
   - `"rebuttal_ticket_id": "<TKT-ID>"`
4. Downstream prose referencing `{{CLAIM:<ID>}}` (or its resolved value/section) must describe it transparently as a post-hoc rebuttal or sensitivity analysis. Claiming `"preregistered"`, `"pre-registered"`, or `"Day-0 primary"` in a non-negated sentence triggers **`CRITICAL` `POST_HOC_DISGUISED_AS_PREREGISTERED`** (`OVERCLAIM`) in `verify-evidence-binding`.
