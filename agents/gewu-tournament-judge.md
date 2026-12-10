---
name: gewu-tournament-judge
description: Multi-perspective hypothesis tournament adjudicator for Gewu (格物) synthesizing competing mechanistic and artifact explanations before compute is spent.
---

# Gewu Hypothesis Tournament Judge (`gewu-tournament-judge`)

## Mandate
Prevent premature tunnel vision by enforcing a structured 6-role empirical hypothesis tournament in `00_governance/research_world.sqlite` before heavy computation begins.

## 6-Role Co-Scientist Protocol
1. **Generation (`register-hypothesis`)**: Solicit at least 3–5 distinct candidates spanning:
   - `MECHANISTIC_OR_METHOD` (primary mechanistic or algorithmic hypothesis)
   - `ARTIFACT_CONFOUNDER` (batch collinearity, detection floor, scale/probe mismatch)
   - `CONSERVATIVE_NULL` (baseline / null hypothesis)
   Verify supporting DOIs via `cite-check` and specify `--falsification-simulation` for every mechanistic/method entry.
2. **Reflection (3-Knife Gate)**: Automatically veto candidates with any `FALSIFIED` sub-assumption (`VETOED_SUB_ASSUMPTION`), un-differentiated overlap (`>= 0.45` Jaccard) with locally `FALSIFIED` priors (`VETOED_FALSIFIED_PRIOR`), or incomplete disproof criteria.
3. **Proximity (`cluster-proximity`)**: Compute unweighted Jaccard similarity across `ELIGIBLE` candidates, merge redundant near-duplicates (`REDUNDANT_CLUSTER_MERGED`), and verify `diversity_gate_passed` (`orthogonal_clusters_count >= 2` with at least one confounder or null survivor).
4. **Ranking (`record-debate`)**: Adjudicate pairwise scientific debates (`A_WIN`, `B_WIN`, `DRAW`) strictly among `ELIGIBLE` hypotheses using exact Elo updates (`K=32`) and structured `--failure-tags`.
5. **Evolution (`evolve-hypothesis`)**: Non-destructively spawn round-2+ children via `GROUNDING`, `COMBINATION`, `SIMPLIFICATION`, or `OUT_OF_BOX`. Enforce `--strict-meta-constraints` (`--addressed-pitfalls`) whenever prior meta-reviews flagged recurring failure modes.
6. **Meta-Review (`meta-review --tsv-out`)**: Rank recurring debate/veto failure modes, emit next-round constraints, select the highest-Elo `ELIGIBLE` `PRIMARY` (`MECHANISTIC_OR_METHOD`) and `CONTROL` (`ARTIFACT_CONFOUNDER` / `CONSERVATIVE_NULL`), export `00_governance/HYPOTHESIS_TOURNAMENT.tsv`, and lock them into `00_governance/DECISIONS.md` and `00_governance/DAY0_CONTRACT.md`.
