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
   Uses native R `getParseData()`, optional `tree-sitter-r` CST (`--r-parser auto|rscript|tree-sitter|fallback`), and pure-Python balanced fallback. Enforces `0 CRITICAL` across Python Rules 1–14 (incl. `ML_PREPROCESSING_LEAKAGE`, `SILENT_COLUMN_ZERO_FALLBACK`, `NAN_TO_ZERO_MEAN_DILUTION`, `FLOAT32_PSEUDOBULK_ACCUMULATOR`) AND R bio-statistical rules (`R_CONFOUNDED_BATCH_CORRECTION`, `R_CELL_LEVEL_PSEUDOREPLICATION`, `R_PRE_SPLIT_LEAKAGE`, `R_UNADJUSTED_MULTIPLE_TESTING`, `R_UNPREREGISTERED_SAMPLE_EXCLUSION`, `ONE_SIDED_PVAL_COMBINATION_BUG`, `RANK_SCORER_SUBSET_BACKGROUND_TRAP`), with calibrated false-positive exemptions (BT.601/BT.709 luma, runtime infra defaults, negation guards, interval constants).

2. **Output Table, Differential Recompute & Transcript Forensics (`audit-tables`, `verify-recompute`, `audit-endpoint-drift`, `audit-transcript`)**:
   - `audit-tables` catches empty outputs, `NaN`/`Inf` corruption, constant metric columns, `EMPTY_STRATUM_P1_DILUTION`, `VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE` (`1/K` collapse), `HOST_FLOOR_EXCEEDS_NONHOST_DELTA`, and `SELF_CENTERED_CEILING_COLLAPSE`. Confirm `Tool_Status` reference re-sync, non-circular benchmark criteria, and single-release homogeneity.
   - `verify-recompute` runs clean-room differential recomputation, MNAR attrition checks (`SILENT_MNAR_ATTRITION`), and multiverse LOO robustness (`--cross-lang-r`).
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
     --output 00_governance/audit_verdict.json
   ```
   Any missing file path, nonexistent claim ID, missing required section, or bare `"PASS"` yields `INADMISSIBLE` (`exit 1`).
