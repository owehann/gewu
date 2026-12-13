# Gewu (格物) — Constitutional Rules (`rules/AGENTS.md`, v2.1.0)

Invariants for **格物 (`gewu`)** across **格物 `gewu` · 丹青 `danqing` · 文枢 `wenshu`** (`SUITE_INTEROP_CONTRACT_v3`, P11 accountability):

1. **Law 0 — Non-Sufficiency of Green Lights, Full-Scope Audits, Design Card & Fresh-Eyes Cap**:
   - `STATIC-CLEAN`, `TABLES-CLEAN`, and `RELEASE-SEALED` are necessary checks, never sufficient proof of formula or biological validity (embedded `static_clean_disclaimer` in every `gewu.release_seal.v2.0`).
   - Strict `audit-code` scans ALL active code directories under the governed project root (`PARTIAL_SCOPE_AUDIT_BYPASS`); `--allow-partial-scope` emits `PARTIAL-SCOPE-UNVERIFIED` (never `STATIC-CLEAN`) and blocks sealing via `verify-evidence-binding --code-audit-json` (`PARTIAL_SCOPE_SEAL_FORBIDDEN`).
   - Lock `FORMULA_AND_DESIGN_CARD.json` (`formula_spec`, `contrast_matrix`, `unit_of_inference`, `dof_formula`, `multiple_testing_family`, `frozen_sap_decision_rules`, distinct `author_session_fp != reviewer_session_fp`) before complex inference (`--design-card`); when `--reviewer-round > 3`, require a fresh-session `--logic-audit-verdict` (`REVIEWER_FATIGUE_FRESH_EYES_REQUIRED`).
2. **Three-Pillar Single Authority**:
   - **格物 (`gewu`)** owns `L0–L3` truth (`DAY0_CONTRACT.md`, `FROZEN_MANIFEST.tsv`, `research_world.sqlite`, `CLAIMS_LEDGER.tsv`, `CITATIONS_VERIFIED.bib`, `evidence_bundle.json`), `verify-evidence-binding --emit-release-seal`, and `audit-privacy`. Delegate prose/decks to **文枢 (`wenshu`)** and figures/tables to **丹青 (`danqing`)**.
3. **Day-0 Measurement Physics, Unit-of-Inference & Track Quarantine**:
   - Initialize `00_governance/DAY0_CONTRACT.md` via `gewu_cli.py init` and declare `# UNIT_OF_INFERENCE: <unit>` in every statistical script; code `dof` and tests must match the declared unit (`COMMENT_VS_CODE_UNIT_MISMATCH`).
   - Track A (`results/`) uses SHA-256 `freeze` + `shadow-diff` (`< 5%`), flagging unfrozen active pipeline scripts as `PROVENANCE-INCOMPLETE` (`UNFROZEN_ACTIVE_PIPELINE_SCRIPT`); Track B (`exploratory/`) uses `sandbox-step` auto-rollback + `RESEARCH_WIKI.md`.
4. **Zero Fabrication, Anti-Cosplay, Measurement Physics & Deep Statistical Logic (Python, R & Shell)**:
   - Forbid group-keyed constants, score dilution blends, silent `.get()` defaults, synthetic draws outside `# SIMULATION_ONLY:`, `/tmp` paths, within-unit z-score cutoffs, `|| true` audit suppression, and `/tmp` symlink evasion in `.sh`/`.pbs`.
   - Forbid `SILENT_EXCEPTION_SWALLOW`, `DEAD_METHOD_OR_WEIGHT_COSPLAY`, `SILENT_UNCORRECTED_FALLBACK`, unanchored biological or clinical-antonym `FUZZY_ENTITY_REGEX_MATCH`, `UNNORMALIZED_ANNDATA_RAW_MEAN`, `UNSCALED_SPATIAL_PIXEL_AS_MICRON`, `INVALID_STOUFFER_ON_FISHER_Z`, `UNALIGNED_SHARD_PCA_CONCAT`, `CONTRAST_DESIGN_MATRIX_ALIAS`, `GENE_LEVEL_ULM_PSEUDOREPLICATION`, `DOUBLE_CENSORED_ZERO_DELTA_OLS`, `POST_HOC_SAP_SUBGROUP_RESCUE`, and `NON_DETERMINISTIC_PYTHON_HASH`.
5. **Tables, SAP, Replication Parity & Non-Vacuous Binding**:
   - Enforce table Rules 1–11 (`ZERO_VARIANCE_METRIC`, `DUPLICATE_SENSITIVITY_COLUMN`, `LOCAL_ONLY_SUBGROUP_FDR`, `LOW_COUNT_SUPPORT_FRAGILITY`, `BULK_SCRNA_ECOLOGICAL_DISCORDANCE`), `--sap-contract` + `--scorecard-table`, `--replication-table` (`STRAWMAN_ZERO_BASELINE_REPLICATION`), Danqing P10 `.canvas.json` hits, and `VACUOUS_EVIDENCE_BINDING` (`claims_used_count >= 1`).
6. **Tiered Verdicts, Anti-Sloth Re-Audit, Blind Arena & Public Voice Firewall**:
   - Never output bare `"PASS"`, self-certify (`author != reviewer`), or perform delta-only re-audits (every round re-runs full-project `audit-code`, `audit-tables --require-fdr`, `freeze --mode verify`, and inspects >=3 upstream scripts + >=3 raw TSVs); reserve `SCIENTIFIC-PASS` for the human investigator. Run `blind-seal`/`blind-unseal`, `lock-assay`, and `audit-privacy --check-public-jargon` (including `.canvas.json` strings and internal `L0-L4`/`Wave`/`CleanN`/`SAP vN`/`Ledger-Verified` tokens) before release.
