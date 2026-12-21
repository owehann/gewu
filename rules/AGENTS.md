# Gewu (格物) — Constitutional Rules (`rules/AGENTS.md`, v3.3.1)

Invariants for **格物 (`gewu`)** across **格物 · 丹青 · 文枢**:

1. **Law 0 — Non-Sufficiency of Green Lights & Post-Seal Freeze**:
   - `STATIC-CLEAN`, `TABLES-CLEAN`, `PROJECT-GATES-CLEAN`, `RELEASE-SEALED` are necessary, never sufficient. Pass L0–L2 cold audit before L4 decks.
   - Strict `audit-code`/`gate-project` scan all active code dirs (no `--allow-partial-scope` bypass, no embedded kernel copy). Lock `FORMULA_AND_DESIGN_CARD.json` (`author_session_fp != reviewer_session_fp`); `--reviewer-round > 3` needs fresh `--logic-audit-verdict`; seal freezes scope.
2. **Stage-0 Lock, L0 Intake & Formula Parity (`lock-stage0`, `lock-assay`)**:
   - Init `00_governance/DAY0_CONTRACT.md` + `research_world.sqlite`; declare `# UNIT_OF_INFERENCE:` (`COMMENT_VS_CODE_UNIT_MISMATCH`).
   - Parse `.xlsx/.xlsm` comments (`UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS`), tube chronology (`CHRONOLOGICAL_TUBE_DATE_ANOMALY`), anchored timepoint regexes (`REGEX_BOUNDARY_TIMEPOINT_LEAK`).
   - Run `design-power` (`0.6x–0.7x` Winner's Curse when `|g| > 1.0`); enforce `POWER_MDE_DIRECTION_CONTRADICTION`, `LOCKED_FORMULA_PARITY_OR_COLLAPSE`, `IFN_INDUCIBLE_HKG_ON_ISG_ASSAY` (block `B2M` on IFN/ISG).
3. **Biology, Survival & Statistical Forensics (`gate-project`, `bio_oracles.py`, v3.3.1)**:
   - Block fabrication, group-keyed constants, silent `.get()`, `/tmp` staging, `SILENT_EXCEPTION_SWALLOW`, `UNNORMALIZED_ANNDATA_RAW_MEAN`, `UNSCALED_SPATIAL_PIXEL_AS_MICRON`, `GENE_LEVEL_ULM_PSEUDOREPLICATION`, `NON_DETERMINISTIC_PYTHON_HASH`, `MAP_FILLNA_MASS_COLLAPSE`, `SURVIVAL_EVENT_NA_FILLED_ZERO`, `FORBIDDEN_LEGACY_INPUT`.
   - Block `SMALL_N_ASYMPTOTIC_ZERO_P` (`N<=10`, `P==0` or `<2/N!`), `COMPETING_RISK_IPCW_ASYMMETRY`, `UNBOUNDED_DISCRETE_CIF`, `UNCENTERED_OOF_COX_LP`, `UNCENSORED_SURVIVAL_MEDIAN`, `FINEGRAY_MISSING_CLUSTER_ID`, `SUPPORTED_CLAIM_FAILS_FDR`, `DUAL_SCALE_SUPPORTED_CONFLICT`, `UNCONVERGED_SEPARATION_IN_BH_POOL`, `P05_P95_MAPPED_TO_CI95`, `DUPLICATE_EQUIVALENT_PREDICTOR_IN_BH`.
   - Block `TRANS_LIGAND_SAME_CELL_MISINTERPRETATION`, `SINGLE_SUBJECT_DOMINATED`, `LOW_STRATUM_CELL_COLLAPSE`, `UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY`, `IMPURE_ISOTYPE_GATING`, `CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM`, `COMPARTMENT_ROUTING_CONTAMINATION`, `FRAGMENTED_SMALL_FAMILY_BH_FDR`, `META_K_LE3_WALD_WITHOUT_KNHA`, `ASSAY_EPONYMOUS_GENE_ABSENT` (exempt 100% composites), `LABEL_MARKER_CONTRADICTION`, `MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK`, `PSEUDO_DETERMINISTIC_NMF_STABILITY`, `SILENT_COXPHF_FALLBACK`, anti-shrinkage (`SILENT_COHORT_N_SHRINKAGE`/`SILENT_ENDPOINT_SHRINKAGE`/`SILENT_METHOD_SWITCH`).
4. **Parallel DAG, Monotonicity & Public Voice**:
   - **DAG**: Stage A (5-way read-only ∥ `audit-code ∥ audit-tables ∥ audit-privacy ∥ audit-visual ∥ audit-entailment`) → Stage B (serial `freeze → evidence_bundle`) → Stage C (3-way ∥ `freeze verify ∥ audit-deck ∥ verify-evidence-binding`) → Stage D (last-write `wenshu ship-gate`). Batch `Rscript` AST + worker pools (`--serial` debug); deterministic sorted merge.
   - Enforce Rules 1–11, `STALE_AUDIT_BEFORE_ARTIFACT`, `STALE_PARITY_ASSERTION`, `--active-scope-config`, `.canvas.json` SHA-256, `VACUOUS_EVIDENCE_BINDING`, `VACUOUS_VERDICT_NO_CLAIM_GROUNDING`, `RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS`. Never emit bare `"PASS"` or self-certify; run `audit-privacy --check-public-jargon`.
