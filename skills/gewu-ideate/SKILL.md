---
name: gewu-ideate
description: Stage-0 biology lock, hypothesis tournament, molecule ontology, causal DAG, collaborator modeling, and Day-0 design probe for Gewu (格物) v3.0.
---

# Gewu Ideate & Stage-0 Biology Lock (`gewu-ideate`, v3.0)

## 1. Stage-0 Biology & Assay-Physics Lock (Before Writing Code)
1. **Initialize & Probe Design**:
   ```bash
   python3 scripts/gewu_cli.py init --project-dir <proj> --project-name "Name" --domain compbio --unit-of-inference "<unit>"
   python3 scripts/gewu_cli.py probe-design --metadata data/metadata.tsv --arm-col arm --unit-col subject_id --output 00_governance/DESIGN_AUDIT.json
   ```
2. **Lock Living Biology State (`lock-stage0`)**:
   Register three mandatory domain tables into `00_governance/research_world.sqlite`:
   - `molecule_ontology`: exact signaling mode (`juxtacrine_trans`, `paracrine_trans`, `autocrine_cis`, `intracellular`, `receptor`) and assay caveats (e.g., trans membrane ligands like `EFNB2`/`DLL4` cannot be called `ligand_free` from same-cell dissociated mRNA).
   - `causal_dag`: explicit `direct_causal`, `mediator`, `confounder`, and `collider` edges so downstream models never silently overadjust mediators without a dual-track unadjusted total effect.
   - `collaborator_profile`: recurring collaborator/PI questions and anticipated follow-up assays so analyses preemptively answer the next 2 rounds.
3. **Winner's Curse Power Planning (`design-power`)**:
   Whenever small-N discovery reports `|effect_g| > 1.0`, `design-power` emits a `winners_curse_warning` and `0.6x–0.7x` shrunk prospective sample-size grids.

## 2. Literature Condensation & 6-Role Hypothesis Tournament
- Verify DOIs via `cite-check`, condense problems/insights into `research_world.sqlite` via `scripts/domain_kb.py` (`add-problem`, `add-insight`, `condense`).
- Run `register-hypothesis` (require `MECHANISTIC_OR_METHOD` + `ARTIFACT_CONFOUNDER` + `CONSERVATIVE_NULL`, checking overlap with `falsified_priors[]` and disproof simulations) -> `cluster-proximity` -> `record-debate` -> `evolve-hypothesis` -> `meta-review` -> export `00_governance/HYPOTHESIS_TOURNAMENT.tsv`.
- Lock clinical SOC covariates (e.g., ALBI/AFP/BCLC/PVTT in HCC) and single/cutpoint-free survival policy at Day 0; missing SOC caps claims to exploratory.

## 3. Anomaly-First Discovery, Platt (1964) Strong Inference & `--workflow-mode` (v3.4.0)
- **Zero-Truncation Anomaly Mining (`domain_kb.py scan-anomalies`)**: Scans 100% of rows across results TSV/CSV tables and `CLAIMS_LEDGER.tsv` into `anomaly_register` (`UNIVERSAL_NULL_OR_BASELINE_WIN`, `EXTREME_SUBJECT_OUTLIER_WITH_CONTRAST`, `CROSS_STRATUM_RANK_OR_POLARITY_REVERSAL`, `SPATIAL_UNIFORMITY_OR_SUBADDITIVE_INTERACTION`).
- **Fail-Closed Platt Strong Inference (`domain_kb.py register-platt-tree`)**: Persists `platt_inference_trees`, `platt_kill_tests`, and `frontier_routes` — rejecting any tree lacking `ARTIFACT_CONFOUNDER`, `CONSERVATIVE_NULL`, a numeric `DRYLAB_48H_KILL_TEST`, or all 3 orthogonal routes (`SAFE_FLOOR`, `FRONTIER_LEAP`, `PARADIGM_INVERSION`). Load verified 20K positive priors via `load-frontier-priors` (`UNVERIFIED_EXTERNAL_PRIOR`).
- **Exploration vs Freeze Decoupling (`--workflow-mode {freeze,exploration}`)**: Exploration runs Day-0 feasibility checks + Danqing `--deliverable-profile P5_FAST_EXPLORATION`; outputs stamp `EXPLORATION_UNSEALED` and are hard-blocked (`EXPLORATION_UNSEALED_CANNOT_SEAL`) from `freeze`, `verify-evidence-binding`, and `wenshu ship-gate`.
