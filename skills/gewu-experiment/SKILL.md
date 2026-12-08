---
name: gewu-experiment
description: Dual-track L1-L3 execution engine for Gewu (格物). Separates staged, SHA-256 frozen mainline pipelines (Track A) from fixed-budget exploratory hill-climbing with byte-exact auto-rollback (Track B).
---

# Gewu Dual-Track Experiment Engine (`gewu-experiment`)

Never mix stabilized primary analysis with speculative tuning in the same directory or commit stream.

## Track A: Mainline Pipeline (`results/` & `results_shadow/`)
1. **Three-Stage Construction**:
   - *Stage 1 (Plan)*: Specify inputs, outputs, statistical unit (`# UNIT_OF_INFERENCE:`), and failure conditions in `00_governance/WORK_PACKAGES.tsv`.
   - *Stage 2 (Interface Contract)*: Lock column schemas, dimensional/normalization units, and `1 Primary + 1 Orthogonal` methodology with **non-circular benchmark criteria** (never rank or select methods using metrics derived from the target composite score or post-hoc labels).
   - *Stage 3 (Implementation)*: Write self-contained scripts and verify via `audit-code --strict --r-parser auto` + `audit-tables` (`STATIC-CLEAN`), plus clean-room `verify-recompute` (differential recomputation, MNAR attrition, multiverse LOO robustness, and for CompBio/ML methods under `gewu-method-forge`: `--ablation-table` `PRUNE_COMPONENT` pruning and `--label-shuffle-metrics` `LABEL_SHUFFLE_LEAKAGE` sanity checks).
2. **Multi-Phase R/Python/GPU Cache Idempotency & `Tool_Status` Re-Sync**:
   - **Cross-Phase Cache Safety**: Never delete cross-phase shared intermediates (e.g., serialized CV fold indices, frozen model/embedding caches, harmonized manifests) inside per-stage epilogue cleanup routines; make every phase idempotent on re-entry.
   - **Post-Run `Tool_Status` Re-Sync**: After batch execution, re-sync `Tool_Status` reference tables from actual on-disk artifacts so `EXECUTED` vs `NOT_RUN` / `NOT_EVALUABLE` accurately matches executed libraries, and enforce **single-release homogeneity** (one canonical output tree; archive or register retired IDs in `superseded_identifiers[]`).
3. **Cryptographic Foundation Freeze**:
   ```bash
   python3 scripts/gewu_cli.py freeze \
     --mode create \
     --manifest 00_governance/FROZEN_MANIFEST.tsv \
     --paths results/L1_foundation data/reference_manifest.tsv
   ```
   Verify integrity at the start of every session with `--mode verify`.
4. **Shadow-Diff Change Control**:
   - Re-run candidate foundation fixes into `results_shadow/`, never overwriting `results/`.
   - Run `shadow-diff` against the frozen table:
     - If `decision == "PROMOTE_SKIP_DOWNSTREAM"` (`max_rel_drift <= 0.05`, zero sign flips, complete key parity), promote with investigator sign-off without cascading reruns.
     - Otherwise, batch all pending foundation edits and execute downstream `L2–L3` updates at most once.

## Track B: Quarantined Exploratory Sandbox (`exploratory/`)
1. Confine feature engineering, hyperparameter tuning, and prototype algorithms strictly under `exploratory/`.
2. Execute bounded iterations via `sandbox-step`:
   ```bash
   python3 scripts/gewu_cli.py sandbox-step \
     --project-dir /path/to/project \
     --target-files exploratory/train_candidate.py \
     --cmd "python3 exploratory/train_candidate.py --out exploratory/metrics.json" \
     --metric-file exploratory/metrics.json \
     --metric-key val_auc \
     --direction maximize \
     --baseline-val 0.812 \
     --min-delta 0.005 \
     --timeout 300 \
     --hypothesis "Test L2-regularized interaction terms"
   ```
3. **Non-Git Deterministic SHA-256 Rollback & Forking-Paths Accounting**:
   - `sandbox-step` detects Git vs non-Git workspaces (`git_detected`) and writes byte-exact snapshots + SHA-256 checksums into `exploratory/.snapshots/SNAPSHOT_MANIFEST.json`. Non-improving or failing runs restore target bytes and assert post-rollback SHA-256 equality (`rollback_verified_sha256`, `restore_mode: non_git_sha256_snapshot_restore`).
   - Every `KEEP` and `REVERTED` iteration is appended to `00_governance/RESEARCH_WIKI.md` **and** logged into the `exploratory_trials` table of `00_governance/research_world.sqlite` (`world_db_trial_logged: true`), so downstream `export-evidence-pack` truthfully surfaces total `exploratory_trials_count` (Garden-of-Forking-Paths disclosure).
4. Exploratory findings cannot enter `00_governance/CLAIMS_LEDGER.tsv` until promoted into Track A and validated on independent/held-out units.
