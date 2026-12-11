---
name: gewu-tribunal
description: Cross-model adversarial review and deterministic forensic certification (audit-code, audit-tables, audit-verdict) for Gewu (格物). Eliminates self-confirmation bias and bare PASS verdicts.
---

# Gewu Adversarial Tribunal (`gewu-tribunal`)

An agent that writes analytical code or drafts claims must never unilaterally certify its own output (`author != reviewer`).

## Mandatory 4-Step Verification Funnel

1. **Dual-Language Python + R AST Forensics (`audit-code`)**:
   ```bash
   python3 scripts/gewu_cli.py audit-code \
     --target-dir /path/to/pipeline \
     --strict \
     --r-parser auto \
     --design-audit 00_governance/DESIGN_AUDIT.json \
     --output 00_governance/audit_code.json
   ```
   Uses native R `getParseData()`, optional `tree-sitter-r` CST (`--r-parser auto|rscript|tree-sitter|fallback`), and pure-Python balanced fallback. Enforces `0 CRITICAL` across Python Rules 1–18 (incl. `ML_PREPROCESSING_LEAKAGE`, `SILENT_COLUMN_ZERO_FALLBACK`, `NAN_TO_ZERO_MEAN_DILUTION`, `FLOAT32_PSEUDOBULK_ACCUMULATOR`, plotting AST forensics `HARDCODED_PLOT_STAT_ARRAY`, `RELAXED_PVAL_SIGNIFICANCE_COLORING`, `SILENT_BOXPLOT_FLIER_CLIPPING`, `MIXED_INCOMPATIBLE_STAT_AXIS`, plus `CROSS_FUNCTION_PRE_SPLIT_LEAKAGE` and `IMMORTAL_TIME_SURVIVAL_BIAS`) AND R bio-statistical/plotting rules (`R_CONFOUNDED_BATCH_CORRECTION`, `R_CELL_LEVEL_PSEUDOREPLICATION`, `R_PRE_SPLIT_LEAKAGE`, `R_UNADJUSTED_MULTIPLE_TESTING`, `R_UNPREREGISTERED_SAMPLE_EXCLUSION`, `ONE_SIDED_PVAL_COMBINATION_BUG`, `RANK_SCORER_SUBSET_BACKGROUND_TRAP`), while blocking ephemeral `/tmp` targets (`EPHEMERAL_TMP_AUDIT_ESCAPE`) and partial scopes (`PARTIAL_SCOPE_AUDIT_BYPASS`).

2. **Output Table, Differential Recompute, Canvas-Vector & Transcript Forensics (`audit-tables`, `verify-recompute`, `audit-endpoint-drift`, `audit-transcript`)**:
   - `audit-tables` catches empty outputs, `NaN`/`Inf` corruption, constant metric columns (`ZERO_VARIANCE_METRIC`), `EMPTY_STRATUM_P1_DILUTION`, `VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE` (`1/K` collapse), `HOST_FLOOR_EXCEEDS_NONHOST_DELTA`, `SELF_CENTERED_CEILING_COLLAPSE`, `ORPHAN_FRANKEN_TABLE` (via `--scripts-dir` / governed auto-discovery), `MISSING_MULTIPLE_TESTING_FDR_COLUMN` / `INVALID_FDR_BELOW_RAW_P`, and `SELF_POOLED_DISCOVERY_IN_META`.
   - `verify-recompute` runs clean-room differential recomputation, MNAR attrition checks (`SILENT_MNAR_ATTRITION`), multiverse LOO robustness (`--cross-lang-r`), and auto-confounder stress testing (`--unit-table`, `--confounder-cols`, `--outcome-col`).
   - `verify-evidence-binding` enforces `UNBOUND_RAW_STATISTIC`, `UNDISCLOSED_CONFOUNDER_FRAGILITY`, `audit_canvas_manifest_vectors` (`PLOT_STAT_BAIT_AND_SWITCH`, `SILENT_OUTLIER_CLIPPING`), `--deck-dirs` mandatory null parity, and kernel `ANTIGRAVITY_CONVERSATION_ID` isolation before minting `gewu.release_seal.v2.0` (`--emit-release-seal`).
   - `audit-endpoint-drift` compares `DAY0_CONTRACT.md` vs `CLAIMS_LEDGER.tsv` (+ `DECISIONS.md`) to catch unregistered `EXPLORATORY_POST_HOC` endpoints.
   - `audit-transcript` (`--format antigravity|generic-jsonl`) catches `COSPLAY_TRIBUNAL_VIOLATION`, `POST_HOC_DAY0_BACKFILL`, and `/tmp` staging leaks.
   - `run-calibration --vault-dir <EXT_DIR>` validates unseen external vaults (`CALIBRATION-VERIFIED`), while in-repo smoke checks emit at most `SMOKE-TEST-CLEAN`.
   - For the detailed post-run empirical/AST audit checklist and calibrated false-positive exemptions, read [references/empirical_postrun_checklist.md](references/empirical_postrun_checklist.md).

3. **Independent Adversarial Critique**:
   - Invoke an isolated subagent (`gewu-prosecutor` or `steward-inquisitor`) with zero shared authoring history.
   - Require explicit sections: `## Fatal Flaws`, `## Verification Evidence`, and `## Verdict` citing exact disk paths (`file:line`) and `CLAIM:<ID>` identifiers.
   - Forbid ungrounded bare `"PASS"` verdicts; assign explicit tiered states (`STATIC-CLEAN`, `TABLES-CLEAN`, `PROVENANCE-INTACT`, `ADMISSIBLE`, `CLAIMS-VERIFIED`, `SMOKE-TEST-CLEAN` / `CALIBRATION-VERIFIED`, or `REJECTED`). Reserve `SCIENTIFIC-PASS` strictly for human investigators.

4. **Verdict Disk-Grounding Gate (`audit-verdict`)**:
   ```bash
   python3 scripts/gewu_cli.py audit-verdict \
     --verdict 00_governance/review_verdict.md \
     --roots /path/to/project \
     --ledger 00_governance/CLAIMS_LEDGER.tsv \
     --enforce-runtime-isolation \
     --output 00_governance/audit_verdict.json
   ```
   Any missing file path, nonexistent claim ID, missing required section, or bare `"PASS"` yields `INADMISSIBLE` (`exit 1`).
