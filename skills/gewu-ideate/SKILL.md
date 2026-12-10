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
2. **Multi-Perspective Literature Interrogation & `L0.5` Empirical Condensation (`domain_kb.py`)**:
   - Frame the research question from three orthogonal angles: *(a) Domain Mechanism*, *(b) Measurement & Assay Physics*, *(c) Statistical Identification & Confounding*.
   - Ground prior literature using `cite-check` (local Zotero SQLite or verified DOIs) so hypotheses never cite hallucinated or retracted findings.
   - Condense open problems and 6-field empirical insights (claim, mechanism, applicability boundary, evidence tier, confounder risks, verified DOIs) into `00_governance/research_world.sqlite` so the entire problem-solution graph fits inside a single reasoning context:
     ```bash
     python3 scripts/domain_kb.py add-problem --db 00_governance/research_world.sqlite \
       --problem-id PROB_01 --domain "<domain>" --statement "<open bottleneck>"
     python3 scripts/domain_kb.py add-insight --db 00_governance/research_world.sqlite \
       --insight-id INS_01 --domain "<domain>" --problem-id PROB_01 \
       --claim-text "<empirical finding>" --applicability-boundary "<species/platform/cohort>" \
       --evidence-tier ASSOCIATIVE_COHORT --source-dois "10.xxxx/yyyy" --cite-check-verified
     python3 scripts/domain_kb.py condense --db 00_governance/research_world.sqlite \
       --output 00_governance/CONDENSED_DOMAIN_KB.json
     ```
   - *(Optional External Read-Only Adapter)* If `GEWU_INSIGHTPRO_DB` points to a local InsightPro `library.db` snapshot, query cross-domain algorithmic priors safely (`mode=ro&immutable=1`) and import selected entries tagged `UNVERIFIED_EXTERNAL_PRIOR`:
     ```bash
     python3 scripts/domain_kb.py query-insightpro --q "<keywords>" --kind insight --limit 5
     python3 scripts/domain_kb.py import-insightpro --db 00_governance/research_world.sqlite --entry-ids "<id1>,<id2>"
     ```
3. **Hypothesis Tournament (`00_governance/HYPOTHESIS_TOURNAMENT.tsv`)**:
   - Feed distilled `CONDENSED_DOMAIN_KB.json` gaps and boundaries into 3–5 competing hypotheses including at least one **technical artifact / batch-confounding alternative** and one **conservative null hypothesis**.
   - Inject `L0.5 domain_kb.py` `falsified_priors[]` as negative experimental priors into Day-0 tournament ranking to prevent AI Co-Scientist-style literature-only blind spots from recycling locally disproven claims.
   - Score each on Falsifiability, Measurement-Physics Consistency, Power/Unit Feasibility, and Literature Grounding (1–5 scale).
   - Select 1 primary hypothesis and 1 orthogonal negative-control check. Link tested priors via `--linked-blind-id` so `blind-unseal` (or `domain_kb.py record-replication --wiki-md 00_governance/RESEARCH_WIKI.md`) automatically writes `FALSIFIED` / `REPLICATED` verdicts back into the Living Knowledge Base.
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
