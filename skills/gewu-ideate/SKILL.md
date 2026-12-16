---
name: gewu-ideate
description: Phase 0-1 ideation and Day-0 gating skill for Gewu (格物). Combines multi-perspective questioning, hypothesis tournaments, measurement-physics inspection, and unit-of-inference locking.
---

# Gewu Ideate & Day-0 Gate (`gewu-ideate`)

## Workflow
1. **Initialize Governance Scaffold**:
   ```bash
   python3 scripts/gewu_cli.py init --project-dir /path/to/proj --project-name "Name" \
     --domain compbio --unit-of-inference "subject (N=..., nested units aggregated)"
   ```
2. **Literature Interrogation & `L0.5` Condensation (`domain_kb.py`)**:
   - Interrogate from 3 angles: *(a) Mechanism*, *(b) Assay Physics*, *(c) Statistical Confounding*. Verify DOIs via `cite-check`.
   - Condense open problems and 6-field empirical insights into `00_governance/research_world.sqlite` (`DB=00_governance/research_world.sqlite`):
     ```bash
     python3 scripts/domain_kb.py add-problem --db $DB --problem-id PROB_01 --domain "<dom>" --statement "<bottleneck>"
     python3 scripts/domain_kb.py add-insight --db $DB --insight-id INS_01 --domain "<dom>" --problem-id PROB_01 \
       --claim-text "<finding>" --applicability-boundary "<scope>" --evidence-tier ASSOCIATIVE_COHORT --cite-check-verified
     python3 scripts/domain_kb.py condense --db $DB --output 00_governance/CONDENSED_DOMAIN_KB.json
     ```
   - *(Optional External Read-Only Adapter)* If `GEWU_INSIGHTPRO_DB` is set (`mode=ro&immutable=1`), query & import as `UNVERIFIED_EXTERNAL_PRIOR`:
     `domain_kb.py query-insightpro --q "<kw>"` -> `domain_kb.py import-insightpro --db $DB --entry-ids "<id1,id2>"`.
3. **6-Role Co-Scientist Tournament (`domain_kb.py` -> `00_governance/HYPOTHESIS_TOURNAMENT.tsv`)**:
   Run **Generation**, **Reflection**, **Proximity**, **Ranking**, **Evolution**, and **Meta-review** before compute:
   - **Generation + Reflection (3-Knife Gate)**: Register `MECHANISTIC_OR_METHOD`, `ARTIFACT_CONFOUNDER`, and `CONSERVATIVE_NULL` candidates; vetoes `FALSIFIED` sub-assumptions (`VETOED_SUB_ASSUMPTION`), un-differentiated overlap with `falsified_priors[]` (`VETOED_FALSIFIED_PRIOR`), and missing disproof simulations:
     ```bash
     python3 scripts/domain_kb.py register-hypothesis --db $DB --hypothesis-id HYP_01 --domain "<dom>" \
       --problem-id PROB_01 --category MECHANISTIC_OR_METHOD --title "<title>" --statement "<claim>" \
       --mechanism-tags "<t1,t2>" --sub-assumptions-json '[{"premise":"<p>","status":"VERIFIED"}]' \
       --falsification-simulation "<disproof>"
     ```
   - **Proximity**: Cluster `ELIGIBLE` candidates by unweighted Jaccard (`--sim-threshold 0.60`), merge duplicates (`REDUNDANT_CLUSTER_MERGED`), and check `orthogonal_clusters_count >= 2` + confounder/null coverage:
     `python3 scripts/domain_kb.py cluster-proximity --db $DB --domain "<dom>"`
   - **Ranking (Pairwise Debate + Exact Elo)**: Debate `ELIGIBLE` pairs (`A_WIN`/`B_WIN`/`DRAW`) with `--failure-tags`:
     `python3 scripts/domain_kb.py record-debate --db $DB --match-id DEB_01 --domain "<dom>" --hypothesis-a HYP_01 --hypothesis-b HYP_02 --outcome A_WIN --failure-tags "<tag>"`
   - **Evolution (Non-Destructive)**: Spawn children via `GROUNDING`, `COMBINATION`, `SIMPLIFICATION`, or `OUT_OF_BOX` without modifying parents; enforce `--strict-meta-constraints` (`--addressed-pitfalls`):
     ```bash
     python3 scripts/domain_kb.py evolve-hypothesis --db $DB --child-id HYP_04 --domain "<dom>" --round 2 \
       --operator COMBINATION --parent-ids HYP_01,HYP_02 --title "<title>" --statement "<claim>" \
       --falsification-simulation "<disproof>" --addressed-pitfalls "<tag>" --strict-meta-constraints
     ```
   - **Meta-Review & Export**: Rank recurring failure modes, select `PRIMARY` + `CONTROL`, export `HYPOTHESIS_TOURNAMENT.tsv`, and sync Living KB verdicts via `record-replication --wiki-md 00_governance/RESEARCH_WIKI.md`:
     `python3 scripts/domain_kb.py meta-review --db $DB --domain "<dom>" --round 2 --tsv-out 00_governance/HYPOTHESIS_TOURNAMENT.tsv`
4. **Day-0 Measurement-Physics, Clinical SOC & Design Probe**:
   - Run `python3 scripts/gewu_cli.py probe-design --metadata data/metadata.tsv --arm-col treatment --unit-col patient_id --batch-col slide_id --phenotype-col response --output 00_governance/DESIGN_AUDIT.json` to lock `n_per_arm`, `Cramér's V` collinearity, paired units, and `allowed_claim_scope`.
   - For clinical survival cohorts, lock disease SOC covariates at Day 0 (e.g., ALBI/AFP/BCLC/PVTT/ALC in HCC) and single/cutpoint-free policy (`continuous_spline_hazard`, `multivariate_forest_ablation`); missing SOC caps claims to exploratory.
   - Fill all `[REQUIRED: ...]` slots in `00_governance/DAY0_CONTRACT.md`, lock irreversible choices in `00_governance/DECISIONS.md`, and verify `gewu_cli.py status --project-dir /path/to/proj` reports `day0_contract_ready: true`.
