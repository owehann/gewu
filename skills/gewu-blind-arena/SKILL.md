---
name: gewu-blind-arena
description: Zero-deference, cryptographic label-blinded benchmarking protocol (blind-seal -> 5 Kill-Shot Falsification Gates -> blind-unseal) for Gewu (格物). Evaluates prior signatures and novel hypotheses under identical strict criteria.
---

# Gewu Blind Arena & Anti-Leniency Gates (`gewu-blind-arena`)

Prior high-impact literature claims receive **zero special deference**. Every published signature and every novel hypothesis enters `blind-seal` under anonymized `SIG_BLIND_XX` IDs and must survive five uniform statistical kill-shots before unsealing.

## The 5 Mandatory Kill-Shot Gates

1. **Clean Pre-Treatment & Site Stratification (`cohorts` registry)**:
   - Never pool post-treatment biopsies (on-therapy pharmacodynamic shifts) or metastatic lymph node/lung biopsies with pre-treatment primary organ baselines.
   - Missing genes on targeted panels must be explicitly tracked via `gene_coverage`; never silently impute `0` to fabricate coverage.
2. **All-Registered Cohort Random-Effects Meta-Analysis + LOCO Stability**:
   - Every `VALIDATION_LOCKED` cohort in `research_world.sqlite` must appear in the meta-analysis summary (DerSimonian–Laird). Cherry-picking significant subsets is blocked.
   - Require `meta_fdr < 0.05` (BH-adjusted across all tested signatures) and consistent Leave-One-Cohort-Out (LOCO) sign stability.
3. **1,000× Expression-Matched Random Signature Kill-Shot**:
   - Residualize out cell-cycle proliferation and organ parenchyma purity, then compare `|g_meta|` against 1,000 random gene sets matched by expression decile and gene count (`p_emp < 0.05`).
4. **Nested Incremental Value LRT (`Δχ²`)**:
   - Prove statistically significant log-likelihood improvement (`lrt_p < 0.05`) above trivial baselines (`CD8A + CD274 + purity + proliferation + cohort`). Redundant signatures are rejected.
5. **Therapeutic Specificity Control**:
   - Test on non-ICB surgery or targeted-therapy cohorts (`SPECIFICITY_CONTROL`) to separate drug-predictive mechanisms from generic tumor prognostic markers.

## Cryptographic Blind Ledger & One-Shot Unseal (`ARENA_LEDGER.jsonl`)
- Every `blind-seal` and `blind-unseal` appends a canonical hash-chained entry (`prev_sha256` -> `entry_sha256`, starting from `"GENESIS"`) to `00_governance/ARENA_LEDGER.jsonl` (or `<db_dir>/ARENA_LEDGER.jsonl`) and tracks `arena_runs` in `research_world.sqlite`.
- **`blind-unseal` is strict one-shot per sealed `arena_id`**: attempting to re-unseal an already unsealed arena exits non-zero (`UNSEAL_REJECTED / ARENA_ALREADY_UNSEALED`), and any truncation or tampering of `ARENA_LEDGER.jsonl` blocks unsealing (`ARENA_LEDGER_TAMPERED`).
- Verify ledger-to-DB parity at any time via:
  ```bash
  python3 scripts/gewu_cli.py verify-arena-ledger \
    --ledger 00_governance/ARENA_LEDGER.jsonl \
    --db 00_governance/research_world.sqlite
  ```

## Honest Null Disclosure Law
Failed replications and null/negative controls (`FDR >= 0.05`) are never spun with excuse phrasing (`"marginal significance"`, `"approached significance"`, `"边缘显著"`). Record them as first-class `mandatory_disclosure: true` entries in `CLAIMS_LEDGER.tsv` so downstream **Wenshu (`wenshu`)** cannot silently omit them.
