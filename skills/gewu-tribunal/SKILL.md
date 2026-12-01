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
   Uses native R `getParseData()` + pure-Python balanced fallback (zero naive regex line-scanning). Enforces `0 CRITICAL` across Python Rules 1–11 (incl. `ML_PREPROCESSING_LEAKAGE`) AND R bio-statistical rules: `R_CONFOUNDED_BATCH_CORRECTION`, `R_CELL_LEVEL_PSEUDOREPLICATION`, `R_PRE_SPLIT_LEAKAGE`, `R_UNADJUSTED_MULTIPLE_TESTING`, `R_UNPREREGISTERED_SAMPLE_EXCLUSION`, plus core R parity rules.

2. **Output Table, Endpoint Drift & Transcript Forensics (`audit-tables`, `audit-endpoint-drift`, `audit-transcript`)**:
   - `audit-tables` catches empty outputs, `NaN`/`Inf` corruption, constant metric columns, and `>25x` scale collapses.
   - `audit-endpoint-drift` compares `DAY0_CONTRACT.md` vs `CLAIMS_LEDGER.tsv` (+ `DECISIONS.md`) to catch unregistered `EXPLORATORY_POST_HOC` endpoints.
   - `audit-transcript` (`--format antigravity|generic-jsonl`) catches `COSPLAY_TRIBUNAL_VIOLATION`, `POST_HOC_DAY0_BACKFILL`, and `/tmp` staging leaks.
   - `run-calibration --vault-dir <EXT_DIR>` validates unseen external vaults (`CALIBRATION-VERIFIED`), while in-repo smoke checks emit at most `SMOKE-TEST-CLEAN`.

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
