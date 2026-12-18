# SIMULATION_ONLY: Unit tests for Gewu Phase P9 (SUITE_INTEROP_CONTRACT_v2, v1.5.0)
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_pack  # noqa: E402
import gewu_cli  # noqa: E402
import recompute_oracle  # noqa: E402


class GewuPhaseP9Test(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_cli(
        self,
        *cli_args: str,
        env_overrides: dict[str, str] | None = None,
        clear_env: tuple[str, ...] = (),
    ) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        for k in clear_env:
            env.pop(k, None)
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "gewu_cli.py"), *cli_args],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_p9_01_safe_csv_limit_and_ephemeral_partial_audit_gates(self) -> None:
        # 1) Wide TSV (> 150 KB cell) must parse cleanly across gewu modules
        wide_dir = self.root / "wide_tbls"
        wide_dir.mkdir()
        wide_blob = "G" * 160_000
        wide_tsv = wide_dir / "wide.tsv"
        wide_tsv.write_text(
            f"sample\tpayload\tsignal\tpval\tfdr\n"
            f"S1\t{wide_blob}\t1.2\t0.01\t0.02\n"
            f"S2\tok\t2.4\t0.04\t0.05\n",
            encoding="utf-8",
        )
        r_wide = self._run_cli("audit-tables", "--results-dir", str(wide_dir))
        self.assertEqual(r_wide.returncode, 0, r_wide.stdout + r_wide.stderr)
        _, rows_ro = recompute_oracle._read_table_rows(wide_tsv)
        self.assertEqual(len(rows_ro[0]["payload"]), 160_000)

        # 2) Ephemeral /tmp target without 00_governance/ must return CODE-FLAGGED + EPHEMERAL_TMP_AUDIT_ESCAPE
        eph_base = Path("/" + "tmp")
        eph_dir = Path(tempfile.mkdtemp(prefix="gewu_p9_eph_", dir=str(eph_base)))
        try:
            (eph_dir / "clean.py").write_text("x = 1\n", encoding="utf-8")
            r_eph = self._run_cli("audit-code", "--target-dir", str(eph_dir), "--strict")
            self.assertEqual(r_eph.returncode, 1)
            rep_eph = json.loads(r_eph.stdout)
            self.assertEqual(rep_eph["status"], "CODE-FLAGGED")
            self.assertIn("EPHEMERAL_TMP_AUDIT_ESCAPE", {f["rule"] for f in rep_eph["findings"]})

            r_eph_allow = self._run_cli("audit-code", "--target-dir", str(eph_dir), "--strict", "--allow-ephemeral-target")
            self.assertEqual(r_eph_allow.returncode, 0, r_eph_allow.stdout)
        finally:
            shutil.rmtree(eph_dir, ignore_errors=True)

        # 3) Partial scope audit bypass under --strict inside a governed project
        proj = self.root / "gov_proj"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "ScopeTest", "--unit-of-inference", "mouse")
        (proj / "scripts").mkdir(parents=True, exist_ok=True)
        (proj / "scripts" / "s01.py").write_text("x = 1\n", encoding="utf-8")
        (proj / "scripts" / "s02.py").write_text("y = 2\n", encoding="utf-8")
        (proj / "exploratory" / "exp_01.py").write_text("z = 3\n", encoding="utf-8")

        r_single = self._run_cli("audit-code", "--target-dir", str(proj / "scripts" / "s01.py"), "--strict")
        self.assertEqual(r_single.returncode, 1)
        self.assertIn("PARTIAL_SCOPE_AUDIT_BYPASS", {f["rule"] for f in json.loads(r_single.stdout)["findings"]})

        r_skip_exp = self._run_cli("audit-code", "--target-dir", str(proj / "scripts"), "--strict")
        self.assertEqual(r_skip_exp.returncode, 1)
        self.assertIn("PARTIAL_SCOPE_AUDIT_BYPASS", {f["rule"] for f in json.loads(r_skip_exp.stdout)["findings"]})

        r_full = self._run_cli("audit-code", "--target-dir", str(proj), "--strict")
        self.assertEqual(r_full.returncode, 0, r_full.stdout)

    def test_p9_02_plotting_ast_forensics_python_and_r_with_zero_fp(self) -> None:
        bad_dir = self.root / "bad_plots"
        bad_dir.mkdir()
        (bad_dir / "bad_plot.py").write_text(
            "import numpy as np\n"
            "import matplotlib.pyplot as plt\n"
            "hrs = [2.4287, 1.812, 0.923]\n"
            "p = np.array([0.02, 0.08, 0.50])\n"
            "sig_lbl = np.where(p < 0.10, 'sig', 'NS')\n"
            "fig, ax = plt.subplots()\n"
            "ax.boxplot([[1.0, 2.0, 9.5], [1.2, 2.2, 10.1]], showfliers=False)\n"
            "ax.set_ylabel('NES / t-stat')\n",
            encoding="utf-8",
        )
        (bad_dir / "bad_plot.R").write_text(
            "library(ggplot2)\n"
            "hrs <- c(2.4287, 1.812, 0.923)\n"
            "df$sig <- ifelse(df$p_val < 0.10, 'sig', 'NS')\n"
            "ggplot(df, aes(x = arm, y = val)) + geom_boxplot(outlier.shape = NA) + ylab('NES and t-statistic')\n",
            encoding="utf-8",
        )
        r_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict", "--r-parser", "fallback")
        self.assertEqual(r_bad.returncode, 1)
        rules_py = {f["rule"] for f in json.loads(r_bad.stdout)["findings"] if f["file"].endswith("bad_plot.py")}
        rules_r = {f["rule"] for f in json.loads(r_bad.stdout)["findings"] if f["file"].endswith("bad_plot.R")}
        expected_plot_rules = {
            "HARDCODED_PLOT_STAT_ARRAY",
            "RELAXED_PVAL_SIGNIFICANCE_COLORING",
            "SILENT_BOXPLOT_FLIER_CLIPPING",
            "MIXED_INCOMPATIBLE_STAT_AXIS",
        }
        self.assertEqual(expected_plot_rules, rules_py & expected_plot_rules)
        self.assertEqual(expected_plot_rules, rules_r & expected_plot_rules)

        # Clean plotting scripts with proper overlays, strict p<0.05, twinx/facet, and dynamic data -> 0 FP
        good_dir = self.root / "good_plots"
        good_dir.mkdir()
        (good_dir / "clean_plot.py").write_text(
            "# UNIT_OF_INFERENCE: mouse\n"
            "import matplotlib.pyplot as plt\n"
            "import numpy as np\n"
            "SHELL_BANDS = (0.0, 25.5, 50.5, 100.5)\n"
            "LUMA = [0.2126, 0.7152, 0.0722]\n"
            "def draw(df):\n"
            "    sig = np.where(df['fdr'] < 0.05, 'sig', 'NS')\n"
            "    fig, ax = plt.subplots()\n"
            "    ax.boxplot(df['vals'], showfliers=False)\n"
            "    ax.scatter(df['x'], df['vals'])\n"
            "    ax.set_ylabel('NES')\n"
            "    ax2 = ax.twinx()\n"
            "    ax2.set_ylabel('t-stat')\n"
            "    return sig\n",
            encoding="utf-8",
        )
        (good_dir / "clean_plot.R").write_text(
            "# UNIT_OF_INFERENCE: mouse\n"
            "library(ggplot2)\n"
            "df$sig <- ifelse(df$fdr < 0.05, 'sig', 'NS')\n"
            "ggplot(df, aes(x = arm, y = val)) + geom_boxplot(outlier.shape = NA) + geom_jitter() + facet_wrap(~metric) + ylab('NES')\n",
            encoding="utf-8",
        )
        r_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict", "--r-parser", "fallback")
        self.assertEqual(r_good.returncode, 0, r_good.stdout)
        self.assertEqual(json.loads(r_good.stdout)["critical_count"], 0)

    def test_p9_03_audit_tables_rules_5_to_7_and_rule1_preserved(self) -> None:
        proj = self.root / "tbl_proj"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "TblP9", "--unit-of-inference", "mouse")
        sdir = proj / "scripts"
        rdir = proj / "results"
        sdir.mkdir(parents=True, exist_ok=True)
        rdir.mkdir(parents=True, exist_ok=True)
        (sdir / "01_make.py").write_text(
            "out = 'results/known_ok.tsv'\n"
            "dyn = f'{arm}_cohort_summary.tsv'\n",
            encoding="utf-8",
        )
        # Clean table with provenance and valid BH_FDR
        (rdir / "known_ok.tsv").write_text(
            "gene\tp_val\tbh_fdr\n" + "\n".join(f"G{i}\t{0.01 * (i + 1):.3f}\t{0.02 * (i + 1):.3f}" for i in range(6)) + "\n",
            encoding="utf-8",
        )
        (rdir / "IgG_cohort_summary.tsv").write_text(
            "gene\tp\tfdr\n" + "\n".join(f"G{i}\t{0.01 * (i + 1):.3f}\t{0.02 * (i + 1):.3f}" for i in range(6)) + "\n",
            encoding="utf-8",
        )
        r_clean = self._run_cli("audit-tables", "--results-dir", str(rdir))
        self.assertEqual(r_clean.returncode, 0, r_clean.stdout)

        # Rule 1 ZERO_VARIANCE_METRIC preserved + Rules 5, 6, 7 detected
        (rdir / "franken_missing_fdr.tsv").write_text(
            "gene\tmwu_p\teffect\n"
            + "\n".join(f"G{i}\t{0.005 * (i + 1):.4f}\t{i * 0.3:.2f}" for i in range(6))
            + "\n",
            encoding="utf-8",
        )
        (rdir / "bad_fdr_order.tsv").write_text(
            "gene\tpval\tfdr\nG1\t0.050\t0.010\nG2\t0.040\t0.080\n",
            encoding="utf-8",
        )
        (rdir / "external_meta_pooled.tsv").write_text(
            "cohort\tauroc\tpval\tpadj\n"
            "TCGA_LIHC\t0.72\t0.01\t0.02\n"
            "Internal_Discovery\t0.89\t0.001\t0.003\n"
            "Pooled_Meta\t0.81\t0.002\t0.004\n",
            encoding="utf-8",
        )
        r_bad = self._run_cli("audit-tables", "--results-dir", str(rdir))
        self.assertEqual(r_bad.returncode, 1)
        rules_bad = {f["rule"] for f in json.loads(r_bad.stdout)["findings"]}
        self.assertIn("ORPHAN_FRANKEN_TABLE", rules_bad)
        self.assertIn("MISSING_MULTIPLE_TESTING_FDR_COLUMN", rules_bad)
        self.assertIn("INVALID_FDR_BELOW_RAW_P", rules_bad)
        self.assertIn("SELF_POOLED_DISCOVERY_IN_META", rules_bad)

        # --require-fdr catches 2-row table without FDR
        d2 = self.root / "two_row"
        d2.mkdir()
        (d2 / "small_p.tsv").write_text("arm\tp_val\nA\t0.01\nB\t0.04\n", encoding="utf-8")
        r_req = self._run_cli("audit-tables", "--results-dir", str(d2), "--require-fdr")
        self.assertEqual(r_req.returncode, 1)
        self.assertIn("MISSING_MULTIPLE_TESTING_FDR_COLUMN", {f["rule"] for f in json.loads(r_req.stdout)["findings"]})

    def test_p9_04_cross_function_leakage_and_immortal_time_python_and_r(self) -> None:
        sdir = self.root / "lineage_bad"
        sdir.mkdir()
        (sdir / "leaky_surv.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "from sklearn.preprocessing import StandardScaler\n"
            "from sklearn.model_selection import LeaveOneGroupOut\n"
            "from lifelines import CoxPHFitter, KaplanMeierFitter\n"
            "def prep_features(X):\n"
            "    return StandardScaler().fit_transform(X)\n"
            "X_scaled = prep_features(X_raw)\n"
            "lopo = LeaveOneGroupOut()\n"
            "for tr, te in lopo.split(X_scaled, y, groups):\n"
            "    pass\n"
            "cph = CoxPHFitter()\n"
            "cph.fit(df, duration_col='os_time', event_col='status', formula='on_tx_response + age')\n"
            "kmf = KaplanMeierFitter()\n"
            "for grp, sub in df.groupby('pb2_responder'):\n"
            "    kmf.fit(sub['os_time'], event_observed=sub['status'])\n",
            encoding="utf-8",
        )
        (sdir / "leaky_surv.R").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "library(survival)\n"
            "library(caret)\n"
            "prep_r <- function(mat) {\n"
            "    prcomp(mat, scale. = TRUE)\n"
            "}\n"
            "pca_all <- prep_r(expr_mat)\n"
            "folds <- createFolds(pca_all, k = 5)\n"
            "fit <- coxph(Surv(os_time, status) ~ month6_ctdna + age, data = clin_df)\n",
            encoding="utf-8",
        )
        res_ac = self._run_cli("audit-code", "--target-dir", str(sdir), "--strict", "--r-parser", "fallback")
        self.assertEqual(res_ac.returncode, 1)
        findings = json.loads(res_ac.stdout)["findings"]
        py_rules = {f["rule"] for f in findings if f["file"].endswith("leaky_surv.py")}
        r_rules = {f["rule"] for f in findings if f["file"].endswith("leaky_surv.R")}
        self.assertIn("CROSS_FUNCTION_PRE_SPLIT_LEAKAGE", py_rules)
        self.assertIn("IMMORTAL_TIME_SURVIVAL_BIAS", py_rules)
        self.assertIn("CROSS_FUNCTION_PRE_SPLIT_LEAKAGE", r_rules)
        self.assertIn("IMMORTAL_TIME_SURVIVAL_BIAS", r_rules)

        res_al = self._run_cli("audit-lineage", "--scripts-dir", str(sdir))
        self.assertEqual(res_al.returncode, 1)
        al_rules = {f["rule"] for f in json.loads(res_al.stdout)["findings"]}
        self.assertIn("CROSS_FUNCTION_PRE_SPLIT_LEAKAGE", al_rules)
        self.assertIn("IMMORTAL_TIME_SURVIVAL_BIAS", al_rules)

        # Clean landmark / counting-process / internal-split controls -> 0 findings
        clean_dir = self.root / "lineage_clean"
        clean_dir.mkdir()
        (clean_dir / "clean_surv.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "from lifelines import CoxPHFitter\n"
            "cph = CoxPHFitter()\n"
            "cph.fit(df, duration_col='time_from_post_landmark', event_col='status', formula='on_tx_response + age')\n"
            "cph.check_assumptions(df)\n",
            encoding="utf-8",
        )
        (clean_dir / "clean_surv.R").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "library(survival)\n"
            "fit <- coxph(Surv(tstart, tstop, status) ~ month6_ctdna + age, data = td_df)\n"
            "zph <- cox.zph(fit)\n",
            encoding="utf-8",
        )
        res_ok = self._run_cli("audit-code", "--target-dir", str(clean_dir), "--strict", "--r-parser", "fallback")
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout)

    def test_p9_05_canvas_vector_oracle_and_auto_confounder_stress_gate(self) -> None:
        # 1) Exact stdlib correlation & 2-group AUROC/MWU checks
        rho, rho_p = recompute_oracle._spearman_rho_p([1.0, 2.0, 3.0, 4.0, 5.0], [2.0, 4.0, 6.0, 8.0, 10.0])
        self.assertAlmostEqual(rho, 1.0, places=6)
        self.assertLess(rho_p, 0.01)

        auc_perfect, mwu_p = recompute_oracle._two_group_auroc_mwu_p([1.0, 2.0, 3.0, 4.0], [10.0, 11.0, 12.0, 13.0])
        self.assertAlmostEqual(auc_perfect, 1.0, places=6)
        self.assertLess(mwu_p, 0.05)

        # 2) Canvas-vector oracle: catch SILENT_OUTLIER_CLIPPING & PLOT_STAT_BAIT_AND_SWITCH
        bait_canvas = {
            "schema_version": "danqing.canvas_manifest.v2.0",
            "clipped_points_count": 2,
            "axes_geometries": [
                {
                    "ax_id": "panel_a",
                    "ax_strings": ["AUROC = 0.89, MWU p = 0.002"],
                    "scatter_series": [
                        {"points": [[0.0, 1.0], [0.0, 3.0], [0.0, 5.0], [0.0, 7.0]]},
                        {"points": [[1.0, 1.0], [1.0, 3.0], [1.0, 5.0], [1.0, 7.0]]},
                    ],
                },
                {
                    "ax_id": "panel_b",
                    "ax_strings": ["Spearman rho = 0.85, p = 0.001"],
                    "scatter_series": [
                        {"points": [[1.0, 4.0], [2.0, 1.0], [3.0, 4.0], [4.0, 1.0], [5.0, 3.0]]},
                    ],
                },
            ],
        }
        c_findings = recompute_oracle.audit_canvas_manifest_vectors(bait_canvas, "fig1.canvas.json")
        c_rules = {f["rule"] for f in c_findings}
        self.assertIn("SILENT_OUTLIER_CLIPPING", c_rules)
        self.assertIn("PLOT_STAT_BAIT_AND_SWITCH", c_rules)

        clean_canvas = {
            "schema_version": "danqing.canvas_manifest.v2.0",
            "clipped_points_count": 0,
            "axes_geometries": [
                {
                    "ax_id": "panel_a",
                    "ax_strings": ["AUROC = 1.00, MWU p = 0.0286"],
                    "scatter_series": [
                        {"points": [[0.0, 1.0], [0.0, 2.0], [0.0, 3.0], [0.0, 4.0]]},
                        {"points": [[1.0, 10.0], [1.0, 11.0], [1.0, 12.0], [1.0, 13.0]]},
                    ],
                }
            ],
        }
        self.assertEqual(recompute_oracle.audit_canvas_manifest_vectors(clean_canvas, "clean.canvas.json"), [])

        # 3) Auto-confounder stress gate + export-evidence-pack v2.0 + UNDISCLOSED_CONFOUNDER_FRAGILITY
        proj = self.root / "conf_proj"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "ConfP9", "--unit-of-inference", "patient")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        # Outcome perfectly driven by batch/site imbalance rather than arm
        unit_tsv = proj / "results" / "unit_data.tsv"
        unit_tsv.write_text(
            "unit_id\tarm\tsite\tage\tscore\n"
            "U1\tctrl\tA\t50\t1.0\n"
            "U2\tctrl\tA\t52\t1.2\n"
            "U3\tctrl\tA\t54\t1.1\n"
            "U4\tctrl\tB\t51\t5.0\n"
            "U5\ttrt\tB\t53\t5.1\n"
            "U6\ttrt\tB\t55\t5.2\n"
            "U7\ttrt\tB\t57\t4.9\n"
            "U8\ttrt\tA\t56\t1.3\n",
            encoding="utf-8",
        )
        (proj / "results" / "summary.tsv").write_text("metric\tval\texact_p\tadj_p\neff\t2.05\t0.02\t0.02\n", encoding="utf-8")
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_S\tresults/summary.tsv\tmetric == 'eff'\tval\tvalue\t2.05\t0.01\tpatient\tok\n",
            encoding="utf-8",
        )
        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--unit-table", str(unit_tsv),
            "--confounder-cols", "site,age",
            "--outcome-col", "score",
            "--output", str(bundle_p),
        )
        self.assertEqual(exp.returncode, 0, exp.stdout + exp.stderr)
        bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
        self.assertEqual(bundle["schema_version"], "gewu.evidence_bundle.v2.0")
        self.assertTrue(bundle["confounder_stress"]["confounder_fragile"])
        self.assertTrue(bundle["claims"][0]["confounder_fragile"])

        # Undisclosed fragility in prose must FAIL with UNDISCLOSED_CONFOUNDER_FRAGILITY
        bad_md = proj / "bad_conf.md"
        bad_md.write_text("Primary score={{CLAIM:CLM_S:.2f}} is confounder-independent.\n", encoding="utf-8")
        v_bad = self._run_cli("verify-evidence-binding", "--bundle", str(bundle_p), "--repo-root", str(proj), "--template", str(bad_md))
        self.assertEqual(v_bad.returncode, 1)
        self.assertIn("UNDISCLOSED_CONFOUNDER_FRAGILITY", {d["rule"] for d in json.loads(v_bad.stdout)["defects"]})

        # Disclosed caveat passes
        good_md = proj / "good_conf.md"
        good_md.write_text("Primary score={{CLAIM:CLM_S:.2f}} attenuated after site covariate adjustment (limitation).\n", encoding="utf-8")
        v_ok = self._run_cli("verify-evidence-binding", "--bundle", str(bundle_p), "--repo-root", str(proj), "--template", str(good_md))
        self.assertEqual(v_ok.returncode, 0, v_ok.stdout)

    def test_p9_06_zero_unbound_stat_deck_nulls_and_kernel_release_seal(self) -> None:
        proj = self.root / "seal_proj"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "SealP9", "--unit-of-inference", "mouse")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "metrics.tsv").write_text(
            "metric\tval\texact_p\tadj_p\n"
            "auroc_main\t0.812\t0.004\t0.012\n"
            "treg_null\t0.140\t0.243\t0.243\n",
            encoding="utf-8",
        )
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_AUC\tresults/metrics.tsv\tmetric == 'auroc_main'\tval\tvalue\t0.812\t0.001\tmouse\tprimary\n"
            "CLM_NULL\tresults/metrics.tsv\tmetric == 'treg_null'\tadj_p\tvalue\t0.243\t0.001\tmouse\tnull fcgr4\n",
            encoding="utf-8",
        )
        nulls_p = proj / "00_governance" / "nulls.json"
        nulls_p.write_text(
            json.dumps([{"finding_id": "NULL-001", "claim_id": "CLM_NULL", "required_keywords": ["Fcgr4"], "mandatory_disclosure": True}]),
            encoding="utf-8",
        )
        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        cid_author = "conv_author_111"
        cid_sealer = "conv_sealer_222"

        exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--null-findings-json", str(nulls_p),
            "--schema-version", "v2.0",
            "--output", str(bundle_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": cid_author},
        )
        self.assertEqual(exp.returncode, 0, exp.stdout + exp.stderr)
        bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
        self.assertEqual(bundle["producer"]["author_session_fp"], evidence_pack.session_fp(cid_author))

        # Deck missing mandatory null + containing unbound raw statistic must FAIL
        bad_deck = proj / "bad_deck"
        (bad_deck / "notes").mkdir(parents=True)
        (bad_deck / "notes" / "slide_01_notes.txt").write_text(
            "Our model achieved AUROC = 0.91 and HR = 3.45.\n",
            encoding="utf-8",
        )
        r_bad_deck = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--deck-dirs", str(bad_deck),
        )
        self.assertEqual(r_bad_deck.returncode, 1)
        d_rules = {d["rule"] for d in json.loads(r_bad_deck.stdout)["defects"]}
        self.assertIn("MANDATORY_NULL_CLAIM_OMITTED", d_rules)
        self.assertIn("MANDATORY_NULL_KEYWORD_OMITTED", d_rules)
        self.assertIn("UNBOUND_RAW_STATISTIC", d_rules)

        # Clean deck with bound claims, exemptions (FDR < 0.05, HR = 1.0, [@smith2024]), and clean canvas
        clean_deck = proj / "clean_deck"
        (clean_deck / "notes").mkdir(parents=True)
        (clean_deck / "figures").mkdir(parents=True)
        (clean_deck / "notes" / "slide_01_notes.txt").write_text(
            "Primary AUROC = 0.812 (significance threshold FDR < 0.05; null reference HR = 1.0). "
            "Prior cohort reported AUROC = 0.77 [@smith2024]. "
            "Null Fcgr4 finding {{CLAIM:CLM_NULL:.3f}} had FDR = 0.243.\n",
            encoding="utf-8",
        )
        (clean_deck / "figures" / "fig1.canvas.json").write_text(
            json.dumps(
                {
                    "schema_version": "danqing.canvas_manifest.v2.0",
                    "claim_handles": [{"claim_id": "CLM_AUC", "value": 0.812}],
                    "canvas_strings": ["Cohort AUROC = 0.812"],
                }
            ),
            encoding="utf-8",
        )
        seal_p = proj / "00_governance" / "release_seal.v2.json"

        # Missing CID -> MISSING_RUNTIME_CONVERSATION_ID
        r_nocid = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--deck-dirs", str(clean_deck),
            "--emit-release-seal", str(seal_p),
            clear_env=("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_PARENT_CONVERSATION_ID"),
        )
        self.assertEqual(r_nocid.returncode, 1)
        self.assertIn("MISSING_RUNTIME_CONVERSATION_ID", {d["rule"] for d in json.loads(r_nocid.stdout)["defects"]})
        self.assertFalse(seal_p.exists())

        # Same session -> SAME_SESSION_SELF_CERTIFICATION
        r_same = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--deck-dirs", str(clean_deck),
            "--emit-release-seal", str(seal_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": cid_author},
        )
        self.assertEqual(r_same.returncode, 1)
        self.assertIn("SAME_SESSION_SELF_CERTIFICATION", {d["rule"] for d in json.loads(r_same.stdout)["defects"]})
        self.assertFalse(seal_p.exists())

        # Non-auditor child sharing parent conversation -> SAME_SESSION_SELF_CERTIFICATION
        r_child = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--deck-dirs", str(clean_deck),
            "--emit-release-seal", str(seal_p),
            env_overrides={
                "ANTIGRAVITY_CONVERSATION_ID": "child_worker_333",
                "ANTIGRAVITY_PARENT_CONVERSATION_ID": cid_author,
                "GEWU_AGENT_ROLE": "builder",
            },
        )
        self.assertEqual(r_child.returncode, 1)
        self.assertIn("SAME_SESSION_SELF_CERTIFICATION", {d["rule"] for d in json.loads(r_child.stdout)["defects"]})

        # Distinct sealer session + passing Wenshu Ship-Gate -> RELEASE-SEALED
        sg_p9 = proj / "00_governance" / "WENSHU_DECK_SHIP_GATE.json"
        sg_p9_obj = {
            "schema_version": "wenshu.ship_gate.v1.0",
            "status": "SHIP-GATE-PASSED",
            "verdict": "SHIP-GATE-PASSED",
            "passed": True,
            "unsafe_draft": False,
            "critical_count": 0,
            "high_count": 0,
            "created_at_utc": "2099-01-01T00:00:00Z",
        }
        sg_p9_obj["report_sha256"] = evidence_pack.canonical_payload_sha256(sg_p9_obj, "report_sha256")
        sg_p9.write_text(json.dumps(sg_p9_obj), encoding="utf-8")
        r_seal = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--deck-dirs", str(clean_deck),
            "--emit-release-seal", str(seal_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": cid_sealer},
        )
        self.assertEqual(r_seal.returncode, 0, r_seal.stdout + r_seal.stderr)
        self.assertTrue(seal_p.exists())
        seal_obj = json.loads(seal_p.read_text(encoding="utf-8"))
        self.assertEqual(seal_obj["schema_version"], "gewu.release_seal.v2.0")
        self.assertEqual(seal_obj["status"], "RELEASE-SEALED")
        self.assertEqual(
            evidence_pack.canonical_payload_sha256(seal_obj, "seal_sha256"),
            seal_obj["seal_sha256"],
        )

        # audit-verdict --enforce-runtime-isolation
        verdict_p = proj / "00_governance" / "verdict.md"
        verdict_p.write_text(
            f"author_session_id: `{cid_author}`\n\n"
            "## Fatal Flaws\nNone.\n\n## Verification Evidence\n`results/metrics.tsv` `CLAIM:CLM_AUC`\n\n## Verdict\n**CLAIMS-VERIFIED**.\n",
            encoding="utf-8",
        )
        av_same = self._run_cli(
            "audit-verdict",
            "--verdict", str(verdict_p),
            "--roots", str(proj),
            "--ledger", str(proj / "00_governance" / "CLAIMS_LEDGER.tsv"),
            "--enforce-runtime-isolation",
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": cid_author},
        )
        self.assertEqual(av_same.returncode, 1)
        self.assertIn("SAME_SESSION_SELF_CERTIFICATION", {d["rule"] for d in json.loads(av_same.stdout)["defects"]})

        av_ok = self._run_cli(
            "audit-verdict",
            "--verdict", str(verdict_p),
            "--roots", str(proj),
            "--ledger", str(proj / "00_governance" / "CLAIMS_LEDGER.tsv"),
            "--enforce-runtime-isolation",
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": cid_sealer},
        )
        self.assertEqual(av_ok.returncode, 0, av_ok.stdout)

    def test_p9_07_subcommand_count_26_and_version_150_and_doc_budget(self) -> None:
        parser = gewu_cli.build_parser()
        sub_actions = [a for a in parser._actions if getattr(a, "choices", None) is not None]
        self.assertEqual(len(sub_actions[0].choices), 28)
        self.assertLess((REPO_ROOT / "rules" / "AGENTS.md").stat().st_size, 5120)
        self.assertEqual(json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"], "3.2.1")


if __name__ == "__main__":
    unittest.main()
