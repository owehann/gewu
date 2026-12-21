---
name: gewu-core
description: Master empirical verification OS (Stage-0 Biology Lock, Living World Model, Dual-Track Execution, Adversarial Gates & Evidence Pack) for Gewu (格物) v3.0.
---

# Gewu Core (`gewu-core`, v3.0)

`Gewu` (**格物**) is the empirical truth & biology verification pillar of **格物 (`gewu`) · 丹青 (`danqing`) · 文枢 (`wenshu`)**. Zero external dependencies (`scripts/gewu_cli.py`).

## 1. Two Conductor Entrypoints (Fail-Closed Default)
1. **Stage-0 Lock (`lock-stage0`)** — Before running analysis, lock assay physics, molecule signaling ontology (`juxtacrine_trans` / `paracrine_trans` / `intracellular`), causal DAG (`mediator` / `confounder` / `collider`), collaborator profile, and design probe:
   ```bash
   python3 scripts/gewu_cli.py lock-stage0 --project-dir <proj> \
     --molecule-json molecules.json --dag-json dag.json --collaborator-json collab.json
   ```
2. **Project Gate (`gate-project`)** — Single fail-closed gate combining `audit-code --strict`, `audit-tables --require-fdr`, `bio_oracles` (trans-ligand same-cell bug, single-donor dominance, low-stratum cell collapse, mediator overadjustment, pseudo-deterministic NMF, silent CoxPH fallback), cross-round anti-shrinkage diff (`SILENT_COHORT_N_SHRINKAGE` / `SILENT_ENDPOINT_SHRINKAGE`), `freeze --mode verify`, and Danqing `visual_intent_hints[]`:
   ```bash
   python3 scripts/gewu_cli.py gate-project --project-dir <proj> --results-dir <proj>/results
   ```

## 2. Four Battle-Tested Reasoning Prompts
- **Cold-Read Reality Check**: Hand raw tables/code without narrative to an isolated reviewer; demand independent recomputation first.
- **Pre-Dispatch Loophole Audit**: Run `gate-project` + cross-round diff + `wenshu ship-gate` before any PPT/email/submission.
- **4-Question Expert Depth**: Ask *(1) What would a top wet-lab biologist ask next? (2) What raw assay assumption wasn't checked? (3) What orthogonal control falsifies this? (4) What proves it outside our pipeline?*
- **Conflict Roundtable**: Put competing biological/statistical hypotheses in `world_model.py` and run pairwise falsification.

## 3. Parallel Execution DAG & Self-Check
- **4-Stage DAG**: **Stage A** (5-way read-only ∥: `audit-code ∥ audit-tables ∥ audit-privacy ∥ audit-visual ∥ audit-entailment`) → **Stage B** (serial: `freeze` → `evidence_bundle`) → **Stage C** (3-way ∥: `freeze verify ∥ audit-deck ∥ verify-evidence-binding`) → **Stage D** (last-write `wenshu ship-gate`).
- **Self-Check**: Parallelize iff read-only/independent + `N>=3` + sorted merge (batch `Rscript`, `ThreadPool` I/O/SHA, `ProcessPool` PDF/CPU; `--serial` debug). Never parallelize shared manifest/SQLite writes.

## 4. Pillar Handoff & Extended Reference
- `gewu` owns `00_governance/` (`research_world.sqlite`, `CLAIMS_LEDGER.tsv`, `evidence_bundle.json`, `visual_intent_hints[]`), `gewu-method-forge`, `design-power`, and `audit-privacy`.
- Delegate plotting to **Danqing** and prose/decks to **Wenshu**. Full CLI: [references/cli_reference.md](references/cli_reference.md)
