# UNIT_OF_INFERENCE: isolated_deck_evidence_binding_test
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"


class GewuDeckBindingTest(unittest.TestCase):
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

    def test_verify_evidence_binding_deck_dirs_catches_jargon_superseded_and_overclaim(self) -> None:
        proj = self.root / "proj"
        init_res = self._run_cli("init", "--project-dir", str(proj), "--project-name", "DeckProj", "--unit-of-inference", "mouse")
        self.assertEqual(init_res.returncode, 0, init_res.stdout + init_res.stderr)
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_1\tresults/metrics.tsv\tmetric == 'roi_score'\tval\tvalue\t0.6163\t0.001\tmouse\tok\n",
            encoding="utf-8",
        )
        (proj / "results" / "metrics.tsv").write_text("metric\tval\nroi_score\t0.6163\n", encoding="utf-8")
        sup_p = proj / "00_governance" / "superseded.json"
        sup_p.write_text(json.dumps(["Track 6", "0.6173"]), encoding="utf-8")

        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--superseded-identifiers-json", str(sup_p),
            "--output", str(bundle_p),
        )
        self.assertEqual(exp.returncode, 0, exp.stdout + exp.stderr)

        clean_deck = proj / "deck_clean"
        (clean_deck / "notes").mkdir(parents=True)
        (clean_deck / "figures").mkdir()
        (clean_deck / "notes" / "slide_01_notes.txt").write_text("Spatial association across N=8 mice yields 0.6163.\n", encoding="utf-8")
        (clean_deck / "figures" / "fig01.png.canvas.json").write_text(
            json.dumps({
                "schema_version": "danqing.canvas_manifest.v1.0",
                "claim_handles": [{"claim_id": "CLM_1", "value": 0.6163}],
                "canvas_strings": ["ROI-v2 Score: 0.6163"],
            }),
            encoding="utf-8",
        )
        ok = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--deck-dirs", str(clean_deck),
        )
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        dirty_deck = proj / "deck_dirty"
        (dirty_deck / "notes").mkdir(parents=True)
        (dirty_deck / "figures").mkdir()
        (dirty_deck / "notes" / "slide_01_notes.txt").write_text(
            "Track 6 shows causal mechanism of tumor shrinkage at 0.6173.\n",
            encoding="utf-8",
        )
        (dirty_deck / "figures" / "fig01.png.canvas.json").write_text(
            json.dumps({"schema_version": "danqing.canvas_manifest.v1.0", "canvas_strings": ["Panel A (Honest) Clean7"]}),
            encoding="utf-8",
        )
        bad = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--deck-dirs", str(dirty_deck),
        )
        self.assertEqual(bad.returncode, 1, bad.stdout)
        rep = json.loads(bad.stdout)
        rules = {d["rule"] for d in rep["defects"]}
        self.assertIn("SUPERSEDED_IDENTIFIER_LEAK", rules)
        self.assertIn("PUBLIC_INTERNAL_JARGON_LEAK", rules)
        self.assertIn("SCOPE_OVERCLAIM_VIOLATION", rules)


if __name__ == "__main__":
    unittest.main()
