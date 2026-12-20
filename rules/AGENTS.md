# Gewu (格物) — Constitutional Rules (`rules/AGENTS.md`, v3.3)

Invariants for **格物 (`gewu`)** across **格物 `gewu` · 丹青 `danqing` · 文枢 `wenshu`**:

1. **Law 0 — Non-Sufficiency of Green Lights, L0–L2 First & Post-Seal Freeze**:
   - `STATIC-CLEAN`, `TABLES-CLEAN`, `PROJECT-GATES-CLEAN`, and `RELEASE-SEALED` are necessary, never sufficient proof of biological/causal truth. Pass L0–L2 cold audit before L4 decks.
   - Strict `audit-code`/`gate-project` scan all active code dirs (zero `--allow-partial-scope` bypass, zero embedded kernel copy). Lock `FORMULA_AND_DESIGN_CARD.json` (`author_session_fp != reviewer_session_fp`); `--reviewer-round > 3` needs fresh `--logic-audit-verdict`; seal freezes scope.
2. **Stage-0 Biology Lock, L0 Intake & Formula Parity (`lock-stage0`, `lock-assay`)**:
   - Init `00_governance/DAY0_CONTRACT.md` + `research_world.sqlite`; declare `# UNIT_OF_INFERENCE:` (`COMMENT_VS_CODE_UNIT_MISMATCH`).
   - Parse `.xlsx/.xlsm` comments (`UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS`), check tube-date chronology (`CHRONOLOGICAL_TUBE_DATE_ANOMALY`), anchor timepoint regexes (`REGEX_BOUNDARY_TIMEPOINT_LEAK`).
   - Run `design-power` with `0.6x–0.7x` Winner's Curse shrinkage when `|effect_g| > 1.0`; verify `lock-assay` parity & landmark non-collapse (`LOCKED_FORMULA_PARITY_OR_COLLAPSE`).
3. **Biology, Survival & Statistical Forensics (`gate-project`, `bio_oracles.py`, v3.3)**:
   - Block fabrication, group-keyed constants, silent `.get()`, `/tmp` staging, `SILENT_EXCEPTION_SWALLOW`, `UNNORMALIZED_ANNDATA_RAW_MEAN`, `UNSCALED_SPATIAL_PIXEL_AS_MICRON`, `GENE_LEVEL_ULM_PSEUDOREPLICATION`, `NON_DETERMINISTIC_PYTHON_HASH`, `MAP_FILLNA_MASS_COLLAPSE`, `SURVIVAL_EVENT_NA_FILLED_ZERO`, `FORBIDDEN_LEGACY_INPUT`.
   - Block `SMALL_N_ASYMPTOTIC_ZERO_P` (`N<=10`, `P==0` or `<2/N!`), `COMPETING_RISK_IPCW_ASYMMETRY`, `UNBOUNDED_DISCRETE_CIF`, `UNCENTERED_OOF_COX_LP`, `UNCENSORED_SURVIVAL_MEDIAN`, `SUPPORTED_CLAIM_FAILS_FDR`, `DUAL_SCALE_SUPPORTED_CONFLICT`, `UNCONVERGED_SEPARATION_IN_BH_POOL`, `P05_P95_MAPPED_TO_CI95`, `DUPLICATE_EQUIVALENT_PREDICTOR_IN_BH`.
   - Block `TRANS_LIGAND_SAME_CELL_MISINTERPRETATION`, `SINGLE_SUBJECT_DOMINATED`, `LOW_STRATUM_CELL_COLLAPSE`, `UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY`, `IMPURE_ISOTYPE_GATING`, `CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM`, `COMPARTMENT_ROUTING_CONTAMINATION`, `FRAGMENTED_SMALL_FAMILY_BH_FDR`, `META_K_LE3_WALD_WITHOUT_KNHA`, `ASSAY_EPONYMOUS_GENE_ABSENT` (exempting 100%-covered composite signatures), `LABEL_MARKER_CONTRADICTION`, `MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK`, `PSEUDO_DETERMINISTIC_NMF_STABILITY`, `SILENT_COXPHF_FALLBACK`.
   - Enforce cross-round anti-shrinkage diff (`SILENT_COHORT_N_SHRINKAGE`, `SILENT_ENDPOINT_SHRINKAGE`, `SILENT_METHOD_SWITCH`) against `DECISIONS.md`.
4. **DAG Monotonicity, Parity, Ship-Gate Interlock & Public Voice**:
   - Enforce table Rules 1–11, strict monotonic DAG (`STALE_AUDIT_BEFORE_ARTIFACT`), `*_PARITY.tsv` SHA parity (`STALE_PARITY_ASSERTION`), active-scope manifest/legacy-archive isolation (`--frozen-manifest`, `--active-scope-config`), Danqing `.canvas.json` SHA-256 hits, `VACUOUS_EVIDENCE_BINDING`, `VACUOUS_VERDICT_NO_CLAIM_GROUNDING`, and `RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS`.
   - Never output bare `"PASS"`, self-certify, or run delta-only re-audits; reserve `SCIENTIFIC-PASS` for humans; run `audit-privacy --check-public-jargon` before release.
