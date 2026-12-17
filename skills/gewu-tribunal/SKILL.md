---
name: gewu-tribunal
description: Zero-Framing Blind-Box adversarial review and unified fail-closed forensic gating (`gate-project`, `audit-verdict`, bio-oracles, anti-shrinkage diff) for Gewu (格物) v3.0.
---

# Gewu Adversarial Tribunal (`gewu-tribunal`, v3.0)

An author session must never unilaterally certify its own pipeline or claims (`author != reviewer`).

## 1. Unified Fail-Closed Gate (`gate-project`)
Run one command across the full project root on every review round (zero delta-only shortcuts):
```bash
python3 scripts/gewu_cli.py gate-project \
  --project-dir <proj> --results-dir <proj>/results \
  --output 00_governance/gate_project.json
```
Enforces simultaneously:
- Full-scope Python/R/shell AST forensics (`audit-code --strict`) and table Rules 1–11 (`audit-tables --require-fdr`).
- **Biology Oracles (`scripts/bio_oracles.py`)**: `TRANS_LIGAND_SAME_CELL_MISINTERPRETATION`, `SINGLE_SUBJECT_DOMINATED`, `LOW_STRATUM_CELL_COLLAPSE`, `SMALL_DENOMINATOR_RATIO`, `LABEL_MARKER_CONTRADICTION`, `MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK`, `PSEUDO_DETERMINISTIC_NMF_STABILITY`, `SILENT_COXPHF_FALLBACK`, and `ASSAY_PANEL_COVERAGE_UNCHECKED`.
- **Cross-Round Anti-Shrinkage Diff**: Blocks `SILENT_COHORT_N_SHRINKAGE` (e.g., `N=26 -> n=23`), `SILENT_ENDPOINT_SHRINKAGE` (vanishing nulls/endpoints), and `SILENT_METHOD_SWITCH` unless documented in `DECISIONS.md`.
- **Foundation Provenance & Visual Handoff**: Verifies `FROZEN_MANIFEST.tsv` and emits Danqing `visual_intent_hints[]`.

## 2. Zero-Framing Blind-Box 3-Seat Review & Disk-Grounded Verdict
- Invoke `gewu-prosecutor` on raw code/tables WITHOUT author narrative framing; require `INDEPENDENT_RECOMPUTE_RECEIPT.json` (`verify-recompute`) + upstream QC back-check in R2+ remediation.
- Verify verdict file via `audit-verdict --verdict <md> --roots <proj> --ledger 00_governance/CLAIMS_LEDGER.tsv --enforce-runtime-isolation`: rejects bare `"PASS"`, hallucinated paths, same-session self-certification, and `VACUOUS_VERDICT_NO_CLAIM_GROUNDING` (`checked_claims_count == 0`).
- Detailed post-run checklist: [references/empirical_postrun_checklist.md](references/empirical_postrun_checklist.md)
