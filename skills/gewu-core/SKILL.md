---
name: gewu-core
description: Master constitutional empirical verification OS (L0-L3 + Evidence Pack) for Gewu (格物). Activates Day-0 contracts, dual-track quarantine, blinded falsification, AST/table/verdict forensics, and clean handoff to Danqing and Wenshu.
---

# Gewu Core (`gewu-core`)

`Gewu` (**格物**, evolved from `ANCHOR-Research-OS`) is the upstream empirical verification pillar of the three-tool research suite (**格物 `gewu` · 丹青 `danqing` · 文枢 `wenshu`**), combining modular `SKILL.md` protocols with a zero-dependency Python 3.9+ verification kernel (`scripts/gewu_cli.py`).

## Lifecycle Architecture (`L0–L3` + Evidence Pack Handoff)

1. **`L0–L0.5` Grounded Literature, Knowledge Condensation & Memory (`gewu-ideate`, `gewu-evidence`, `scripts/domain_kb.py`)**:
   - Read-only local Zotero SQLite retrieval and online 3-source DOI cascade (`Crossref / OpenAlex -> NCBI PubMed -> DOI Handle` via `cite-check --dois-file`), single-context `L0.5` problem-insight condensation (`CONDENSED_DOMAIN_KB.json` + optional read-only `GEWU_INSIGHTPRO_DB` adapter via `scripts/domain_kb.py`), and persistent falsification/dead-end write-back (`00_governance/RESEARCH_WIKI.md`).
2. **`L1` Hypothesis Tournament & Day-0 Physics Gate (`gewu-ideate`, `gewu-method-forge`)**:
   - Compete 3–5 hypotheses (`HYPOTHESIS_TOURNAMENT.tsv`), inspect raw experimental manifests (`DAY0_CONTRACT.md`), and lock `UNIT_OF_INFERENCE` (e.g., `donor_or_patient_or_slide` for CompBio/ML splits) + irreversible choices (`DECISIONS.md`) before writing analytical pipelines.
3. **`L2` Dual-Track Execution, Method Forge & Blind Arena (`gewu-experiment`, `gewu-method-forge`, `gewu-blind-arena`)**:
   - **Track A (Mainline)**: Staged engineering (`Plan → Contract → Code`), SHA-256 foundation freeze (`freeze`), multi-phase R/Python/GPU cache idempotency (preserve cross-phase CV fold indices across epilogue cleanups), non-circular benchmark criteria, matched tuning budgets, 3-tier CompBio/ML validation, and `shadow-diff` (`< 5%` drift gate).
   - **Track B (`exploratory/`)**: Fixed-budget scalar optimization (`sandbox-step`) with byte-exact auto-rollback and SQLite `blind-seal` -> 5 Kill-Shot Gates -> `blind-unseal`.
4. **`L3` Adversarial Tribunal (`gewu-tribunal`, v2.0.0 / Protocol VI)**:
   - Strict separation of powers (`author != reviewer`) + Law 0 non-sufficiency of green lights, pre-compute `FORMULA_AND_DESIGN_CARD.json` (`--design-card`), and `--reviewer-round > 3` fresh-eyes `--logic-audit-verdict` cap. Every pipeline (`.py`, `.R`, `.sh`, `.pbs`) and output passes AST/shell/table forensics (`audit-code --strict`, `audit-tables` Rules 1–11), clean-room recomputation (`verify-recompute`), SAP/replication gates (`--sap-contract`, `--scorecard-table`, `--replication-table`), and disk-grounded `audit-verdict`.
5. **Signed Evidence Handoff (`gewu-evidence`)**:
   - Exports signed `evidence_bundle.json` (`v1.0`/`v1.1`/`v2.0`, `RO-Crate 1.1`, `curated_modules_provenance[]`, `superseded_identifiers[]`, optional `visual_intent_hints[]` via `--visual-intent-json` mapping statistical structures to Danqing `recipe_id`s, Contract E `--defect-tickets`) + `CLAIMS_LEDGER.tsv` + `CITATIONS_VERIFIED.bib` + `FROZEN_MANIFEST.tsv` for **丹青 (`danqing`)** and **文枢 (`wenshu`)**. Enforces `VACUOUS_EVIDENCE_BINDING`, Danqing P10 `.canvas.json` hit forwarding, `static_clean_disclaimer` in `gewu.release_seal.v2.0`, and `audit-privacy --check-public-jargon`. Never drafts prose or renders figures inside `gewu`.

## Kernel CLI Quick Reference (`scripts/gewu_cli.py`)

| Subcommand | Stage | Purpose |
| :--- | :--- | :--- |
| `init` | `L0–L1` | Initialize `00_governance/` templates and `exploratory/` sandbox |
| `probe-design` | `L1` | Pre-compute manifest probe (`Batch ≡ Arm`, small-N, pairing, transgene FASTA mismatch) -> `DESIGN_AUDIT.json` |
| `status` | `All` | Report Day-0 readiness, frozen manifest status, WPs, and dead-end count |
| `freeze` | `L1` | Create or verify SHA-256 + byte-size manifest (`FROZEN_MANIFEST.tsv`) |
| `shadow-diff` | `L1–L2` | Compare `results/` vs `results_shadow/` for drift and sign stability |
| `sandbox-step` | `L2` | Run bounded exploratory iteration with auto-revert & Wiki logging |
| `audit-code` | `L3` | Dual-language Python + R AST forensic scan (`--r-parser auto\|rscript\|tree-sitter\|fallback`, `--design-audit`) |
| `audit-tables` | `L3` | Scan CSV/TSV outputs for `NaN/Inf`, constant metrics, empty-stratum `p=1.0`, prior collapse & floor/ceiling defects |
| `audit-verdict` | `L3` | Verify markdown review citations, disk grounding, `author != reviewer`, non-bare verdicts |
| `audit-transcript` | `L3` | Audit execution JSONL transcripts (`antigravity` / `generic-jsonl`) |
| `audit-endpoint-drift` | `L3` | Flag unregistered post-hoc endpoints between `DAY0_CONTRACT.md` & `CLAIMS_LEDGER.tsv` |
| `verify-recompute` | `L3` | Clean-room differential recomputation, MNAR attrition, multiverse LOO, ablation pruning & label-shuffle leakage |
| `run-calibration` | `L3` | Lock/verify external held-out vault (`CALIBRATION-VERIFIED`) vs in-repo smoke (`SMOKE-TEST-CLEAN`) |
| `cite-check` | `L0` | Read-only Zotero SQLite search + batch/3-source DOI cascade (`--dois-file`) retraction check |
| `export-evidence-pack` | `Evidence` | Export signed `evidence_bundle.json` (`v1.0`/`v1.1`, `RO-Crate 1.1`, `curated_modules_provenance[]`, `superseded_identifiers[]`, `--defect-tickets`) |
| `verify-evidence-binding` | `Evidence` | Surgical gate: SHA-256 provenance, scope lock, null non-omission, public jargon firewall, `--emit-defect-tickets`, privacy |
| `audit-privacy` | `Release` | Scan for local home paths, private IPs, tokens, personal emails (`--check-public-jargon` optional) |
| `world-init` / `world-register-cohort` | `L0–L1` | Initialize `research_world.sqlite` and lock cohorts |
| `blind-seal` / `blind-unseal` | `L2` | Cryptographically blind prior vs candidate signatures prior to falsification |
| `design-power` / `lock-assay` | `L2–L3` | Compute prospective sample sizes and SHA-256 pre-assay model locks |
