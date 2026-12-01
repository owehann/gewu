---
name: gewu-ideate
description: Phase 0-1 ideation and Day-0 gating skill for Gewu (格物). Combines multi-perspective questioning, hypothesis tournaments, measurement-physics inspection, and unit-of-inference locking.
---

# Gewu Ideate & Day-0 Gate (`gewu-ideate`)

## Workflow
1. **Initialize Governance Scaffold**:
   ```bash
   python3 scripts/gewu_cli.py init \
     --project-dir /path/to/project \
     --project-name "ProjectName" \
     --domain compbio \
     --unit-of-inference "subject (N=..., nested observations aggregated before testing)"
   ```
2. **Multi-Perspective Literature Interrogation**:
   - Frame the research question from three orthogonal angles: *(a) Domain Mechanism*, *(b) Measurement & Assay Physics*, *(c) Statistical Identification & Confounding*.
   - Ground prior literature using `cite-check` (local Zotero SQLite or verified DOIs) so hypotheses never cite hallucinated or retracted findings.
3. **Hypothesis Tournament (`00_governance/HYPOTHESIS_TOURNAMENT.tsv`)**:
   - Formulate 3–5 competing hypotheses including at least one **technical artifact / batch-confounding alternative** and one **conservative null hypothesis**.
   - Score each on Falsifiability, Measurement-Physics Consistency, Power/Unit Feasibility, and Literature Grounding (1–5 scale).
   - Select 1 primary hypothesis and 1 orthogonal negative-control check.
4. **Day-0 Measurement-Physics & Automated Design Probe (`probe-design` -> `00_governance/DAY0_CONTRACT.md`)**:
   - Inspect raw experimental manifests programmatically **before** analytical coding:
     ```bash
     python3 scripts/gewu_cli.py probe-design \
       --metadata data/metadata.tsv --arm-col treatment --unit-col patient_id \
       --batch-col slide_id --phenotype-col response \
       --output 00_governance/DESIGN_AUDIT.json
     ```
   - `DESIGN_AUDIT.json` locks `n_per_arm`, `Batch ≡ Treatment` collinearity (`Cramér's V`), paired/repeated units, phenotype integrity, transgene FASTA mismatches, and `allowed_claim_scope`.
   - Replace every `[REQUIRED: ...]` slot in `DAY0_CONTRACT.md`, lock irreversible design choices in `00_governance/DECISIONS.md`, and confirm `python3 scripts/gewu_cli.py status --project-dir /path/to/project` reports `day0_contract_ready: true`.
