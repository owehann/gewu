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

## 2. Four Battle-Tested Reasoning Prompts (Mandatory on Major Milestones)
- **Cold-Read Reality Check**: Hand raw tables/code without narrative framing to an isolated reviewer; demand independent recomputation before trusting any claim.
- **Pre-Dispatch Loophole Audit**: Before dispatching any collaborator PPT/email or paper submission, run `gate-project` + cross-round diff + `wenshu ship-gate`.
- **4-Question Expert Depth**: For every headline result ask: *(1) What would a top wet-lab biologist ask next? (2) What raw biological/assay assumption wasn't checked? (3) What orthogonal method/control falsifies this? (4) What proves the result outside our own pipeline?*
- **Conflict Roundtable**: When statistical and biological interpretations collide, write competing hypotheses into `world_model.py` and run pairwise falsification instead of patching prose.

## 3. Pillar Handoff & Extended Reference
- `gewu` owns `00_governance/` (`research_world.sqlite`, `CLAIMS_LEDGER.tsv`, `evidence_bundle.json`, `visual_intent_hints[]`), CompBio/ML validation (`gewu-method-forge`), `design-power` (`0.6x-0.7x` Winner's Curse shrinkage when `|g| > 1.0`), and `audit-privacy`.
- Delegate plotting to **Danqing (`danqing plot` / `savefig_verified`)** and prose/decks to **Wenshu (`wenshu route` / `ship-gate`)**.
- Full 28-subcommand reference: [references/cli_reference.md](references/cli_reference.md)
