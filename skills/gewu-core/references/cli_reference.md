# Gewu CLI Full Reference (28 Subcommands)

| Subcommand | Stage | Purpose |
| :--- | :--- | :--- |
| `init` | Stage 0 | Initialize `00_governance/` templates and `exploratory/` sandbox |
| `lock-stage0` | Stage 0 | Lock `molecule_ontology`, `causal_dag`, `collaborator_profile`, and `review_rounds` into `research_world.sqlite` |
| `probe-design` | Stage 0 | Pre-compute manifest probe (`Batch ≡ Arm`, small-N, pairing, transgene FASTA mismatch) -> `DESIGN_AUDIT.json` |
| `status` | All | Report Day-0 readiness, frozen manifest status, WPs, and dead-end count |
| `freeze` | L1 | Create or verify SHA-256 + byte-size manifest (`FROZEN_MANIFEST.tsv`) |
| `shadow-diff` | L1–L2 | Compare `results/` vs `results_shadow/` for drift and sign stability |
| `sandbox-step` | L2 | Run bounded exploratory iteration with auto-revert & Wiki logging |
| `gate-project` | L3 | Unified fail-closed gate: `audit-code --strict` + `audit-tables --require-fdr` + `bio_oracles` + cross-round diff + `freeze` + Danqing `visual_intent_hints[]` |
| `audit-code` | L3 | Dual-language Python + R + shell AST forensic scan |
| `audit-tables` | L3 | Scan CSV/TSV outputs for Rules 1–11 |
| `audit-verdict` | L3 | Verify markdown review citations, disk grounding, `author != reviewer`, non-vacuous claim checks |
| `audit-transcript` | L3 | Audit execution JSONL transcripts |
| `audit-endpoint-drift` | L3 | Flag unregistered post-hoc endpoints between `DAY0_CONTRACT.md` & `CLAIMS_LEDGER.tsv` |
| `audit-lineage` | L3 | Audit statistical method lineage across `CLAIMS_LEDGER.tsv` and `.py`/`.R` scripts |
| `verify-recompute` | L3 | Clean-room differential recomputation, MNAR attrition, multiverse LOO, ablation pruning & label-shuffle leakage |
| `run-calibration` | L3 | Lock/verify external held-out vault (`CALIBRATION-VERIFIED`) vs in-repo smoke (`SMOKE-TEST-CLEAN`) |
| `cite-check` | L0 | Read-only Zotero SQLite search + batch/3-source DOI cascade retraction check |
| `compile-docs` | Evidence | Compile `{{CLAIM:ID}}` templates against `CLAIMS_LEDGER.tsv` |
| `export-evidence-pack` | Evidence | Export signed `evidence_bundle.json` + `visual_intent_hints[]` |
| `verify-evidence-binding` | Evidence | Surgical evidence-binding gate + `gewu.release_seal.v2.0` |
| `audit-privacy` | Release | Scan for local home paths, private IPs, tokens, personal emails, public jargon firewall |
| `world-init` / `world-register-cohort` | L0–L1 | Initialize `research_world.sqlite` and lock cohorts |
| `blind-seal` / `blind-unseal` / `verify-arena-ledger` | L2 | Cryptographically blind prior vs candidate signatures prior to falsification |
| `design-power` / `lock-assay` | L2–L3 | Compute prospective sample sizes (with `0.6x–0.7x` Winner's Curse shrinkage when `|g|>1.0`) and SHA-256 pre-assay locks |
