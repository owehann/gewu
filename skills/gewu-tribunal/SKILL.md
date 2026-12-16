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
   Uses native R `getParseData()`, optional `tree-sitter-r` CST (`--r-parser auto|rscript|tree-sitter|fallback`), pure-Python fallback, and `.sh`/`.pbs` job-runner forensics. Enforces `0 CRITICAL` across Python/R/shell rules: classic Rules 1–18 + P10 zero-tolerance rules (`AUDIT_FAILURE_SUPPRESSION`, `EPHEMERAL_TMP_SYMLINK_EVASION`, `SILENT_EXCEPTION_SWALLOW`, `DEAD_METHOD_OR_WEIGHT_COSPLAY`, `SILENT_UNCORRECTED_FALLBACK`, `FUZZY_ENTITY_REGEX_MATCH`, `INVALID_STOUFFER_ON_FISHER_Z`, `UNALIGNED_SHARD_PCA_CONCAT`, `COMMENT_VS_CODE_UNIT_MISMATCH`, `CONTRAST_DESIGN_MATRIX_ALIAS`, `GENE_LEVEL_ULM_PSEUDOREPLICATION`, `DOUBLE_CENSORED_ZERO_DELTA_OLS`, `POST_HOC_SAP_SUBGROUP_RESCUE`, `NON_DETERMINISTIC_PYTHON_HASH`), while blocking ephemeral `/tmp` targets and partial scopes.

2. **Output Table, Differential Recompute, SAP/Replication, Canvas-Vector & Transcript Forensics (`audit-tables`, `verify-recompute`, `verify-evidence-binding`)**:
   - `audit-tables` enforces Rules 1–11 (preserving `ZERO_VARIANCE_METRIC` as Rule 1): `EMPTY_STRATUM_P1_DILUTION`, `VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE`, `HOST_FLOOR_EXCEEDS_NONHOST_DELTA`, `SELF_CENTERED_CEILING_COLLAPSE`, `ORPHAN_FRANKEN_TABLE`, `MISSING_MULTIPLE_TESTING_FDR_COLUMN` / `INVALID_FDR_BELOW_RAW_P`, `SELF_POOLED_DISCOVERY_IN_META`, `DUPLICATE_SENSITIVITY_COLUMN`, `LOCAL_ONLY_SUBGROUP_FDR`, `LOW_COUNT_SUPPORT_FRAGILITY`, and `BULK_SCRNA_ECOLOGICAL_DISCORDANCE`.
   - `verify-recompute` runs clean-room differential recomputation, MNAR attrition checks, multiverse LOO robustness (`--cross-lang-r`), and auto-confounder stress testing.
   - `verify-evidence-binding` enforces `UNBOUND_RAW_STATISTIC`, `VACUOUS_EVIDENCE_BINDING`, `UNDISCLOSED_CONFOUNDER_FRAGILITY`, `audit_canvas_manifest_vectors` (incl. all 6 Danqing v2.0.0 `.canvas.json` P10 hit arrays), `--sap-contract` + `--scorecard-table`, `--replication-table`, `--design-card` (`FORMULA_AND_DESIGN_CARD.json`), `--reviewer-round > 3` fresh-eyes `--logic-audit-verdict`, and kernel `ANTIGRAVITY_CONVERSATION_ID` isolation before minting `gewu.release_seal.v2.0` with `static_clean_disclaimer`.
   - `audit-endpoint-drift` compares `DAY0_CONTRACT.md` vs `CLAIMS_LEDGER.tsv` (+ `DECISIONS.md`) to catch unregistered `EXPLORATORY_POST_HOC` endpoints.
   - `audit-transcript` (`--format antigravity|generic-jsonl`) catches `COSPLAY_TRIBUNAL_VIOLATION`, `POST_HOC_DAY0_BACKFILL`, and `/tmp` staging leaks.
   - `run-calibration --vault-dir <EXT_DIR>` validates unseen external vaults (`CALIBRATION-VERIFIED`), while in-repo smoke checks emit at most `SMOKE-TEST-CLEAN`.
   - For the detailed post-run empirical/AST audit checklist and calibrated false-positive exemptions, read [references/empirical_postrun_checklist.md](references/empirical_postrun_checklist.md).

3. **Independent Adversarial Critique & R2+ Anti-Over-Correction QC Back-Check**:
   - Invoke an isolated subagent (`gewu-prosecutor` or `steward-inquisitor`) with zero shared authoring history.
   - Before endorsing any promoted, relabeled, or merged cluster/finding in R2+ remediation, require an upstream QC back-check (single-sample dominance, UMI tail, S/G2M cell-cycle fraction, gene-set collinearity, and verification that cluster merges do not wash out significant sub-states) plus explicit directional paradox reconciliation (e.g. post-treatment decrease paired with higher=better survival).
   - Require explicit sections: `## Fatal Flaws`, `## Verification Evidence`, and `## Verdict` citing exact disk paths (`file:line`) and `CLAIM:<ID>` identifiers.
   - Forbid ungrounded bare `"PASS"` verdicts; assign explicit tiered states (`STATIC-CLEAN`, `TABLES-CLEAN`, `PROVENANCE-INTACT`, `ADMISSIBLE`, `CLAIMS-VERIFIED`, `SMOKE-TEST-CLEAN` / `CALIBRATION-VERIFIED`, or `REJECTED`). Reserve `SCIENTIFIC-PASS` strictly for human investigators.

4. **Verdict Disk-Grounding Gate (`audit-verdict`, Non-Empty Ledger Required)**:
   ```bash
   python3 scripts/gewu_cli.py audit-verdict \
     --verdict 00_governance/review_verdict.md \
     --roots /path/to/project \
     --ledger 00_governance/CLAIMS_LEDGER.tsv \
     --enforce-runtime-isolation \
     --output 00_governance/audit_verdict.json
   ```
   Always pass `--ledger` and confirm `checked_claims_count >= 1`. Any missing file path, nonexistent claim ID, missing required section, or bare `"PASS"` yields `INADMISSIBLE` (`exit 1`).
