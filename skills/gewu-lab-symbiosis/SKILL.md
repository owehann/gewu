---
name: gewu-lab-symbiosis
description: 5-Phase Human-AI-PI-WetLab-Biobank orchestration protocol for Gewu (格物). Bridges public cohort audits, power-calculated spatial assay design, prospective SHA-256 model locking, and multi-center sample SOPs.
---

# Gewu Lab-in-the-Loop Symbiosis (`gewu-lab-symbiosis`)

Autonomous agents do not validate biomedical discoveries in a vacuum. `Gewu` structures collaboration across **the lead researcher, Principal Investigator (PI), clinical biobank, pathology, and wet-lab validation**:

1. **Phase 1 — Zero-Cost Public & Internal Inventory**:
   - Register and harmonize all public cohorts in `research_world.sqlite` (`world-register-cohort`), isolating confounders (biopsy timing, sampling site, platform gene coverage).
2. **Phase 2 — Blinded Falsification Arena (`gewu-blind-arena`)**:
   - Subject prior published claims and new mechanistic hypotheses to identical kill-shot falsification without exposing signature labels to the scoring script.
3. **Phase 3 — Data-Backed PI Assay Proposal (`design-power`)**:
   - Compute realistic sample sizes across extreme-phenotype (1:1) vs consecutive all-comer cohorts including FFPE/tissue QC attrition buffers (`15–20%`).
   - Specify exact technological rationale (why whole-transcriptome single-cell *in situ* spatial profiling resolves bulk-mixing attenuation missed by targeted panels or bulk RNA-seq).
4. **Phase 4 — Prospective SHA-256 Pre-Assay Lock (`lock-assay`)**:
   - Freeze exact signature weights, normalization constants, and decision cutoffs in `research_world.sqlite` **before** prospective hospital samples are sequenced.
5. **Phase 5 — Unblinded Validation & Orthogonal Functional Confirmation**:
   - Run zero-tuning validation on newly profiled clinical samples alongside wet-lab perturbation controls, verify claims deterministically in `CLAIMS_LEDGER.tsv`, and hand off verified outputs to **Danqing** and **Wenshu**.
