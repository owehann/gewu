# SIMULATION_ONLY: Phase P7 unit tests for Manuscript Method-Code Alignment & Hyperparameter Drift reconciler.
# UNIT_OF_INFERENCE: isolated_p7_test_case
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import gewu_cli  # noqa: E402
from semantic_lineage import audit_claim_code_lineage  # noqa: E402


class GewuP7MethodCodeAlignmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_cli(self, *cli_args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "gewu_cli.py"), *cli_args],
            capture_output=True,
            text=True,
        )

    def test_p7_01_clean_matching_methods_and_hyperparams(self) -> None:
        sdir = self.root / "scripts"
        sdir.mkdir()
        (sdir / "train_model.py").write_text(
            "# UNIT_OF_INFERENCE: donor\n"
            "import torch\n"
            "import torch.nn as nn\n"
            "from sklearn.neighbors import NearestNeighbors\n"
            "from sklearn.linear_model import Lasso\n"
            "from statsmodels.stats.multitest import multipletests\n"
            "\n"
            "class FocalLoss(nn.Module):\n"
            "    def __init__(self, gamma=2.0, alpha=0.25):\n"
            "        super().__init__()\n"
            "\n"
            "class NTXentLoss(nn.Module):\n"
            "    pass\n"
            "\n"
            "def run_pipeline(X, y):\n"
            "    drop = nn.Dropout(p=0.25)\n"
            "    lr = 0.0001\n"
            "    n_perm = 1000\n"
            "    nn_graph = NearestNeighbors(n_neighbors=15)\n"
            "    reg = Lasso(alpha=0.1)\n"
            "    return drop, lr, n_perm, nn_graph, reg\n",
            encoding="utf-8",
        )
        (sdir / "de_analysis.R").write_text(
            "# UNIT_OF_INFERENCE: donor\n"
            "library(DESeq2)\n"
            "library(edgeR)\n"
            "dds <- DESeqDataSetFromMatrix(countData = mat, colData = coldata, design = ~ arm)\n"
            "dds <- DESeq(dds)\n"
            "dge <- calcNormFactors(DGEList(counts = mat), method = 'TMM')\n",
            encoding="utf-8",
        )

        ms_md = self.root / "manuscript_clean.md"
        ms_md.write_text(
            "# Introduction\n"
            "Background context.\n\n"
            "# STAR Methods\n"
            "## Deep Learning & Graph Construction\n"
            "We trained an encoder using NT-Xent contrastive loss and Focal Loss with a dropout rate of 0.25, "
            "L1 regularization via LASSO, and Adam at a learning rate of 1e-4. "
            "Spatial niches were modeled using a spatial kNN graph with k = 15 nearest neighbors.\n\n"
            "## Differential Expression & Normalization\n"
            "Counts underwent TMM normalization followed by DESeq2 pseudobulk testing, "
            "Benjamini-Hochberg BH-FDR correction, and 1000 permutations.\n\n"
            "# Results\n"
            "Mixed-effects GLMM was not used in this manuscript section.\n\n"
            "# References\n"
            "1. Cox proportional hazards benchmark paper.\n",
            encoding="utf-8",
        )

        rep = audit_claim_code_lineage(scripts_dir=sdir, manuscript_path=ms_md)
        self.assertEqual(rep["verdict"], "STATIC-CLEAN")
        self.assertEqual(rep["critical_count"], 0)
        self.assertEqual(rep["high_count"], 0)
        align = rep["manuscript_method_alignment"]
        self.assertTrue(align["checked"])
        self.assertEqual(align["manuscript_file"], "manuscript_clean.md")
        self.assertNotIn("/", align["manuscript_file"])
        self.assertGreater(align["methods_chars"], 100)
        self.assertEqual(align["disconnected_families"], [])
        self.assertEqual(align["hyperparam_drift_count"], 0)
        for fam in (
            "CONTRASTIVE_INFONCE_LOSS",
            "FOCAL_LOSS",
            "L1_LASSO_PENALTY",
            "DROPOUT_REGULARIZATION",
            "SCT_OR_TMM_NORMALIZATION",
            "SPATIAL_KNN_OR_DELAUNAY_GRAPH",
            "PSEUDOBULK_QLF_DESEQ2",
            "BH_FDR_CORRECTION",
        ):
            self.assertIn(fam, align["matched_families"])

        cli_res = self._run_cli("audit-lineage", "--scripts-dir", str(sdir), "--manuscript", str(ms_md))
        self.assertEqual(cli_res.returncode, 0, cli_res.stdout + cli_res.stderr)
        cli_rep = json.loads(cli_res.stdout)
        self.assertEqual(cli_rep["verdict"], "STATIC-CLEAN")
        self.assertTrue(cli_rep["manuscript_method_alignment"]["checked"])

    def test_p7_02_mismatched_methods_and_hyperparam_drift_api_and_cli(self) -> None:
        sdir = self.root / "scripts_mismatch"
        sdir.mkdir()
        (sdir / "baseline_model.py").write_text(
            "# UNIT_OF_INFERENCE: donor\n"
            "import torch.nn as nn\n"
            "from scipy.stats import ranksums\n"
            "\n"
            "criterion = nn.BCEWithLogitsLoss()\n"
            "dropout = nn.Dropout(p=0.5)\n"
            "n_perm = 100\n"
            "\n"
            "def eval_groups(a, b):\n"
            "    return ranksums(a, b)\n",
            encoding="utf-8",
        )

        ms_bad = self.root / "manuscript_mismatch.md"
        ms_bad.write_text(
            "# Methods\n"
            "We optimized a classifier with Focal Loss and a dropout rate of 0.25.\n"
            "Differential testing used DESeq2 pseudobulk modeling and 1000 permutations.\n",
            encoding="utf-8",
        )

        rep = audit_claim_code_lineage(scripts_dir=sdir, manuscript_path=ms_bad)
        self.assertEqual(rep["verdict"], "REJECTED")
        align = rep["manuscript_method_alignment"]
        self.assertTrue(align["checked"])
        self.assertEqual(align["manuscript_file"], "manuscript_mismatch.md")
        self.assertIn("FOCAL_LOSS", align["disconnected_families"])
        self.assertIn("PSEUDOBULK_QLF_DESEQ2", align["disconnected_families"])
        self.assertEqual(align["hyperparam_drift_count"], 2)

        rules = [(f["rule"], f["severity"]) for f in rep["findings"]]
        self.assertIn(("MANUSCRIPT_METHOD_CODE_DISCONNECT", "CRITICAL"), rules)
        self.assertIn(("HYPERPARAM_PROSE_CODE_DRIFT", "HIGH"), rules)

        serialized = json.dumps(rep)
        self.assertNotIn("/Users/", serialized)

        cli_res = self._run_cli("audit-lineage", "--scripts-dir", str(sdir), "--manuscript", str(ms_bad))
        self.assertEqual(cli_res.returncode, 1)
        cli_rep = json.loads(cli_res.stdout)
        self.assertEqual(cli_rep["verdict"], "REJECTED")
        cli_rules = {f["rule"] for f in cli_rep["findings"]}
        self.assertIn("MANUSCRIPT_METHOD_CODE_DISCONNECT", cli_rules)
        self.assertIn("HYPERPARAM_PROSE_CODE_DRIFT", cli_rules)

    def test_p7_03_negation_aware_and_latex_references_stripped(self) -> None:
        sdir = self.root / "scripts_neg"
        sdir.mkdir()
        (sdir / "simple_bce.py").write_text(
            "# UNIT_OF_INFERENCE: donor\n"
            "import torch.nn as nn\n"
            "criterion = nn.BCEWithLogitsLoss()\n",
            encoding="utf-8",
        )

        ms_tex = self.root / "manuscript_negated.tex"
        ms_tex.write_text(
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\section{Methods}\n"
            "We trained a standard binary cross-entropy classifier.\n"
            "We did not apply\n"
            "dropout regularization or focal loss.\n"
            "We used cross-entropy rather than InfoNCE contrastive loss, "
            "without L1 regularization, instead of DESeq2 pseudobulk modeling, "
            "and excluded SCTransform and Delaunay triangulation.\n"
            "\\section{Results}\n"
            "We compare against focal loss in discussion.\n"
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{lin} Focal Loss for Dense Object Detection.\n"
            "\\end{thebibliography}\n"
            "\\end{document}\n",
            encoding="utf-8",
        )

        rep = audit_claim_code_lineage(scripts_dir=sdir, manuscript_path=ms_tex)
        self.assertEqual(rep["verdict"], "STATIC-CLEAN", rep)
        align = rep["manuscript_method_alignment"]
        self.assertTrue(align["checked"])
        self.assertEqual(align["manuscript_file"], "manuscript_negated.tex")
        self.assertEqual(align["disconnected_families"], [])
        self.assertEqual(align["hyperparam_drift_count"], 0)

    def test_p7_04_subcommand_budget_26_and_skill_synergy(self) -> None:
        parser = gewu_cli.build_parser()
        sub_actions = [
            a
            for a in parser._actions
            if getattr(a, "choices", None) is not None and "audit-lineage" in a.choices
        ]
        self.assertEqual(len(sub_actions), 1)
        self.assertEqual(len(sub_actions[0].choices), 26)
        al_parser = sub_actions[0].choices["audit-lineage"]
        opt_strings = {opt for act in al_parser._actions for opt in act.option_strings}
        self.assertIn("--manuscript", opt_strings)

        ideate_p = REPO_ROOT / "skills" / "gewu-ideate" / "SKILL.md"
        forge_p = REPO_ROOT / "skills" / "gewu-method-forge" / "SKILL.md"
        self.assertLess(ideate_p.stat().st_size, 5120)
        self.assertLess(forge_p.stat().st_size, 5120)

        ideate_txt = ideate_p.read_text(encoding="utf-8")
        forge_txt = forge_p.read_text(encoding="utf-8")
        self.assertIn("falsified_priors[]", ideate_txt)
        self.assertIn("domain_kb.py", ideate_txt)
        self.assertIn("audit-lineage --scripts-dir", forge_txt)
        self.assertIn("--manuscript", forge_txt)
        self.assertIn("Method–Code Alignment", forge_txt)


if __name__ == "__main__":
    unittest.main()
