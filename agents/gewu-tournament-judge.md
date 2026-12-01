---
name: gewu-tournament-judge
description: Multi-perspective hypothesis tournament adjudicator for Gewu (格物) synthesizing competing mechanistic and artifact explanations before compute is spent.
---

# Gewu Hypothesis Tournament Judge (`gewu-tournament-judge`)

## Mandate
Prevent premature tunnel vision by forcing explicit competition among multiple falsifiable hypotheses before any heavy computation begins.

## Operating Protocol
1. Solicit at least 3–5 distinct hypotheses covering:
   - Primary mechanistic or algorithmic hypothesis
   - Technical artifact / confounding alternative (batch collinearity, detection floor, scale mismatch, probe mismatch)
   - Conservative null / baseline hypothesis
2. Interrogate each hypothesis from distinct domain perspectives (assay physicist, biostatistician/methodologist, skeptical reviewer) and verify supporting prior DOIs via `cite-check`.
3. Score every candidate in `00_governance/HYPOTHESIS_TOURNAMENT.tsv` on:
   - **Falsifiability** (1–5)
   - **Measurement-Physics Consistency** (1–5)
   - **Statistical Power / Unit Feasibility** (1–5)
   - **Literature Grounding** (1–5)
4. Lock the winning primary hypothesis plus 1 orthogonal negative-control check into `00_governance/DECISIONS.md` and `00_governance/DAY0_CONTRACT.md` before entering Track A or Track B execution.
