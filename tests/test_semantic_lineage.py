#!/usr/bin/env python3
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from semantic_lineage import audit_claim_code_lineage  # noqa: E402


class TestSemanticLineage(unittest.TestCase):
    def test_detects_method_disconnect_nan_fill_and_r_collinear_batch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / "scripts"
            sdir.mkdir()
            (sdir / "run_stats.py").write_text(
                "import pandas as pd\n"
                "from scipy.stats import ttest_ind\n"
                "def compute(df):\n"
                "    df = df.fillna(0)\n"
                "    return ttest_ind(df['a'], df['b'])\n",
                encoding="utf-8",
            )
            (sdir / "harmony_fix.R").write_text(
                "obj <- RunHarmony(obj, group.by.vars = 'Slide_ID')\n",
                encoding="utf-8",
            )
            ledger = root / "CLAIMS_LEDGER.tsv"
            ledger.write_text(
                "claim_id\tdescription\tscript_path\n"
                "C1\tGLMM mixed-effects model with BH-FDR across mice\trun_stats.py\n",
                encoding="utf-8",
            )
            rep = audit_claim_code_lineage(scripts_dir=sdir, ledger_path=ledger)
            self.assertEqual(rep["verdict"], "REJECTED")
            rules = {f["rule"] for f in rep["findings"]}
            self.assertIn("METHOD_CLAIM_CODE_DISCONNECT", rules)
            self.assertIn("SILENT_NAN_ZERO_FILL_DILUTION", rules)
            self.assertIn("R_COLLINEAR_BATCH_CORRECTION", rules)

    def test_clean_lineage_with_real_calls_and_annotations_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / "scripts"
            sdir.mkdir()
            (sdir / "run_glmm.R").write_text(
                "library(lme4)\n"
                "fit <- glmer(y ~ arm + (1 | sample_id), data = dat, family = binomial())\n"
                "padj <- p.adjust(pvals, method = 'BH')\n",
                encoding="utf-8",
            )
            (sdir / "counts_agg.py").write_text(
                "# INTENTIONAL_COUNT_ZERO_FILL: raw UMI count matrix missing spots\n"
                "mat = df.fillna(0)\n",
                encoding="utf-8",
            )
            ledger = root / "CLAIMS_LEDGER.tsv"
            ledger.write_text(
                "claim_id\tdescription\tscript_path\n"
                "C1\tGLMM mixed-effects logistic model with BH-FDR adjustment\trun_glmm.R\n",
                encoding="utf-8",
            )
            rep = audit_claim_code_lineage(scripts_dir=sdir, ledger_path=ledger)
            self.assertEqual(rep["verdict"], "STATIC-CLEAN", f"Unexpected findings: {rep['findings']}")
            self.assertEqual(rep["total_findings"], 0)


if __name__ == "__main__":
    unittest.main()
