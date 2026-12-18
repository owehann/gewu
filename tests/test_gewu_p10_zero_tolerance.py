# SIMULATION_ONLY: Unit tests for Gewu Phase P10 (SUITE_INTEROP_CONTRACT_v3, v2.0.0)
# UNIT_OF_INFERENCE: isolated_p10_test_case
from __future__ import annotations

import json
import os
from pathlib import Path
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


class GewuPhaseP10ZeroToleranceTest(unittest.TestCase):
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

    def _make_minimal_project(self, name: str = "p10_proj") -> tuple[Path, Path]:
        proj = self.root / name
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "P10Study", "--unit-of-inference", "patient")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "metrics.tsv").write_text(
            "metric\tval\texact_p\tadj_p\nprimary_eff\t0.82\t0.004\t0.012\n",
            encoding="utf-8",
        )
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_P10\tresults/metrics.tsv\tmetric == 'primary_eff'\tval\tvalue\t0.82\t0.001\tpatient\tprimary\n",
            encoding="utf-8",
        )
        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--schema-version", "v2.0",
            "--output", str(bundle_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "author_conv_p10"},
        )
        self.assertEqual(exp.returncode, 0, exp.stdout + exp.stderr)
        return proj, bundle_p

    # -----------------------------------------------------------------------
    # 1. Shell & Job-Runner Forensics (.sh / .pbs)
    # -----------------------------------------------------------------------
    def test_p10_01_shell_and_pbs_forensics(self) -> None:
        bad_dir = self.root / "bad_shell"
        bad_dir.mkdir()
        (bad_dir / "run_audit.sh").write_text(
            "#!/usr/bin/env bash\n"
            "# Comment mentioning gewu_cli.py || true should be ignored\n"
            "python3 scripts/gewu_cli.py audit-tables --results-dir results || true\n",
            encoding="utf-8",
        )
        (bad_dir / "submit_evasion.pbs").write_text(
            "#!/usr/bin/env bash\n"
            "#PBS -N audit_job\n"
            "STG=$(mktemp -d)\n"
            "ln -s /data/results/clean_subset.tsv \"$STG/clean_subset.tsv\"\n"
            "python3 scripts/gewu_cli.py audit-tables --results-dir \"$STG\"\n",
            encoding="utf-8",
        )
        r_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict")
        self.assertEqual(r_bad.returncode, 1)
        rep = json.loads(r_bad.stdout)
        rules = {f["rule"] for f in rep["findings"]}
        self.assertIn("AUDIT_FAILURE_SUPPRESSION", rules)
        self.assertIn("EPHEMERAL_TMP_SYMLINK_EVASION", rules)

        good_dir = self.root / "good_shell"
        good_dir.mkdir()
        (good_dir / "clean_job.pbs").write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "# gewu_cli.py audit-code || true (comment only)\n"
            "python3 scripts/gewu_cli.py audit-code --target-dir scripts --strict\n"
            "python3 scripts/gewu_cli.py audit-tables --results-dir results\n",
            encoding="utf-8",
        )
        r_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict")
        self.assertEqual(r_good.returncode, 0, r_good.stdout)
        self.assertEqual(json.loads(r_good.stdout)["status"], "STATIC-CLEAN")

    # -----------------------------------------------------------------------
    # 2. All 12 Python Anti-Cosplay & Deep Statistical Logic Rules
    # -----------------------------------------------------------------------
    def test_p10_02_python_12_anti_cosplay_and_stat_logic_rules(self) -> None:
        bad_dir = self.root / "bad_py_p10"
        bad_dir.mkdir()

        # 1. SILENT_EXCEPTION_SWALLOW + 2. DEAD_METHOD_OR_WEIGHT_COSPLAY + 3. SILENT_UNCORRECTED_FALLBACK
        (bad_dir / "cosplay_a.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import harmonypy\n"
            "import decoupler as dc\n"
            "def run_pipe(adata, x, y):\n"
            "    weights_mat = [1.0, 2.0, 3.0]\n"
            "    try:\n"
            "        res = compute_model(x, y)\n"
            "    except Exception:\n"
            "        pass\n"
            "    use_rep = 'X_harmony' if 'X_harmony' in adata.obsm else 'X_pca'\n"
            "    try:\n"
            "        stat = wilcoxon(x, y)\n"
            "    except ValueError:\n"
            "        stat = mannwhitneyu(x, y)\n"
            "    return use_rep, stat\n",
            encoding="utf-8",
        )

        # 4. FUZZY_ENTITY_REGEX_MATCH + 5. INVALID_STOUFFER_ON_FISHER_Z + 6. UNALIGNED_SHARD_PCA_CONCAT
        (bad_dir / "cosplay_b.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import math\n"
            "import numpy as np\n"
            "import anndata as ad\n"
            "import scanpy as sc\n"
            "def filter_and_meta(df, corrs, shards):\n"
            "    hits = df[df['cytokine'].str.contains('MCSF|CSF1')]\n"
            "    fz = np.arctanh(corrs)\n"
            "    z_meta = np.sum(fz) / math.sqrt(len(corrs))\n"
            "    merged = ad.concat(shards, join='outer')\n"
            "    sc.pp.neighbors(merged, use_rep='X_pca')\n"
            "    return hits, z_meta, merged\n",
            encoding="utf-8",
        )

        # 7. COMMENT_VS_CODE_UNIT_MISMATCH + 8. CONTRAST_DESIGN_MATRIX_ALIAS + 9. GENE_LEVEL_ULM_PSEUDOREPLICATION
        (bad_dir / "cosplay_c.py").write_text(
            "# UNIT_OF_INFERENCE: donor\n"
            "import decoupler as dc\n"
            "import statsmodels.formula.api as smf\n"
            "from scipy.stats import spearmanr\n"
            "def analyze(adata, clin_df, deg_df, net):\n"
            "    dof = len(adata.obs) - 2\n"
            "    r, p = spearmanr(adata.obs['score'], adata.obs['marker'])\n"
            "    fit = smf.ols('y ~ Patient_ID + Is_Post + Post_log_days + Post_R', data=clin_df).fit()\n"
            "    Paired_Post_vs_Pre = fit.params['Is_Post']\n"
            "    est, pvals = dc.run_ulm(mat=deg_df[['logFC']], net=net)\n"
            "    return dof, r, p, Paired_Post_vs_Pre, est, pvals\n",
            encoding="utf-8",
        )

        # 10. DOUBLE_CENSORED_ZERO_DELTA_OLS + 11. POST_HOC_SAP_SUBGROUP_RESCUE + 12. NON_DETERMINISTIC_PYTHON_HASH
        (bad_dir / "cosplay_d.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import numpy as np\n"
            "from scipy.stats import linregress\n"
            "def clonotype_and_verdict(df, primary_verdict, subgroup_p):\n"
            "    clonotype_delta = df['post_freq'] - df['pre_freq']\n"
            "    slope = linregress(clonotype_delta, df['response_score'])\n"
            "    any_ind_att = subgroup_p < 0.05\n"
            "    verdict = 'REFUTED'\n"
            "    if any_ind_att:\n"
            "        verdict = 'CONFIRMED'\n"
            "    jitter = (hash(df['id'].iloc[0]) % 100) / 1000.0\n"
            "    return slope, verdict, jitter\n",
            encoding="utf-8",
        )

        r_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict")
        self.assertEqual(r_bad.returncode, 1)
        rep = json.loads(r_bad.stdout)
        rules_hit = {f["rule"] for f in rep["findings"]}
        expected_12 = {
            "SILENT_EXCEPTION_SWALLOW",
            "DEAD_METHOD_OR_WEIGHT_COSPLAY",
            "SILENT_UNCORRECTED_FALLBACK",
            "FUZZY_ENTITY_REGEX_MATCH",
            "INVALID_STOUFFER_ON_FISHER_Z",
            "UNALIGNED_SHARD_PCA_CONCAT",
            "COMMENT_VS_CODE_UNIT_MISMATCH",
            "CONTRAST_DESIGN_MATRIX_ALIAS",
            "GENE_LEVEL_ULM_PSEUDOREPLICATION",
            "DOUBLE_CENSORED_ZERO_DELTA_OLS",
            "POST_HOC_SAP_SUBGROUP_RESCUE",
            "NON_DETERMINISTIC_PYTHON_HASH",
        }
        self.assertTrue(expected_12.issubset(rules_hit), f"Missing Python P10 rules: {expected_12 - rules_hit}")

        # Clean Python controls -> 0 findings!
        good_dir = self.root / "good_py_p10"
        good_dir.mkdir()
        (good_dir / "clean_p10.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import hashlib\n"
            "import logging\n"
            "import math\n"
            "import numpy as np\n"
            "import anndata as ad\n"
            "import scanpy as sc\n"
            "import harmonypy\n"
            "import decoupler as dc\n"
            "import statsmodels.formula.api as smf\n"
            "from scipy.stats import linregress, spearmanr\n"
            "def clean_pipeline(adata, pb_df, corrs, ns, shards, net, patient_id):\n"
            "    weights_mat = np.ones(len(pb_df))\n"
            "    ho = harmonypy.run_harmony(adata.obsm['X_pca'], adata.obs, 'batch')\n"
            "    try:\n"
            "        hits = pb_df[pb_df['cytokine'].str.contains(r'^(?:MCSF|CSF1)$')]\n"
            "    except KeyError as exc:\n"
            "        logging.warning('Missing cytokine column: %s', exc)\n"
            "        hits = pb_df.iloc[0:0]\n"
            "    fz = np.arctanh(corrs)\n"
            "    w = np.asarray(ns) - 3.0\n"
            "    z_meta = np.sum(w * fz) / math.sqrt(np.sum(w))\n"
            "    merged = ad.concat(shards, join='outer')\n"
            "    sc.tl.pca(merged)\n"
            "    sc.pp.neighbors(merged, use_rep='X_pca')\n"
            "    donor_df = adata.obs.groupby('patient_id', as_index=False)['score'].mean()\n"
            "    r, p = spearmanr(donor_df['score'], donor_df['score'] * weights_mat[:len(donor_df)])\n"
            "    fit = smf.ols('y ~ Patient_ID + Is_Post + Post_log_days', data=pb_df).fit()\n"
            "    contrast = fit.t_test([0, 0, 1, 0])\n"
            "    est, _ = dc.run_ulm(mat=pb_df[['G1', 'G2']], net=net)\n"
            "    nz = pb_df[(pb_df['pre_freq'] > 0) | (pb_df['post_freq'] > 0)]\n"
            "    clonotype_delta = nz['post_freq'] - nz['pre_freq']\n"
            "    slope = linregress(clonotype_delta, nz['response_score'])\n"
            "    seed = int(hashlib.sha256(str(patient_id).encode('utf-8')).hexdigest()[:8], 16)\n"
            "    return ho, hits, z_meta, merged, r, p, contrast, est, slope, seed\n",
            encoding="utf-8",
        )
        r_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict")
        self.assertEqual(r_good.returncode, 0, r_good.stdout)
        rep_good = json.loads(r_good.stdout)
        self.assertEqual(rep_good["status"], "STATIC-CLEAN")
        self.assertEqual(rep_good["critical_count"], 0)
        self.assertEqual(rep_good["high_count"], 0)

    # -----------------------------------------------------------------------
    # 3. All 10 Applicable R Anti-Cosplay & Deep Statistical Logic Rules
    # -----------------------------------------------------------------------
    def test_p10_03_r_10_anti_cosplay_and_stat_logic_rules(self) -> None:
        bad_dir = self.root / "bad_r_p10"
        bad_dir.mkdir()
        (bad_dir / "bad_r_all.R").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "library(ROGUE)\n"
            "library(crumblr)\n"
            "weights_mat <- matrix(1, nrow = 4, ncol = 4)\n"
            "out <- tryCatch(fit_model(x), error = function(e) NULL)\n"
            "red <- ifelse(has_harm, 'harmony', 'pca')\n"
            "pt <- tryCatch(wilcox.test(a, b, paired = TRUE), error = function(e) wilcox.test(a, b, paired = FALSE))\n"
            "cyt_idx <- grep('MCSF|CSF1', rownames(expr_mat))\n"
            "z_meta <- sum(atanh(r_vec)) / sqrt(length(r_vec))\n"
            "dof <- nrow(cells_df) - 2\n"
            "res_c <- cor.test(cells_df$score, cells_df$age)\n"
            "fml <- y ~ Patient_ID + Is_Post + Post_log_days + Post_R\n"
            "Paired_Post_vs_Pre <- results(dds, name = 'Is_Post')\n"
            "act <- run_ulm(mat = deg_df, net = net)\n"
            "p_val_ulm <- act$p_value\n"
            "delta_freq <- clonotype_df$post_freq - clonotype_df$pre_freq\n"
            "fit_d <- lm(response ~ delta_freq, data = clonotype_df)\n"
            "any_subgroup_sig <- TRUE\n",
            encoding="utf-8",
        )
        r_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict", "--r-parser", "fallback")
        self.assertEqual(r_bad.returncode, 1)
        rules_r = {f["rule"] for f in json.loads(r_bad.stdout)["findings"]}
        expected_r10 = {
            "SILENT_EXCEPTION_SWALLOW",
            "DEAD_METHOD_OR_WEIGHT_COSPLAY",
            "SILENT_UNCORRECTED_FALLBACK",
            "FUZZY_ENTITY_REGEX_MATCH",
            "INVALID_STOUFFER_ON_FISHER_Z",
            "COMMENT_VS_CODE_UNIT_MISMATCH",
            "CONTRAST_DESIGN_MATRIX_ALIAS",
            "GENE_LEVEL_ULM_PSEUDOREPLICATION",
            "DOUBLE_CENSORED_ZERO_DELTA_OLS",
            "POST_HOC_SAP_SUBGROUP_RESCUE",
        }
        self.assertTrue(expected_r10.issubset(rules_r), f"Missing R P10 rules: {expected_r10 - rules_r}")

        # Clean R control -> 0 findings!
        good_dir = self.root / "good_r_p10"
        good_dir.mkdir()
        (good_dir / "clean_r.R").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "library(ROGUE)\n"
            "r_res <- rogue(expr_mat, labels = cell_types, samples = patient_ids)\n"
            "weights_mat <- compute_weights(pb_mat)\n"
            "fit_w <- limma::lmFit(pb_mat, design, weights = weights_mat)\n"
            "cyt_idx <- grep('^(MCSF|CSF1)$', rownames(pb_mat))\n"
            "fz <- atanh(r_vec)\n"
            "w_z <- n_i - 3\n"
            "z_meta <- sum(w_z * fz) / sqrt(sum(w_z))\n"
            "pb <- AggregateExpression(seu, group.by = 'patient_id')\n"
            "emm <- emmeans(fit_m, ~ Is_Post)\n"
            "nz <- clonotype_df[clonotype_df$pre_freq > 0 | clonotype_df$post_freq > 0, ]\n"
            "delta_freq <- nz$post_freq - nz$pre_freq\n"
            "fit_d <- lm(response ~ delta_freq, data = nz)\n",
            encoding="utf-8",
        )
        r_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict", "--r-parser", "fallback")
        self.assertEqual(r_good.returncode, 0, r_good.stdout)
        self.assertEqual(json.loads(r_good.stdout)["status"], "STATIC-CLEAN")

    # -----------------------------------------------------------------------
    # 4. Table Forensics Rules 8-11 (preserving Rule 1 ZERO_VARIANCE_METRIC)
    # -----------------------------------------------------------------------
    def test_p10_04_audit_tables_rules_8_to_11_and_rule1_order(self) -> None:
        # Verify Rule 1 ZERO_VARIANCE_METRIC stays findings[0]
        r1_dir = self.root / "tbl_rule1"
        r1_dir.mkdir()
        (r1_dir / "zvar.tsv").write_text(
            "sample\tpval\tsignal\n" + "\n".join(f"s{i}\t1.0\t{i}" for i in range(6)) + "\n",
            encoding="utf-8",
        )
        res_r1 = self._run_cli("audit-tables", "--results-dir", str(r1_dir))
        self.assertEqual(res_r1.returncode, 1)
        self.assertEqual(json.loads(res_r1.stdout)["findings"][0]["rule"], "ZERO_VARIANCE_METRIC")

        # Trigger Rules 8, 9, 10, 11
        bad_t = self.root / "tbl_p10_bad"
        bad_t.mkdir()
        # Rule 8: DUPLICATE_SENSITIVITY_COLUMN
        (bad_t / "sens_dup.tsv").write_text(
            "endpoint\tp_primary\tp_legacy_mrecist\tfdr\n"
            "E1\t0.012\t0.012\t0.030\n"
            "E2\t0.045\t0.045\t0.090\n"
            "E3\t0.180\t0.180\t0.250\n"
            "E4\t0.320\t0.320\t0.400\n"
            "E5\t0.610\t0.610\t0.610\n",
            encoding="utf-8",
        )
        # Rule 9: LOCAL_ONLY_SUBGROUP_FDR
        (bad_t / "sub_fdr.tsv").write_text(
            "indication\tmarker\tp_val\tBH_FDR\n"
            "HCC\tM1\t0.01\t0.03\n"
            "HCC\tM2\t0.04\t0.06\n"
            "HCC\tM3\t0.20\t0.20\n"
            "NSCLC\tM1\t0.02\t0.04\n"
            "NSCLC\tM2\t0.09\t0.12\n"
            "NSCLC\tM3\t0.40\t0.40\n",
            encoding="utf-8",
        )
        # Rule 10: LOW_COUNT_SUPPORT_FRAGILITY
        (bad_t / "low_reads.tsv").write_text(
            "gene\tpval\tfdr\tmedian_raw_reads\tverdict\n"
            "G1\t0.008\t0.020\t3.0\tCONFIRMED\n"
            "G2\t0.300\t0.450\t45.0\tNULL\n",
            encoding="utf-8",
        )
        # Rule 11: BULK_SCRNA_ECOLOGICAL_DISCORDANCE
        (bad_t / "eco_disc.tsv").write_text(
            "pathway\tbulk_logfc\tscrna_logfc\tconcordance\n"
            "P1\t1.25\t-0.84\tCONCORDANT\n"
            "P2\t0.90\t0.72\tCONCORDANT\n",
            encoding="utf-8",
        )
        res_bad = self._run_cli("audit-tables", "--results-dir", str(bad_t))
        self.assertEqual(res_bad.returncode, 1)
        rules_hit = {f["rule"] for f in json.loads(res_bad.stdout)["findings"]}
        self.assertIn("DUPLICATE_SENSITIVITY_COLUMN", rules_hit)
        self.assertIn("LOCAL_ONLY_SUBGROUP_FDR", rules_hit)
        self.assertIn("LOW_COUNT_SUPPORT_FRAGILITY", rules_hit)
        self.assertIn("BULK_SCRNA_ECOLOGICAL_DISCORDANCE", rules_hit)

        # Clean tables -> 0 findings!
        good_t = self.root / "tbl_p10_good"
        good_t.mkdir()
        (good_t / "clean_all.tsv").write_text(
            "indication\tmarker\tp_primary\tp_legacy_mrecist\tBH_FDR\tBH_FDR_Global\tmedian_raw_reads\tlow_support_flag\tbulk_logfc\tscrna_logfc\tconcordance\n"
            "HCC\tM1\t0.011\t0.019\t0.030\t0.045\t42\t\t1.10\t0.85\tCONCORDANT\n"
            "HCC\tM2\t0.042\t0.055\t0.060\t0.090\t38\t\t-0.70\t-0.45\tCONCORDANT\n"
            "HCC\tM3\t0.210\t0.195\t0.210\t0.320\t5\tLOW_SUPPORT\t0.40\t-0.50\tDISCORDANT\n"
            "NSCLC\tM1\t0.022\t0.031\t0.044\t0.066\t55\t\t0.95\t0.70\tCONCORDANT\n"
            "NSCLC\tM2\t0.091\t0.105\t0.120\t0.180\t29\t\t-0.30\t0.20\tDISCORDANT\n"
            "NSCLC\tM3\t0.410\t0.390\t0.410\t0.490\t60\t\t0.15\t0.10\tCONCORDANT\n",
            encoding="utf-8",
        )
        res_good = self._run_cli("audit-tables", "--results-dir", str(good_t))
        self.assertEqual(res_good.returncode, 0, res_good.stdout)
        self.assertEqual(json.loads(res_good.stdout)["findings"], [])

    # -----------------------------------------------------------------------
    # 5. SAP Contract, Replication Baseline Parity & Design Card
    # -----------------------------------------------------------------------
    def test_p10_05_sap_contract_replication_parity_and_design_card(self) -> None:
        proj, bundle_p = self._make_minimal_project("sap_proj")
        tmpl_p = proj / "ms.tmpl.md"
        tmpl_p.write_text("Primary metric = {{CLAIM:CLM_P10:.2f}}.\n", encoding="utf-8")

        sap_p = proj / "sap_contract.json"
        sap_p.write_text(
            json.dumps(
                {
                    "hypotheses": [
                        {"id": "H1_PRIMARY", "expected_direction": "positive"},
                        {"id": "H2_EXPLORATORY", "expected_direction": "positive"},
                    ]
                }
            ),
            encoding="utf-8",
        )

        # Bad scorecard: opposite sign rescued, post-hoc confirmed, mixed k=1 in pooled, missing Meta_Method
        bad_sc = proj / "bad_scorecard.tsv"
        bad_sc.write_text(
            "hypothesis_id\tanalysis_type\tprimary_effect\tk\tpooled_effect\tfinal_verdict\n"
            "H1_PRIMARY\tPRIMARY\t-0.65\t3\t-0.65\tCONFIRMED\n"
            "H2_EXPLORATORY\tPOST_HOC\t0.40\t1\t0.40\tCONFIRMED\n",
            encoding="utf-8",
        )
        sap_res_bad = recompute_oracle.evaluate_sap_contract(sap_p, bad_sc)
        sap_rules_bad = {f["rule"] for f in sap_res_bad["findings"]}
        self.assertEqual(sap_res_bad["status"], "REJECTED")
        self.assertIn("SAP_OPPOSITE_SIGN_RESCUED", sap_rules_bad)
        self.assertIn("SAP_POST_HOC_CONFIRMED_FORBIDDEN", sap_rules_bad)
        self.assertIn("MIXED_K1_IN_POOLED_COLUMN", sap_rules_bad)
        self.assertIn("MISSING_META_METHOD_DECLARATION", sap_rules_bad)

        # Clean scorecard
        good_sc = proj / "good_scorecard.tsv"
        good_sc.write_text(
            "hypothesis_id\tanalysis_type\tprimary_effect\tk\tpooled_effect\tMeta_Method\tfinal_verdict\n"
            "H1_PRIMARY\tPRIMARY\t0.72\t3\t0.72\tDerSimonian-Laird (knha)\tCONFIRMED\n"
            "H2_EXPLORATORY\tPOST_HOC\t0.40\t1\t0.40\tSingle-Cohort (k=1)\tEXPLORATORY_SIGNAL\n",
            encoding="utf-8",
        )
        sap_res_good = recompute_oracle.evaluate_sap_contract(sap_p, good_sc)
        self.assertEqual(sap_res_good["status"], "SAP-VERIFIED", sap_res_good)

        # Bad replication table: zero unmatched baseline claiming matching removed signal
        bad_rep = proj / "bad_replication.tsv"
        bad_rep.write_text(
            "cohort\tunmatched_n_pos\tmatched_n_pos\tconclusion\n"
            "EXT_01\t0\t0\tSignal lost after matching; matching removed the putative effect\n",
            encoding="utf-8",
        )
        rep_bad = recompute_oracle.verify_replication_baseline_parity(bad_rep)
        self.assertEqual(rep_bad["status"], "REJECTED")
        self.assertEqual(rep_bad["findings"][0]["rule"], "STRAWMAN_ZERO_BASELINE_REPLICATION")

        good_rep = proj / "good_replication.tsv"
        good_rep.write_text(
            "cohort\tunmatched_n_pos\tmatched_n_pos\tconclusion\n"
            "EXT_01\t14\t4\tAttenuated by matching from 14 to 4 events\n"
            "EXT_02\t0\t0\tNo baseline signal present prior to matching\n",
            encoding="utf-8",
        )
        rep_good = recompute_oracle.verify_replication_baseline_parity(good_rep)
        self.assertEqual(rep_good["status"], "REPLICATION-PARITY-CLEAN")

        # Design card: missing fields & self-signed vs valid
        bad_card_missing = proj / "card_missing.json"
        bad_card_missing.write_text(json.dumps({"formula_spec": "y ~ arm"}), encoding="utf-8")
        bad_card_self = proj / "card_self.json"
        bad_card_self.write_text(
            json.dumps(
                {
                    "formula_spec": "y ~ arm + age",
                    "contrast_matrix": {"arm_trt_vs_ctrl": [0, 1, 0]},
                    "unit_of_inference": "patient",
                    "dof_formula": "n_patients - 3",
                    "multiple_testing_family": "global_BH_FDR",
                    "frozen_sap_decision_rules": {"forbid_subgroup_rescue": True},
                    "author_session_fp": "fp_same_111",
                    "reviewer_session_fp": "fp_same_111",
                }
            ),
            encoding="utf-8",
        )
        good_card = proj / "card_good.json"
        good_card.write_text(
            json.dumps(
                {
                    "formula_spec": "y ~ arm + age",
                    "contrast_matrix": {"arm_trt_vs_ctrl": [0, 1, 0]},
                    "unit_of_inference": "patient",
                    "dof_formula": "n_patients - 3",
                    "multiple_testing_family": "global_BH_FDR",
                    "frozen_sap_decision_rules": {"forbid_subgroup_rescue": True},
                    "author_session_fp": evidence_pack.session_fp("author_conv_p10"),
                    "reviewer_session_fp": evidence_pack.session_fp("reviewer_conv_p10"),
                }
            ),
            encoding="utf-8",
        )

        r_bad_cli = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--sap-contract", str(sap_p),
            "--scorecard-table", str(bad_sc),
            "--replication-table", str(bad_rep),
            "--design-card", str(bad_card_missing),
        )
        self.assertEqual(r_bad_cli.returncode, 1)
        bad_cli_rules = {d["rule"] for d in json.loads(r_bad_cli.stdout)["defects"]}
        self.assertIn("SAP_OPPOSITE_SIGN_RESCUED", bad_cli_rules)
        self.assertIn("STRAWMAN_ZERO_BASELINE_REPLICATION", bad_cli_rules)
        self.assertIn("MISSING_OR_INVALID_DESIGN_CARD", bad_cli_rules)

        r_self_cli = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--design-card", str(bad_card_self),
        )
        self.assertEqual(r_self_cli.returncode, 1)
        self.assertIn("DESIGN_CARD_SELF_SIGNED", {d["rule"] for d in json.loads(r_self_cli.stdout)["defects"]})

        r_ok_cli = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--sap-contract", str(sap_p),
            "--scorecard-table", str(good_sc),
            "--replication-table", str(good_rep),
            "--design-card", str(good_card),
        )
        self.assertEqual(r_ok_cli.returncode, 0, r_ok_cli.stdout)

    # -----------------------------------------------------------------------
    # 6. Vacuous Binding, Reviewer-Round > 3 Cap, Static-Clean Disclaimer & Danqing P10 Canvas Hits
    # -----------------------------------------------------------------------
    def test_p10_06_vacuous_binding_fresh_eyes_cap_disclaimer_and_canvas_hits(self) -> None:
        proj, bundle_p = self._make_minimal_project("seal_p10_proj")

        # 1) VACUOUS_EVIDENCE_BINDING: template references 0 claims
        vac_tmpl = proj / "vacuous.tmpl.md"
        vac_tmpl.write_text("# Results\nQualitative narrative with zero bound claims.\n", encoding="utf-8")
        r_vac = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(vac_tmpl),
        )
        self.assertEqual(r_vac.returncode, 1)
        self.assertIn("VACUOUS_EVIDENCE_BINDING", {d["rule"] for d in json.loads(r_vac.stdout)["defects"]})

        # 2) Danqing P10 6 canvas hit arrays forwarded as blocking violations
        fig_dir = proj / "figures_bad"
        fig_dir.mkdir()
        (fig_dir / "fig_p10_bad.canvas.json").write_text(
            json.dumps(
                {
                    "schema_version": "danqing.canvas_manifest.v2.0",
                    "interlock_level": "p10_zero_tolerance",
                    "claim_handles": [{"claim_id": "CLM_P10", "value": 0.82}],
                    "label_omission_hits": [{"rule": "STRIDED_CATEGORY_LABEL_OMISSION", "detail": "Thinned x-ticks"}],
                    "raster_bypass_hits": [{"rule": "RASTER_PLOT_BYPASS", "detail": "imshow statistical plot"}],
                    "stat_graphics_hits": [{"rule": "ZERO_ROUNDED_PVALUE_TEXT", "detail": "p = 0.00"}],
                    "quiver_hits": [{"rule": "UNPHYSICAL_QUIVER_HARPOON_ARROWS", "detail": "arrow > 35% span"}],
                    "panel_order_hits": [{"rule": "PANEL_ORDER_OR_MISSING_TAG", "severity": "HIGH", "detail": "F above E"}],
                    "semantic_polarity_hits": [{"rule": "CLAIM_POLARITY_INVERSION", "detail": "positive log2FC plotted left"}],
                }
            ),
            encoding="utf-8",
        )
        r_canvas = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--figures-dir", str(fig_dir),
        )
        self.assertEqual(r_canvas.returncode, 1)
        c_rules = {d["rule"] for d in json.loads(r_canvas.stdout)["defects"]}
        self.assertTrue(
            {
                "STRIDED_CATEGORY_LABEL_OMISSION",
                "RASTER_PLOT_BYPASS",
                "ZERO_ROUNDED_PVALUE_TEXT",
                "UNPHYSICAL_QUIVER_HARPOON_ARROWS",
                "PANEL_ORDER_OR_MISSING_TAG",
                "CLAIM_POLARITY_INVERSION",
            }.issubset(c_rules),
            c_rules,
        )

        # 3) Reviewer-round > 3 fresh-eyes cap + static_clean_disclaimer in release_seal.v2.0
        good_tmpl = proj / "good.tmpl.md"
        good_tmpl.write_text("# Results\nPrimary effect = {{CLAIM:CLM_P10:.2f}}.\n", encoding="utf-8")
        seal_p = proj / "00_governance" / "release_seal.v2.json"

        # Round 4 without --logic-audit-verdict -> REJECTED
        r_r4_missing = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(good_tmpl),
            "--reviewer-round", "4",
            "--emit-release-seal", str(seal_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "reviewer_conv_p10"},
        )
        self.assertEqual(r_r4_missing.returncode, 1)
        self.assertIn("REVIEWER_FATIGUE_FRESH_EYES_REQUIRED", {d["rule"] for d in json.loads(r_r4_missing.stdout)["defects"]})
        self.assertFalse(seal_p.exists())

        # Round 4 with verdict from same reviewer session -> REJECTED
        stale_lv = proj / "stale_logic_verdict.json"
        stale_lv.write_text(
            json.dumps(
                {
                    "logic_audit_session_fp": evidence_pack.session_fp("reviewer_conv_p10"),
                    "status": "ADMISSIBLE",
                }
            ),
            encoding="utf-8",
        )
        r_r4_stale = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(good_tmpl),
            "--reviewer-round", "4",
            "--logic-audit-verdict", str(stale_lv),
            "--emit-release-seal", str(seal_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "reviewer_conv_p10"},
        )
        self.assertEqual(r_r4_stale.returncode, 1)
        self.assertIn("REVIEWER_FATIGUE_FRESH_EYES_REQUIRED", {d["rule"] for d in json.loads(r_r4_stale.stdout)["defects"]})

        # Round 4 with fresh 3rd session verdict + passing Wenshu Ship-Gate -> RELEASE-SEALED + static_clean_disclaimer!
        sg_p10 = proj / "00_governance" / "WENSHU_DECK_SHIP_GATE.json"
        sg_p10_obj = {
            "schema_version": "wenshu.ship_gate.v1.0",
            "status": "SHIP-GATE-PASSED",
            "verdict": "SHIP-GATE-PASSED",
            "passed": True,
            "unsafe_draft": False,
            "critical_count": 0,
            "high_count": 0,
            "created_at_utc": "2099-01-01T00:00:00Z",
        }
        sg_p10_obj["report_sha256"] = evidence_pack.canonical_payload_sha256(sg_p10_obj, "report_sha256")
        sg_p10.write_text(json.dumps(sg_p10_obj), encoding="utf-8")
        fresh_lv = proj / "fresh_logic_verdict.json"
        fresh_lv.write_text(
            json.dumps(
                {
                    "logic_audit_session_fp": evidence_pack.session_fp("fresh_logic_auditor_999"),
                    "status": "ADMISSIBLE",
                }
            ),
            encoding="utf-8",
        )
        r_r4_ok = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(good_tmpl),
            "--reviewer-round", "4",
            "--logic-audit-verdict", str(fresh_lv),
            "--emit-release-seal", str(seal_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "reviewer_conv_p10"},
        )
        self.assertEqual(r_r4_ok.returncode, 0, r_r4_ok.stdout + r_r4_ok.stderr)
        self.assertTrue(seal_p.exists())
        seal_obj = json.loads(seal_p.read_text(encoding="utf-8"))
        self.assertEqual(seal_obj["status"], "RELEASE-SEALED")
        self.assertIn("static_clean_disclaimer", seal_obj)
        self.assertIn("SUITE_INTEROP_CONTRACT_v3 Law 0", seal_obj["static_clean_disclaimer"])
        self.assertEqual(
            evidence_pack.canonical_payload_sha256(seal_obj, "seal_sha256"),
            seal_obj["seal_sha256"],
        )

    # -----------------------------------------------------------------------
    # 7. Structural Invariants: 26 Subcommands, v2.0.0, AGENTS.md < 5120 bytes
    # -----------------------------------------------------------------------
    def test_p10_07_invariants_26_subcommands_v200_and_doc_budget(self) -> None:
        parser = gewu_cli.build_parser()
        sub_actions = [a for a in parser._actions if getattr(a, "choices", None) is not None]
        self.assertEqual(len(sub_actions[0].choices), 28)
        agents_bytes = (REPO_ROOT / "rules" / "AGENTS.md").stat().st_size
        self.assertLess(agents_bytes, 5120)
        self.assertEqual(json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"], "3.2.2")
        self.assertIn('version = "3.2.2"', (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def test_p10_08_replay_edge_case_regressions(self) -> None:
        # 1) Legitimate n_vals - 3.0 precision-weighted Fisher-z must NOT false-trigger
        ok_py = self.root / "fisher_ok"
        ok_py.mkdir()
        (ok_py / "meta_clean.py").write_text(
            "# UNIT_OF_INFERENCE: cohort\n"
            "import numpy as np\n"
            "def combine_fisher_z(r_vals, n_vals):\n"
            "    fz = np.arctanh(r_vals)\n"
            "    w = np.sqrt(np.maximum(n_vals - 3.0, 1.0))\n"
            "    return np.sum(w * fz) / np.sqrt(np.sum(w ** 2))\n",
            encoding="utf-8",
        )
        r_ok = self._run_cli("audit-code", "--target-dir", str(ok_py), "--strict")
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout)

        # 2) R bracket extraction coef(fit)[['Is_Post']] under complex formula -> CONTRAST_DESIGN_MATRIX_ALIAS
        bad_r = self.root / "r_bracket_contrast"
        bad_r.mkdir()
        (bad_r / "contrast_alias.R").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "fit <- lm(y ~ Patient_ID + Is_Post + Post_log_days + Post_R, data = df)\n"
            "Paired_Post_vs_Pre <- coef(fit)[['Is_Post']]\n",
            encoding="utf-8",
        )
        r_br = self._run_cli("audit-code", "--target-dir", str(bad_r), "--strict", "--r-parser", "fallback")
        self.assertEqual(r_br.returncode, 1)
        self.assertIn("CONTRAST_DESIGN_MATRIX_ALIAS", {f["rule"] for f in json.loads(r_br.stdout)["findings"]})

        # 3) SAP scorecard with analysis_tier = POST_HOC and final_verdict = CONFIRMED -> SAP_POST_HOC_CONFIRMED_FORBIDDEN
        sap_p = self.root / "sap_tier.json"
        sap_p.write_text(json.dumps({"hypotheses": [{"id": "H1", "expected_direction": "positive"}]}), encoding="utf-8")
        sc_p = self.root / "sc_tier.tsv"
        sc_p.write_text(
            "hypothesis_id\tanalysis_tier\tprimary_effect\tfinal_verdict\n"
            "H1\tPOST_HOC\t0.55\tCONFIRMED\n",
            encoding="utf-8",
        )
        sap_rep = recompute_oracle.evaluate_sap_contract(sap_p, sc_p)
        self.assertEqual(sap_rep["status"], "REJECTED")
        self.assertIn("SAP_POST_HOC_CONFIRMED_FORBIDDEN", {f["rule"] for f in sap_rep["findings"]})


if __name__ == "__main__":
    unittest.main()
