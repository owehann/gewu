---
name: gewu-core
description: Master constitutional empirical verification OS (L0-L3 + Evidence Pack) for Gewu (格物). Activates Day-0 contracts, dual-track quarantine, blinded falsification, AST/table/verdict forensics, and clean handoff to Danqing and Wenshu.
---

# Gewu Core (`gewu-core`)

`Gewu` (**格物**, evolved from `ANCHOR-Research-OS`) is the upstream empirical verification pillar of the three-tool research suite (**格物 `gewu` · 丹青 `danqing` · 文枢 `wenshu`**), combining modular `SKILL.md` protocols with a zero-dependency Python 3.9+ verification kernel (`scripts/gewu_cli.py`).

## Lifecycle Architecture (`L0–L3` + Evidence Pack Handoff)

1. **`L0` Grounded Literature & Memory (`gewu-ideate`, `gewu-evidence`)**:
   - Read-only local Zotero SQLite retrieval and online Crossref/EuropePMC DOI retraction screening (`cite-check`), plus persistent dead-end memory (`00_governance/RESEARCH_WIKI.md`).
2. **`L1` Hypothesis Tournament & Day-0 Physics Gate (`gewu-ideate`)**:
   - Compete 3–5 hypotheses (`HYPOTHESIS_TOURNAMENT.tsv`), inspect raw experimental manifests (`DAY0_CONTRACT.md`), and lock `UNIT_OF_INFERENCE` + irreversible choices (`DECISIONS.md`) before writing analytical pipelines.
3. **`L2` Dual-Track Execution & Blind Arena (`gewu-experiment`, `gewu-blind-arena`)**:
   - **Track A (Mainline)**: Staged engineering (`Plan → Contract → Code`), SHA-256 foundation freeze (`freeze`), and shadow evaluation (`shadow-diff` `< 5%` drift gate).
   - **Track B (`exploratory/`)**: Fixed-budget scalar optimization (`sandbox-step`) with byte-exact auto-rollback and SQLite `blind-seal` -> 5 Kill-Shot Gates -> `blind-unseal`.
4. **`L3` Adversarial Tribunal (`gewu-tribunal`)**:
   - Strict separation of powers (`author != reviewer`). Every pipeline and verdict passes 10-rule AST/table forensics (`audit-code --strict`, `audit-tables`) and disk-grounded verification (`audit-verdict`).
5. **Signed Evidence Handoff (`gewu-evidence`)**:
   - Exports signed `evidence_bundle.json` + verified `CLAIMS_LEDGER.tsv` + `CITATIONS_VERIFIED.bib` + `FROZEN_MANIFEST.tsv` via `export-evidence-pack` for downstream **丹青 (`danqing`)** (figures/tables) and **文枢 (`wenshu`)** (story drafting & `.docx`), and audits downstream deliverables via `verify-evidence-binding` + `audit-privacy`. Never drafts manuscript prose or renders figures inside `gewu`.

## Kernel CLI Quick Reference (`scripts/gewu_cli.py`)

| Subcommand | Stage | Purpose |
| :--- | :--- | :--- |
| `init` | `L0–L1` | Initialize `00_governance/` templates and `exploratory/` sandbox |
| `probe-design` | `L1` | Pre-compute manifest probe (`Batch ≡ Arm`, small-N, pairing, transgene FASTA mismatch) -> `DESIGN_AUDIT.json` |
| `status` | `All` | Report Day-0 readiness, frozen manifest status, WPs, and dead-end count |
| `freeze` | `L1` | Create or verify SHA-256 + byte-size manifest (`FROZEN_MANIFEST.tsv`) |
| `shadow-diff` | `L1–L2` | Compare `results/` vs `results_shadow/` for drift and sign stability |
| `sandbox-step` | `L2` | Run bounded exploratory iteration with auto-revert & Wiki logging |
| `audit-code` | `L3` | Dual-language Python + R AST forensic scan (`--r-parser auto\|rscript\|fallback`, `--design-audit`) |
| `audit-tables` | `L3` | Scan CSV/TSV outputs for constant metrics, `NaN/Inf`, and scale collapses |
| `audit-verdict` | `L3` | Verify markdown review citations, disk grounding, `author != reviewer`, non-bare verdicts |
| `audit-transcript` | `L3` | Audit execution JSONL transcripts (`antigravity` / `generic-jsonl`) |
| `audit-endpoint-drift` | `L3` | Flag unregistered post-hoc endpoints between `DAY0_CONTRACT.md` & `CLAIMS_LEDGER.tsv` |
| `run-calibration` | `L3` | Lock/verify external held-out vault (`CALIBRATION-VERIFIED`) vs in-repo smoke (`SMOKE-TEST-CLEAN`) |
| `cite-check` | `L0` | Read-only local Zotero SQLite search + Crossref/EuropePMC retraction check |
| `export-evidence-pack` | `Evidence` | Export SHA-256 signed `evidence_bundle.json` (`gewu.evidence_bundle.v1.0`) |
| `verify-evidence-binding` | `Evidence` | Surgical gate: provenance SHA-256, scope lock, null non-omission, privacy |
| `audit-privacy` | `Release` | Scan for local home paths, private IPs, secrets/tokens, and personal emails |
| `world-init` / `world-register-cohort` | `L0–L1` | Initialize `research_world.sqlite` and lock cohorts |
| `blind-seal` / `blind-unseal` | `L2` | Cryptographically blind prior vs candidate signatures prior to falsification |
| `design-power` / `lock-assay` | `L2–L3` | Compute prospective sample sizes and SHA-256 pre-assay model locks |
