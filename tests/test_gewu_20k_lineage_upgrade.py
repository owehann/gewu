#!/usr/bin/env python3
"""Unit tests for Gewu GOLD_CLASSIC_20K statistical norms and AST/dataflow lineage auditing."""
# UNIT_OF_INFERENCE: isolated_gewu_20k_test_case
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from semantic_lineage import audit_claim_code_lineage, load_gold_20k_stat_norms  # noqa: E402


class TestGewu20KLineageUpgrade(unittest.TestCase):
    def test_01_load_gold_20k_stat_norms_schema_and_counts(self) -> None:
        norms = load_gold_20k_stat_norms()
        self.assertGreaterEqual(int(norms.get("total_papers", 0)), 19000)
        self.assertGreaterEqual(int(norms.get("code_repo_papers", 0)), 1900)
        self.assertGreaterEqual(int(norms.get("tcga_papers", 0)), 2800)
        self.assertIn("ARCH1_MECHANISTIC", norms.get("by_archetype", {}))
        self.assertIn("ARCH3_CLINICAL", norms.get("by_archetype", {}))

    def test_02_catches_python_pseudoreplication_leakage_batch_and_exclusion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / "scripts"
            sdir.mkdir()
            (sdir / "bad_analysis.py").write_text(
                "import numpy as np\n"
                "import pandas as pd\n"
                "import scanpy as sc\n"
                "from scipy.stats import mannwhitneyu\n"
                "from sklearn.preprocessing import StandardScaler\n"
                "from sklearn.model_selection import train_test_split\n"
                "n_mice = 6\n"
                "def run_all(adata, df, X, y):\n"
                "    sub = df[df['mouse_id'] != 'Mouse_3']\n"
                "    sc.external.pp.harmony_integrate(adata, key='Treatment_Arm')\n"
                "    vals_a = adata.obs.loc[adata.obs['arm'] == 'Combo', 'score']\n"
                "    vals_b = adata.obs.loc[adata.obs['arm'] == 'IgG', 'score']\n"
                "    stat, p = mannwhitneyu(vals_a, vals_b)\n"
                "    scaler = StandardScaler()\n"
                "    X_s = scaler.fit_transform(X)\n"
                "    X_tr, X_te, y_tr, y_te = train_test_split(X_s, y, test_size=0.2)\n"
                "    return stat, p, X_tr, X_te\n",
                encoding="utf-8",
            )
            ledger = root / "CLAIMS_LEDGER.tsv"
            ledger.write_text(
                "claim_id\tdescription\tscript_path\n"
                "C1\tAcross N=8 mice, Cox proportional hazards and logistic regression with 5-fold cross-validation\tbad_analysis.py\n",
                encoding="utf-8",
            )
            rep = audit_claim_code_lineage(scripts_dir=sdir, ledger_path=ledger, archetype="ARCH3_CLINICAL")
            self.assertEqual(rep["verdict"], "REJECTED")
            rules = {f["rule"] for f in rep["findings"]}
            self.assertIn("PSEUDOREPLICATION_UNIT_MISMATCH", rules)
            self.assertIn("PY_COLLINEAR_BATCH_CORRECTION", rules)
            self.assertIn("DATAFLOW_PRE_SPLIT_LEAKAGE", rules)
            self.assertIn("SILENT_SAMPLE_EXCLUSION", rules)
            self.assertIn("SAMPLE_N_LINEAGE_MISMATCH", rules)
            self.assertIn("METHOD_CLAIM_CODE_DISCONNECT", rules)
            self.assertEqual(rep["extracted_sample_n_lineage"].get("bad_analysis.py"), [6])

    def test_03_catches_r_pseudoreplication_collinear_batch_and_silent_exclusion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / "scripts"
            sdir.mkdir()
            (sdir / "bad_seurat.R").write_text(
                "library(Seurat)\n"
                "sample_ids <- c('M1', 'M2', 'M3', 'M4')\n"
                "obj <- subset(obj, sample_id != 'M5')\n"
                "obj <- RunHarmony(obj, group.by.vars = 'Slide_ID')\n"
                "res <- FindMarkers(obj, ident.1 = 'Combo', ident.2 = 'IgG')\n"
                "df_cells <- obj" "@" "meta.data\n"
                "wt <- wilcox.test(df_cells$score ~ df_cells$arm)\n",
                encoding="utf-8",
            )
            ledger = root / "CLAIMS_LEDGER.tsv"
            ledger.write_text(
                "claim_id\tdescription\tscript_path\n"
                "C1\tIn N=8 mice, permutation test and DESeq2 pseudobulk analysis\tbad_seurat.R\n",
                encoding="utf-8",
            )
            rep = audit_claim_code_lineage(scripts_dir=sdir, ledger_path=ledger)
            self.assertEqual(rep["verdict"], "REJECTED")
            rules = {f["rule"] for f in rep["findings"]}
            self.assertIn("PSEUDOREPLICATION_UNIT_MISMATCH", rules)
            self.assertIn("R_COLLINEAR_BATCH_CORRECTION", rules)
            self.assertIn("SILENT_SAMPLE_EXCLUSION", rules)
            self.assertIn("SAMPLE_N_LINEAGE_MISMATCH", rules)
            self.assertIn("METHOD_CLAIM_CODE_DISCONNECT", rules)

    def test_04_clean_gold_standard_python_and_r_pass_via_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / "scripts"
            sdir.mkdir()
            (sdir / "clean_ml_survival.py").write_text(
                "import numpy as np\n"
                "from scipy.stats import mannwhitneyu\n"
                "from sklearn.pipeline import make_pipeline\n"
                "from sklearn.preprocessing import StandardScaler\n"
                "from sklearn.linear_model import LogisticRegression\n"
                "from sklearn.model_selection import StratifiedKFold, cross_val_score\n"
                "from statsmodels.stats.multitest import multipletests\n"
                "n_mice = 8\n"
                "def analyze(df_cells, X, y):\n"
                "    # PREREGISTERED_QC_EXCLUSION: empty low-count droplet filter\n"
                "    df_qc = df_cells[df_cells['sample_id'] != 'empty']\n"
                "    mouse_df = df_qc.groupby('sample_id', as_index=False)['score'].mean()\n"
                "    g1 = mouse_df.loc[:3, 'score']\n"
                "    g2 = mouse_df.loc[4:, 'score']\n"
                "    stat, p = mannwhitneyu(g1, g2)\n"
                "    _, padj, _, _ = multipletests([p], method='fdr_bh')\n"
                "    pipe = make_pipeline(StandardScaler(), LogisticRegression())\n"
                "    cv = StratifiedKFold(n_splits=4)\n"
                "    aucs = cross_val_score(pipe, X, y, cv=cv, scoring='roc_auc')\n"
                "    return stat, padj, aucs\n",
                encoding="utf-8",
            )
            (sdir / "clean_survival.R").write_text(
                "library(survival)\n"
                "library(DESeq2)\n"
                "sample_ids <- c('P1','P2','P3','P4','P5','P6','P7','P8')\n"
                "dds <- DESeqDataSetFromMatrix(countData = pb_counts, colData = pb_meta, design = ~ arm)\n"
                "fit <- coxph(Surv(time, status) ~ score + age, data = clin_df)\n"
                "zph <- cox.zph(fit)\n"
                "p_adj <- p.adjust(summary(fit)$coefficients[, 5], method = 'BH')\n",
                encoding="utf-8",
            )
            ledger = root / "CLAIMS_LEDGER.tsv"
            ledger.write_text(
                "claim_id\tdescription\tscript_path\n"
                "C1\tAcross N=8 mice, Mann-Whitney rank test with BH-FDR and logistic regression via stratified k-fold cross-validation\tclean_ml_survival.py\n"
                "C2\tIn N=8 patients, DESeq2 pseudobulk and Cox proportional hazards model with BH-FDR adjustment\tclean_survival.R\n",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "gewu_cli.py"),
                    "audit-lineage",
                    "--scripts-dir", str(sdir),
                    "--ledger", str(ledger),
                    "--archetype", "ARCH3_CLINICAL",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["verdict"], "STATIC-CLEAN")
            self.assertEqual(rep["critical_count"], 0)
            self.assertEqual(rep["high_count"], 0)
            self.assertEqual(rep["medium_count"], 0)
            self.assertTrue(rep["empirical_20k_norms_context"]["norms_loaded"])
            self.assertEqual(rep["empirical_20k_norms_context"]["archetype"], "ARCH3_CLINICAL")


if __name__ == "__main__":
    unittest.main()
