# Gewu · 格物

**Zero-Dependency Constitutional Kernel for Verifiable Empirical Research (`L0–L3` + Evidence Pack)**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-green.svg)](pyproject.toml)
[![Dependencies: Zero](https://img.shields.io/badge/Runtime_Dependencies-0-brightgreen.svg)](pyproject.toml)

`Gewu` (**格物**, evolved from `ANCHOR-Research-OS`) is the upstream scientific verification pillar of a three-tool research suite:

1. **格物 (`gewu`)** — Upstream scientific truth (`L0–L3`): Day-0 measurement physics & `# UNIT_OF_INFERENCE:` locking, dual-track quarantine (`freeze` / `shadow-diff` / `sandbox-step`), cryptographically blinded hypothesis falsification (`blind-seal` / `blind-unseal`), prospective `lock-assay`, 10-rule AST/table/verdict forensics, and signed Evidence Pack export.
2. **丹青 (`danqing`)** — Publication multi-panel layout (`jianjia`), lossless vector figure recoloring, publication tables, and visual/table cross-modal forensics (`*.cert.json`).
3. **文枢 (`wenshu`)** — Story-archetype routing, empirical narrative drafting, discourse/citation auditing, and `.docx` compilation, consuming `gewu`'s read-only `CLAIMS_LEDGER.tsv` and `evidence_bundle.json`.

---

## Core Architecture (`L0–L3` + Evidence Handoff)

| Stage | Role | Skills & Kernel Commands |
| :--- | :--- | :--- |
| **`L0` Memory & Citations** | Read-only local Zotero retrieval, DOI retraction checks, anti-repetition dead-end wiki | `gewu-ideate`, `gewu-evidence` / `cite-check`, `status` |
| **`L1` Ideate & Design Probe** | Multi-perspective questioning, hypothesis tournament, pre-compute `probe-design` (`Batch ≡ Arm`, FASTA mismatches) | `gewu-ideate` / `init`, `probe-design` |
| **`L2` Dual-Track Execution & Blind Arena** | **Track A**: staged pipeline + SHA-256 `freeze` + `shadow-diff` (`< 5%`)<br>**Track B**: `exploratory/` `sandbox-step` with non-Git SHA-256 snapshot rollback, `exploratory_trials` DB accounting, hash-chained `ARENA_LEDGER.jsonl` + one-shot `blind-unseal`, `verify-arena-ledger` & `lock-assay` | `gewu-experiment`, `gewu-blind-arena` / `freeze`, `shadow-diff`, `sandbox-step`, `blind-seal`, `verify-arena-ledger`, `lock-assay` |
| **`L3` Adversarial Tribunal** | Isolated critic (`author != reviewer`), dual-language Python + R AST forensics (`Rscript getParseData` + balanced fallback, `ML_PREPROCESSING_LEAKAGE`, `R_CONFOUNDED_BATCH_CORRECTION`, pseudoreplication, unadjusted testing, exclusions), `audit-tables`, `audit-verdict`, `audit-transcript`, `audit-endpoint-drift`, external `run-calibration` | `gewu-tribunal` / `audit-code`, `audit-tables`, `audit-verdict`, `audit-transcript`, `audit-endpoint-drift`, `run-calibration` |
| **`Handoff` Evidence Export** | Signed `evidence_bundle.json`, verified `CLAIMS_LEDGER.tsv`, privacy scan, and post-writing binding gate (no prose drafting) | `gewu-evidence` / `export-evidence-pack`, `verify-evidence-binding`, `audit-privacy` |

---

## Quick Start

```bash
# 1. Initialize a new study governance scaffold (zero external packages required)
python3 scripts/gewu_cli.py init \
  --project-dir /path/to/my_study \
  --project-name "CohortStudy" \
  --domain compbio \
  --unit-of-inference "subject (N=16)"

# 2. Freeze stabilized L1 foundations and gate modifications
python3 scripts/gewu_cli.py freeze --mode create \
  --manifest /path/to/my_study/00_governance/FROZEN_MANIFEST.tsv \
  --paths /path/to/my_study/results

python3 scripts/gewu_cli.py shadow-diff \
  --baseline /path/to/my_study/results/summary.tsv \
  --shadow /path/to/my_study/results_shadow/summary.tsv \
  --key-cols subject_id --max-rel-drift 0.05

# 3. Audit pipelines, tables, verdicts, and pre-release privacy
python3 scripts/gewu_cli.py audit-code --target-dir /path/to/my_study --strict
python3 scripts/gewu_cli.py audit-tables --results-dir /path/to/my_study/results
python3 scripts/gewu_cli.py audit-verdict \
  --verdict /path/to/my_study/00_governance/verdict.md \
  --roots /path/to/my_study --ledger /path/to/my_study/00_governance/CLAIMS_LEDGER.tsv
python3 scripts/gewu_cli.py audit-privacy --target-dir .
```

*(Optional editable install: `pip install --no-deps -e .` exposes the `gewu` CLI command.)*

## Unit Tests & Clean Git Export

```bash
python3 -m unittest discover -s tests -v
bash scripts/export_to_github.sh /tmp/gewu-git
```
