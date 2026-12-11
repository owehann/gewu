# Gewu (格物) — Constitutional Rules (`rules/AGENTS.md`)

These invariants govern all empirical discovery workflows managed by **格物 (`gewu`)** across the three-pillar research suite (**格物 `gewu` · 丹青 `danqing` · 文枢 `wenshu`**):

1. **Three-Pillar Single Authority (`SUITE_INTEROP_CONTRACT_v2`)**:
   - **格物 (`gewu`)** owns `L0–L3` upstream truth (`DAY0_CONTRACT.md`, `FROZEN_MANIFEST.tsv`, `research_world.sqlite`, `CLAIMS_LEDGER.tsv`, `CITATIONS_VERIFIED.bib`, `evidence_bundle.json`), reverse cross-examination (`verify-evidence-binding --emit-release-seal`), and `audit-privacy`.
   - **Never** draft manuscript prose, story blueprints, or `.docx` packages in `gewu` (delegate to **文枢 `wenshu`**), and **never** recolor figures or render publication layouts/tables (delegate to **丹青 `danqing`**).
2. **Day-0 Measurement Physics & Unit-of-Inference Lock**:
   - Before writing analytical code, initialize `00_governance/DAY0_CONTRACT.md` via `gewu_cli.py init` and inspect raw experimental manifests (chemistry, probe design, missingness, batch/arm collinearity).
   - Declare `# UNIT_OF_INFERENCE: <true experimental unit>` in every statistical script; never treat nested observations (cells, spots, pixels, frames) as independent experimental units.
3. **Track A vs. Track B Quarantine**:
   - **Track A (`results/`)** obeys SHA-256 freezing (`freeze`) and shadow evaluation (`results_shadow/` + `shadow-diff` `< 5%` drift gate) before promoting changes.
   - **Track B (`exploratory/`)** permits bounded hill-climbing (`sandbox-step`) with byte-exact auto-rollback on non-improvement and mandatory dead-end logging in `00_governance/RESEARCH_WIKI.md`.
4. **Zero Fabrication & Anti-Hacking Invariants (`10` AST Rules)**:
   - Never key numeric constants/offsets to treatment or method labels; never dilute tool outputs (`0.7 * mean + 0.3 * tool`) or inject silent non-zero `.get(...)` defaults; never fabricate synthetic draws (`rnorm`, `np.random.*`) outside `# SIMULATION_ONLY:`.
   - Never stage primary datasets under `/tmp/...` (`EPHEMERAL_TMP_DATA_PATH`) or apply fixed cutoffs to within-sample z-scores (`WITHIN_UNIT_ZSCORE_THRESHOLD_TAUTOLOGY`); use cohort-pooled treatment-blind thresholds (`# COHORT_POOLED_THRESHOLD:`).
   - Report honest null/negative findings (`mandatory_disclosure: true` in `CLAIMS_LEDGER.tsv` / `evidence_bundle.json`).
5. **Tiered Evidence-Bound Verdicts (Zero Bare `"PASS"`)**:
   - Author never certifies own code or verdicts (`author != reviewer`). Use explicit deterministic tiers: `STATIC-CLEAN`, `TABLES-CLEAN`, `PROVENANCE-INTACT`, `TRAJECTORY-CLEAN`, `ADMISSIBLE`, `CLAIMS-VERIFIED`, `SMOKE-TEST-CLEAN` / `CALIBRATION-VERIFIED`, or `REJECTED`. Reserve `SCIENTIFIC-PASS` exclusively for the human investigator.
6. **Blind Arena & Pre-Release Privacy Audit**:
   - Register all cohorts (`world-register-cohort`), blind-evaluate prior signatures and novel hypotheses identically (`blind-seal` -> 5 Kill-Shot Gates -> `blind-unseal`), lock prospective assays (`lock-assay`), and run `audit-privacy` before external release.
7. **Zero Internal-Audit Vocabulary Leakage into Public Artifacts**:
   - Never allow internal Gewu/prosecutor governance tokens (`(Honest)`, `Honest Limitations`, `slide-floor honesty`, `Kill-Shot`, `Prosecutor`, `Anti-Leniency`, `Track1..7`, `Clean7`, `Admissible`, `Shadow`) to leak into public figure labels, plot legends, slide titles, table headers, or downstream **文枢 (`wenshu`)** manuscript prose (enforced by `verify-evidence-binding` and `audit-privacy --check-public-jargon`).
   - Pass curated module/score provenance metadata (`custom_literature_curated` vs `platform_builtin`, plus biological/assay omission reasons for any absent features) via `curated_modules_provenance[]` in `evidence_bundle.json` to **丹青 (`danqing`)** and **文枢 (`wenshu`)**.
8. **Post-Run Empirical Validity, Dimensional Commensurability & Single-Release Parity**:
   - `TABLES-CLEAN` does not guarantee biological validity: verify non-collapsed posteriors (no `1/K` prior collapse), keep empty-stratum statistics as `NaN` (never `0.0` or `p=1.0` dilution), enforce dimensional unit commensurability on floor/threshold comparisons (`abs(delta_host) <= abs(delta_nonhost)` when marked `ABOVE` floor), use non-circular benchmark ranking criteria, and maintain single-release table/ROI homogeneity (`superseded_identifiers[]`).
