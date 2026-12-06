# Empirical Post-Run & AST Forensic Checklist (`gewu-tribunal`)

This progressive-disclosure reference distills universal post-run validity checks, AST failure modes, and calibrated false-positive exemptions enforced by `gewu_cli.py` and `r_forensics.py`.

## 1. Post-Run Empirical Validity (Beyond `TABLES-CLEAN`)

A table passing schema/NaN checks (`TABLES-CLEAN`) can still hide mathematical or biological invalidity. Verify all five invariants after every analytical run:

1. **Variational / Deconvolution Non-Collapse (`VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE`, `CRITICAL`)**:
   - On multi-state proportion/share outputs (`K >= 10` states per sample/unit summing near `1.0` or `100%`), check that posteriors have not collapsed onto the `1/K` uniform prior (`CV < 0.20` AND `max_share < 2.0 / K`).
   - Collapse typically indicates unscaled/mismatched count inputs, missing log1p vs raw count alignment, or insufficient reference separation.
2. **Empty-Stratum Preservation (`EMPTY_STRATUM_P1_DILUTION`, `HIGH`)**:
   - Strata with zero evaluated observations or features (`n_cells == 0`, `n_units == 0`, `n_samples == 0`, `n_domain_genes == 0`, `n_eval_genes == 0`) MUST record `NaN` for test statistics and p-values/FDR — never `0.0` effect or `p = 1.0`, which silently dilute multiple-testing adjustments and summary averages.
3. **Dimensional Unit Commensurability (`HOST_FLOOR_EXCEEDS_NONHOST_DELTA`, `HIGH`)**:
   - Floor/background vs signal thresholds MUST compare quantities in identical physical/normalized units. When `floor_status` is `ABOVE`, `abs(delta_host)` must not exceed `abs(delta_nonhost)` (catches raw vs log-transformed or mismatched-scale comparisons).
4. **Control Ceiling Sanity (`SELF_CENTERED_CEILING_COLLAPSE`, `HIGH`)**:
   - Verify `*_tech_ceiling* >= 0.35 * *_negctrl*`; a ceiling below `35%` of the negative-control baseline signals self-centering cancellation or reference leakage.
5. **Non-Circular Benchmarks, `Tool_Status` Re-Sync & Single-Release Homogeneity**:
   - Rank candidate methods strictly on pre-registered or orthogonal criteria (never on metrics derived from the evaluated composite score).
   - Re-sync `Tool_Status` reference columns post-run (`EXECUTED` vs `NOT_RUN` / `NOT_EVALUABLE`) and retire legacy ROI/signature IDs into `superseded_identifiers[]` so all released tables and figures reflect a single homogeneous build.

## 2. Python & R AST Pathology Gates (`audit-code`)

| Rule ID | Language | Severity | Pattern Caught | Remediation |
| :--- | :--- | :--- | :--- | :--- |
| `SILENT_COLUMN_ZERO_FALLBACK` | Python | `HIGH` | `df[col] if col in df.columns else np.zeros(...) / 0.0 / True` | Fail fast (`KeyError`) or emit explicit `NaN` / `NOT_EVALUABLE` |
| `NAN_TO_ZERO_MEAN_DILUTION` | Python | `HIGH` | `np.mean(np.nan_to_num(W_*, nan=0.0))` on weights/probs | Use `np.nanmean(...)` and preserve `NaN` missingness |
| `FLOAT32_PSEUDOBULK_ACCUMULATOR` | Python | `HIGH` | `.sum(axis=0)` on explicit `dtype=np.float32` count matrix | Cast to `np.float64` or pass `dtype=np.float64` to `.sum()` |
| `ONE_SIDED_PVAL_COMBINATION_BUG` | R | `HIGH` | `pmin(p_pos, p_neg)` without `2 *` multiplier | Use `pmin(1.0, 2 * pmin(p_pos, p_neg))` |
| `RANK_SCORER_SUBSET_BACKGROUND_TRAP` | R | `HIGH` | `ScoreSignatures_UCell` / `AUCell_calcAUC` / `gsva` on row-subsetted matrix or tiny `maxRank` | Score on full-transcriptome background before gene-set slicing |

## 3. Calibrated False-Positive Exemptions

To keep false positives at `0` on clean scientific codebases and public deliverables:

1. **ITU-R Luminance Blends (`SCORE_DILUTION_BLEND`)**:
   - Exact BT.601 `(0.299, 0.587, 0.114)` and BT.709 `(0.2126, 0.7152, 0.0722)` RGB-to-luminance coefficients are exempt in both Python and R.
2. **Runtime Infra Integer Defaults (R `SILENT_FALLBACK_CONSTANT`)**:
   - Integer defaults for `n_cores`, `ncores`, `threads`, `n_jobs`, `workers`, `seed`, `dpi`, `width`, `height` are exempt from R NA-fallback checks.
3. **Negation-Prefix Guard (Overclaim / Dosage / Superseded Regexes)**:
   - Terms preceded within 36 chars by negation or prohibition markers (`not`, `never`, `zero`, `cannot`, `forbid`, `without`, `superseded`, `replaced`, `deprecated`) are exempt from `SCOPE_OVERCLAIM_VIOLATION` and `SUPERSEDED_IDENTIFIER_LEAK`.
4. **Monotonic Interval Tuples (`HARDCODED_RESULT_TABLE`)**:
   - Monotonically ordered numeric tuple/list constants named `*_BANDS`, `*_SHELLS*`, `*_BINS*`, or `*_EDGES*` (e.g., spatial/distance bin definitions) are exempt.
5. **Scientific Symbols vs Internal-Audit Vocabulary (`PUBLIC_INTERNAL_JARGON_LEAK`)**:
   - The Public Display Vocabulary Firewall flags `(Honest)`, `Honest Limitations`, `slide-floor honesty`, `Kill-Shot`, `Prosecutor`, `Anti-Leniency`, `Clean7`, `Admissible`, and `Track[1-7]` in public deliverables, while preserving standard scientific symbols (`H0/H1`, `M1/M2`, `C1q/C3`, `D1`).
