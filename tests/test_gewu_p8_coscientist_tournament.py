# SIMULATION_ONLY: End-to-end tests for Gewu Phase P8 6-Role AI Co-Scientist Hypothesis Tournament.
# UNIT_OF_INFERENCE: isolated_p8_tournament_test_case
from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_pack  # noqa: E402
import gewu_cli  # noqa: E402
import world_model  # noqa: E402


class GewuP8CoScientistTournamentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_gewu(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "gewu_cli.py"), *args],
            capture_output=True,
            text=True,
        )

    def _run_kb(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env.pop("GEWU_INSIGHTPRO_DB", None)
        env.pop("INSIGHTPRO_LIBRARY_DB", None)
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "domain_kb.py"), *args],
            capture_output=True,
            text=True,
            env=env,
        )

    def _seed_problem_and_falsified_prior(self, db: Path, domain: str = "spatial_immunology") -> None:
        r_init = self._run_gewu("world-init", "--db", str(db))
        self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)

        r_prob = self._run_kb(
            "add-problem",
            "--db", str(db),
            "--problem-id", "PROB_01",
            "--domain", domain,
            "--statement", "Why do spatial biomarker signatures diverge across multi-center cohorts?",
            "--source-dois", "10.1038/s41586-024-00010-1",
        )
        self.assertEqual(r_prob.returncode, 0, r_prob.stdout + r_prob.stderr)

        r_ins = self._run_kb(
            "add-insight",
            "--db", str(db),
            "--insight-id", "INS_FALSIFIED_01",
            "--domain", domain,
            "--problem-id", "PROB_01",
            "--claim-text", "Unnormalized bulk chemokine signature predicts checkpoint response",
            "--mechanism", "Chemokine transcript abundance",
            "--applicability-boundary", "Single-slide exploratory biopsy cohort",
            "--evidence-tier", "DESCRIPTIVE_OBSERVATIONAL",
            "--source-dois", "10.1038/s41586-024-00011-2",
            "--cite-check-verified",
        )
        self.assertEqual(r_ins.returncode, 0, r_ins.stdout + r_ins.stderr)

        r_rep = self._run_kb(
            "record-replication",
            "--db", str(db),
            "--insight-id", "INS_FALSIFIED_01",
            "--status", "FALSIFIED",
            "--notes", "Collapsed under unit-level specificity control",
        )
        self.assertEqual(r_rep.returncode, 0, r_rep.stdout + r_rep.stderr)

    def test_p8_01_reflection_3knife_vetoes_and_completeness_gate(self) -> None:
        db = self.root / "00_governance" / "research_world.sqlite"
        self._seed_problem_and_falsified_prior(db)

        # Knife 3: MECHANISTIC_OR_METHOD without falsification_simulation must reject (exit 1)
        r_inc = self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--hypothesis-id", "HYP_INCOMPLETE",
            "--domain", "spatial_immunology",
            "--category", "MECHANISTIC_OR_METHOD",
            "--title", "Spatial stromal barrier excludes lymphocytes",
            "--statement", "Fibrotic matrix density restricts effector lymphocyte infiltration",
        )
        self.assertEqual(r_inc.returncode, 1)
        self.assertEqual(json.loads(r_inc.stdout)["status"], "REJECTED")

        # Knife 3 bypass with --allow-incomplete succeeds
        r_inc_ok = self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--hypothesis-id", "HYP_INCOMPLETE_ALLOWED",
            "--domain", "spatial_immunology",
            "--category", "MECHANISTIC_OR_METHOD",
            "--title", "Preliminary stromal barrier concept",
            "--statement", "Matrix architecture correlates with lymphocyte exclusion",
            "--allow-incomplete",
        )
        self.assertEqual(r_inc_ok.returncode, 0, r_inc_ok.stdout + r_inc_ok.stderr)
        self.assertEqual(json.loads(r_inc_ok.stdout)["reflection_status"], "ELIGIBLE")

        # Knife 1: sub-assumption with status == FALSIFIED -> VETOED_SUB_ASSUMPTION
        r_k1 = self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--hypothesis-id", "HYP_BAD_PREMISE",
            "--domain", "spatial_immunology",
            "--category", "MECHANISTIC_OR_METHOD",
            "--title", "Mitotic index artifact",
            "--statement", "Elevated proliferation score drives response",
            "--sub-assumptions-json",
            json.dumps([{"premise": "Proliferation probe has zero background", "status": "FALSIFIED"}]),
            "--falsification-simulation", "Test correlation after matched baseline adjustment",
        )
        self.assertEqual(r_k1.returncode, 0, r_k1.stdout + r_k1.stderr)
        self.assertEqual(json.loads(r_k1.stdout)["reflection_status"], "VETOED_SUB_ASSUMPTION")

        # Knife 2: overlaps locally FALSIFIED prior (>= 0.45 Jaccard) without differentiation_note
        r_k2_veto = self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--hypothesis-id", "HYP_RECYCLED_PRIOR",
            "--domain", "spatial_immunology",
            "--category", "MECHANISTIC_OR_METHOD",
            "--title", "Unnormalized bulk chemokine signature",
            "--statement", "Unnormalized bulk chemokine signature predicts checkpoint response",
            "--mechanism-tags", "chemokine,transcript",
            "--falsification-simulation", "Evaluate on held-out multi-center cohort",
        )
        self.assertEqual(r_k2_veto.returncode, 0, r_k2_veto.stdout + r_k2_veto.stderr)
        k2_out = json.loads(r_k2_veto.stdout)
        self.assertEqual(k2_out["reflection_status"], "VETOED_FALSIFIED_PRIOR")
        self.assertEqual(k2_out["falsified_prior_hit"], "INS_FALSIFIED_01")
        self.assertGreaterEqual(k2_out["falsified_prior_overlap"], 0.45)

        # Knife 2 with explicit differentiation_note becomes ELIGIBLE
        r_k2_diff = self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--hypothesis-id", "HYP_DIFFERENTIATED",
            "--domain", "spatial_immunology",
            "--category", "MECHANISTIC_OR_METHOD",
            "--title", "Unnormalized bulk chemokine signature",
            "--statement", "Compartment-normalized chemokine signature predicts checkpoint response",
            "--mechanism-tags", "chemokine,transcript",
            "--falsification-simulation", "Evaluate epithelial-subtracted spatial chemokine gradient",
            "--differentiation-note", "Normalizes against epithelial cellularity denominator unlike INS_FALSIFIED_01",
        )
        self.assertEqual(r_k2_diff.returncode, 0, r_k2_diff.stdout + r_k2_diff.stderr)
        self.assertEqual(json.loads(r_k2_diff.stdout)["reflection_status"], "ELIGIBLE")

    def test_p8_02_proximity_clustering_and_deduplication(self) -> None:
        db = self.root / "00_governance" / "research_world.sqlite"
        self._seed_problem_and_falsified_prior(db)

        batch = [
            {
                "hypothesis_id": "HYP_A1",
                "problem_id": "PROB_01",
                "category": "MECHANISTIC_OR_METHOD",
                "title": "Myeloid chemokine exclusion barrier",
                "statement": "Myeloid stromal chemokine signaling excludes cytotoxic lymphocytes at tumor margin",
                "mechanism_tags": ["myeloid", "chemokine", "margin"],
                "anomalies_explained": ["ANOM_1"],
                "falsification_simulation": "Perturb chemokine axis in spatial block permutation",
            },
            {
                "hypothesis_id": "HYP_A2",
                "problem_id": "PROB_01",
                "category": "MECHANISTIC_OR_METHOD",
                "title": "Myeloid chemokine exclusion margin",
                "statement": "Myeloid stromal chemokine signaling excludes cytotoxic lymphocytes at invasive margin",
                "mechanism_tags": ["myeloid", "chemokine", "margin"],
                "anomalies_explained": ["ANOM_1", "ANOM_2"],
                "falsification_simulation": "Perturb chemokine axis in independent cohort",
            },
            {
                "hypothesis_id": "HYP_CTRL",
                "problem_id": "PROB_01",
                "category": "ARTIFACT_CONFOUNDER",
                "title": "Slide batch collinearity artifact",
                "statement": "Technical slide staining intensity explains apparent margin gradient",
                "mechanism_tags": ["slide", "batch", "artifact"],
                "anomalies_explained": ["ANOM_3"],
            },
        ]
        batch_p = self.root / "batch_hyps.json"
        batch_p.write_text(json.dumps(batch), encoding="utf-8")

        r_reg = self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--domain", "spatial_immunology",
            "--hypotheses-json", str(batch_p),
        )
        self.assertEqual(r_reg.returncode, 0, r_reg.stdout + r_reg.stderr)
        self.assertEqual(json.loads(r_reg.stdout)["registered_count"], 3)

        # First check --no-merge preserves all 3 ELIGIBLE
        r_nomerge = self._run_kb(
            "cluster-proximity",
            "--db", str(db),
            "--domain", "spatial_immunology",
            "--sim-threshold", "0.60",
            "--no-merge",
        )
        self.assertEqual(r_nomerge.returncode, 0, r_nomerge.stdout + r_nomerge.stderr)
        nm_rep = json.loads(r_nomerge.stdout)
        self.assertEqual(nm_rep["eligible_after"], 3)
        self.assertEqual(nm_rep["merged_count"], 0)
        self.assertEqual(nm_rep["orthogonal_clusters_count"], 2)
        self.assertTrue(nm_rep["diversity_gate_passed"])

        # Now run with merge enabled: HYP_A2 has 2 anomalies_explained > HYP_A1 (1), so HYP_A2 survives
        r_merge = self._run_kb(
            "cluster-proximity",
            "--db", str(db),
            "--domain", "spatial_immunology",
            "--sim-threshold", "0.60",
        )
        self.assertEqual(r_merge.returncode, 0, r_merge.stdout + r_merge.stderr)
        m_rep = json.loads(r_merge.stdout)
        self.assertEqual(m_rep["eligible_after"], 2)
        self.assertEqual(m_rep["merged_count"], 1)
        self.assertEqual(m_rep["orthogonal_clusters_count"], 2)
        self.assertTrue(m_rep["diversity_gate_passed"])

        con = sqlite3.connect(str(db))
        con.row_factory = sqlite3.Row
        status_map = {
            r["hypothesis_id"]: r["reflection_status"]
            for r in con.execute("SELECT hypothesis_id, reflection_status FROM hypothesis_candidates").fetchall()
        }
        con.close()
        self.assertEqual(status_map["HYP_A2"], "ELIGIBLE")
        self.assertEqual(status_map["HYP_A1"], "REDUNDANT_CLUSTER_MERGED")
        self.assertEqual(status_map["HYP_CTRL"], "ELIGIBLE")

    def test_p8_03_debate_elo_conservation_and_veto_blocking(self) -> None:
        db = self.root / "00_governance" / "research_world.sqlite"
        self._seed_problem_and_falsified_prior(db)

        self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--hypothesis-id", "HYP_M1",
            "--domain", "spatial_immunology",
            "--category", "MECHANISTIC_OR_METHOD",
            "--title", "Spatial chemokine exclusion",
            "--statement", "Margin chemokine gradient drives exclusion",
            "--falsification-simulation", "Cross-cohort block permutation test",
        )
        self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--hypothesis-id", "HYP_N1",
            "--domain", "spatial_immunology",
            "--category", "CONSERVATIVE_NULL",
            "--title", "Zero spatial gradient null",
            "--statement", "Lymphocyte distribution matches random spatial null",
        )
        self._run_kb(
            "register-hypothesis",
            "--db", str(db),
            "--hypothesis-id", "HYP_VETOED",
            "--domain", "spatial_immunology",
            "--category", "MECHANISTIC_OR_METHOD",
            "--title", "Falsified premise candidate",
            "--statement", "Broken premise model",
            "--sub-assumptions-json", json.dumps([{"premise": "X", "status": "FALSIFIED"}]),
            "--falsification-simulation", "Test X",
        )

        # Self-debate must fail
        r_self = self._run_kb(
            "record-debate",
            "--db", str(db),
            "--match-id", "DEB_SELF",
            "--domain", "spatial_immunology",
            "--hypothesis-a", "HYP_M1",
            "--hypothesis-b", "HYP_M1",
            "--outcome", "A_WIN",
        )
        self.assertEqual(r_self.returncode, 1)

        # Debate involving vetoed hypothesis must fail
        r_veto = self._run_kb(
            "record-debate",
            "--db", str(db),
            "--match-id", "DEB_VETO",
            "--domain", "spatial_immunology",
            "--hypothesis-a", "HYP_M1",
            "--hypothesis-b", "HYP_VETOED",
            "--outcome", "A_WIN",
        )
        self.assertEqual(r_veto.returncode, 1)

        # Valid debate: equal 1200 vs 1200 with K=32 -> +16 / -16, exact sum conserved
        r_ok = self._run_kb(
            "record-debate",
            "--db", str(db),
            "--match-id", "DEB_01",
            "--domain", "spatial_immunology",
            "--hypothesis-a", "HYP_M1",
            "--hypothesis-b", "HYP_N1",
            "--outcome", "A_WIN",
            "--k-factor", "32.0",
            "--failure-tags", "small_sample_power",
            "--rationale", "Mechanistic gradient explains held-out spatial variance better than null",
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        rep = json.loads(r_ok.stdout)
        self.assertAlmostEqual(rep["elo_a_after"], 1216.0, places=6)
        self.assertAlmostEqual(rep["elo_b_after"], 1184.0, places=6)
        self.assertAlmostEqual(rep["elo_a_after"] + rep["elo_b_after"], 2400.0, places=6)

        # Follow-up DRAW via batch JSON
        batch_deb = [
            {
                "match_id": "DEB_02",
                "hypothesis_a": "HYP_M1",
                "hypothesis_b": "HYP_N1",
                "outcome": "DRAW",
                "failure_tags": "batch_collinearity",
                "rationale": "Inconclusive under slide collinearity stress test",
            }
        ]
        deb_p = self.root / "debates.json"
        deb_p.write_text(json.dumps(batch_deb), encoding="utf-8")
        r_b = self._run_kb(
            "record-debate",
            "--db", str(db),
            "--domain", "spatial_immunology",
            "--debates-json", str(deb_p),
        )
        self.assertEqual(r_b.returncode, 0, r_b.stdout + r_b.stderr)
        m2 = json.loads(r_b.stdout)["matches"][0]
        self.assertAlmostEqual(
            m2["elo_a_after"] + m2["elo_b_after"],
            m2["elo_a_before"] + m2["elo_b_before"],
            places=5,
        )

    def test_p8_04_evolution_meta_review_tsv_and_bundle_integration(self) -> None:
        proj = self.root / "proj_p8"
        self._run_gewu("init", "--project-dir", str(proj), "--project-name", "P8Proj", "--unit-of-inference", "patient")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "metrics.tsv").write_text("arm\teff\tpval\nT\t1.8\t0.004\n", encoding="utf-8")
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_01\tresults/metrics.tsv\tarm == 'T'\teff\tvalue\t1.8\t0.01\tpatient\tok\n",
            encoding="utf-8",
        )
        db = proj / "00_governance" / "research_world.sqlite"
        self._seed_problem_and_falsified_prior(db, domain="hepatic_spatial")

        # Register 3 distinct candidates (2 mechanistic + 1 artifact control)
        cands = [
            {
                "hypothesis_id": "HYP_P1",
                "problem_id": "PROB_01",
                "category": "MECHANISTIC_OR_METHOD",
                "title": "Stromal matrix exclusion",
                "statement": "Collagen barrier limits CD8 infiltration into tumor core",
                "mechanism_tags": ["collagen", "stromal", "exclusion"],
                "anomalies_explained": ["ANOM_CORE"],
                "falsification_simulation": "Test core-margin ratio independent of collagen density",
                "source_dois": ["10.1038/s41586-024-00020-1"],
            },
            {
                "hypothesis_id": "HYP_P2",
                "problem_id": "PROB_01",
                "category": "MECHANISTIC_OR_METHOD",
                "title": "Vascular endothelial anergy",
                "statement": "Endothelial adhesion downregulation blocks lymphocyte transmigration",
                "mechanism_tags": ["endothelial", "adhesion", "transmigration"],
                "anomalies_explained": ["ANOM_VESSEL"],
                "falsification_simulation": "Evaluate vascular ICAM1 spatial correlation with CD8 density",
                "source_dois": ["10.1038/s41586-024-00021-2"],
            },
            {
                "hypothesis_id": "HYP_C1",
                "problem_id": "PROB_01",
                "category": "ARTIFACT_CONFOUNDER",
                "title": "Probe capture efficiency drift",
                "statement": "Spatial UMI depth gradient explains apparent exclusion signal",
                "mechanism_tags": ["umi", "capture", "depth"],
                "anomalies_explained": ["ANOM_DEPTH"],
            },
        ]
        cands_p = self.root / "r1_cands.json"
        cands_p.write_text(json.dumps(cands), encoding="utf-8")
        self.assertEqual(
            self._run_kb("register-hypothesis", "--db", str(db), "--domain", "hepatic_spatial", "--hypotheses-json", str(cands_p)).returncode,
            0,
        )
        r_clust = self._run_kb("cluster-proximity", "--db", str(db), "--domain", "hepatic_spatial")
        self.assertEqual(r_clust.returncode, 0, r_clust.stdout + r_clust.stderr)
        self.assertTrue(json.loads(r_clust.stdout)["diversity_gate_passed"])

        # Round-1 debates: HYP_P1 beats HYP_P2, HYP_P2 beats HYP_C1
        self._run_kb(
            "record-debate",
            "--db", str(db),
            "--match-id", "DEB_R1_1",
            "--domain", "hepatic_spatial",
            "--hypothesis-a", "HYP_P1",
            "--hypothesis-b", "HYP_P2",
            "--outcome", "A_WIN",
            "--failure-tags", "missing_vascular_normalization",
        )
        self._run_kb(
            "record-debate",
            "--db", str(db),
            "--match-id", "DEB_R1_2",
            "--domain", "hepatic_spatial",
            "--hypothesis-a", "HYP_P2",
            "--hypothesis-b", "HYP_C1",
            "--outcome", "A_WIN",
            "--failure-tags", "missing_vascular_normalization",
        )

        # Meta-review round 1
        tsv_out = proj / "00_governance" / "HYPOTHESIS_TOURNAMENT.tsv"
        r_meta1 = self._run_kb(
            "meta-review",
            "--db", str(db),
            "--domain", "hepatic_spatial",
            "--round", "1",
            "--tsv-out", str(tsv_out),
        )
        self.assertEqual(r_meta1.returncode, 0, r_meta1.stdout + r_meta1.stderr)
        m1 = json.loads(r_meta1.stdout)
        self.assertEqual(m1["selected_primary_id"], "HYP_P1")
        self.assertEqual(m1["selected_control_id"], "HYP_C1")
        self.assertEqual(m1["recurring_failure_modes"][0]["mode"], "missing_vascular_normalization")
        self.assertEqual(m1["recurring_failure_modes"][0]["count"], 2)
        self.assertTrue(tsv_out.exists())

        # Strict meta constraint blocks COMBINATION without addressed_pitfalls
        r_strict_fail = self._run_kb(
            "evolve-hypothesis",
            "--db", str(db),
            "--child-id", "HYP_COMB_FAIL",
            "--domain", "hepatic_spatial",
            "--round", "2",
            "--operator", "COMBINATION",
            "--parent-ids", "HYP_P1,HYP_P2",
            "--title", "Combined stromal-vascular model",
            "--statement", "Collagen barrier and endothelial anergy jointly limit infiltration",
            "--falsification-simulation", "Test joint stromal-vascular interaction model",
            "--strict-meta-constraints",
        )
        self.assertEqual(r_strict_fail.returncode, 1)
        self.assertEqual(json.loads(r_strict_fail.stdout)["error"], "UNADDRESSED_META_REVIEW_PITFALL")

        # COMBINATION with single parent must fail
        r_one_parent = self._run_kb(
            "evolve-hypothesis",
            "--db", str(db),
            "--child-id", "HYP_BAD_COMB",
            "--domain", "hepatic_spatial",
            "--round", "2",
            "--operator", "COMBINATION",
            "--parent-ids", "HYP_P1",
            "--title", "Single parent comb",
            "--statement", "Invalid",
            "--falsification-simulation", "Test",
        )
        self.assertEqual(r_one_parent.returncode, 1)

        # Valid COMBINATION with addressed_pitfalls inherits mean parent Elo and leaves parents untouched
        r_comb_ok = self._run_kb(
            "evolve-hypothesis",
            "--db", str(db),
            "--child-id", "HYP_COMB_01",
            "--domain", "hepatic_spatial",
            "--round", "2",
            "--operator", "COMBINATION",
            "--parent-ids", "HYP_P1,HYP_P2",
            "--title", "Normalized stromal-vascular barrier",
            "--statement", "Collagen barrier coupled with normalized vascular adhesion restricts CD8 core entry",
            "--mechanism-tags", "collagen,endothelial,normalized",
            "--falsification-simulation", "Normalize lymphocyte flux by vessel density before stromal regression",
            "--addressed-pitfalls", "missing_vascular_normalization",
            "--strict-meta-constraints",
        )
        self.assertEqual(r_comb_ok.returncode, 0, r_comb_ok.stdout + r_comb_ok.stderr)
        comb_rep = json.loads(r_comb_ok.stdout)

        # Verify parent Elos were untouched and child Elo equals mean of parent Elos
        con = sqlite3.connect(str(db))
        con.row_factory = sqlite3.Row
        p1_elo = float(con.execute("SELECT elo_rating FROM hypothesis_candidates WHERE hypothesis_id='HYP_P1'").fetchone()["elo_rating"])
        p2_elo = float(con.execute("SELECT elo_rating FROM hypothesis_candidates WHERE hypothesis_id='HYP_P2'").fetchone()["elo_rating"])
        con.close()
        self.assertAlmostEqual(comb_rep["elo_rating"], (p1_elo + p2_elo) / 2.0, places=4)

        # Valid OUT_OF_BOX succeeds even with --strict-meta-constraints and 0 parents, initialized at 1200.0
        r_oob = self._run_kb(
            "evolve-hypothesis",
            "--db", str(db),
            "--child-id", "HYP_OOB_01",
            "--domain", "hepatic_spatial",
            "--round", "2",
            "--operator", "OUT_OF_BOX",
            "--title", "Metabolic lactate pH exclusion",
            "--statement", "Local acidosis suppresses effector motility independently of matrix or vessels",
            "--mechanism-tags", "lactate,acidosis,motility",
            "--falsification-simulation", "Test buffered media rescue in ex vivo spatial slices",
            "--strict-meta-constraints",
        )
        self.assertEqual(r_oob.returncode, 0, r_oob.stdout + r_oob.stderr)
        self.assertAlmostEqual(json.loads(r_oob.stdout)["elo_rating"], 1200.0, places=6)

        # Final meta-review + TSV check
        r_meta2 = self._run_kb(
            "meta-review",
            "--db", str(db),
            "--domain", "hepatic_spatial",
            "--round", "2",
            "--tsv-out", str(tsv_out),
        )
        self.assertEqual(r_meta2.returncode, 0, r_meta2.stdout + r_meta2.stderr)
        with open(tsv_out, "r", encoding="utf-8") as fh:
            tsv_rows = list(csv.DictReader(fh, delimiter="\t"))
        self.assertEqual(len(tsv_rows), 5)
        roles = {r["hypothesis_id"]: r["selected_role"] for r in tsv_rows}
        self.assertEqual(roles["HYP_P1"], "PRIMARY")
        self.assertEqual(roles["HYP_C1"], "CONTROL")

        # Condense & export-context include hypothesis_tournament_summary and pass evidence pack verification
        cond_p = proj / "00_governance" / "CONDENSED_DOMAIN_KB.json"
        r_cond = self._run_kb("condense", "--db", str(db), "--output", str(cond_p))
        self.assertEqual(r_cond.returncode, 0, r_cond.stdout + r_cond.stderr)
        cond_doc = json.loads(cond_p.read_text(encoding="utf-8"))
        self.assertIn("hypothesis_tournament_summary", cond_doc)
        self.assertEqual(cond_doc["kb_sha256"], evidence_pack.canonical_payload_sha256(cond_doc, "kb_sha256"))

        ctx_p = proj / "00_governance" / "domain_knowledge_context.json"
        r_ctx = self._run_kb("export-context", "--db", str(db), "--output", str(ctx_p))
        self.assertEqual(r_ctx.returncode, 0, r_ctx.stdout + r_ctx.stderr)
        ctx_doc = json.loads(ctx_p.read_text(encoding="utf-8"))
        self.assertIn("hypothesis_tournament_summary", ctx_doc)
        self.assertEqual(ctx_doc["kb_sha256"], evidence_pack.canonical_payload_sha256(ctx_doc, "kb_sha256"))

        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        r_exp = self._run_gewu(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--domain-kb-json", str(ctx_p),
            "--output", str(bundle_p),
        )
        self.assertEqual(r_exp.returncode, 0, r_exp.stdout + r_exp.stderr)
        self.assertEqual(json.loads(r_exp.stdout)["status"], "EVIDENCE-PACK-EXPORTED")

    def test_p8_05_legacy_sqlite_migration_and_export_context_compat(self) -> None:
        # Simulate pre-P8 SQLite DB lacking hypothesis_* tables
        db = self.root / "legacy_world.sqlite"
        con = sqlite3.connect(str(db))
        con.executescript(
            """
            CREATE TABLE domain_problems (
                problem_id TEXT PRIMARY KEY, domain TEXT NOT NULL, statement TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT '', source_origin TEXT NOT NULL,
                external_ref_id TEXT NOT NULL DEFAULT '', source_dois_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'OPEN', created_at TEXT NOT NULL
            );
            CREATE TABLE domain_insights (
                insight_id TEXT PRIMARY KEY, domain TEXT NOT NULL, problem_id TEXT,
                claim_text TEXT NOT NULL, mechanism TEXT NOT NULL DEFAULT '',
                applicability_boundary TEXT NOT NULL, evidence_tier TEXT NOT NULL,
                confounder_risks TEXT NOT NULL DEFAULT '', source_dois_json TEXT NOT NULL DEFAULT '[]',
                cite_check_verified INTEGER NOT NULL DEFAULT 0, source_origin TEXT NOT NULL,
                external_ref_id TEXT NOT NULL DEFAULT '', local_replication_status TEXT NOT NULL DEFAULT 'PENDING',
                linked_blind_id TEXT NOT NULL DEFAULT '', linked_claim_id TEXT NOT NULL DEFAULT '',
                replication_notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO domain_problems VALUES ('P_OLD', 'oncology', 'Legacy problem', '', 'biomedical_curated', '', '[]', 'OPEN', '2026-01-01T00:00:00Z');
            """
        )
        con.commit()
        con.close()

        # ensure_schema upgrades seamlessly without losing existing rows
        conn2 = world_model._connect(db)
        world_model.ensure_schema(conn2)
        tables = {
            r["name"]
            for r in conn2.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        old_count = conn2.execute("SELECT COUNT(*) FROM domain_problems WHERE problem_id='P_OLD'").fetchone()[0]
        conn2.close()
        self.assertEqual(old_count, 1)
        self.assertIn("hypothesis_candidates", tables)
        self.assertIn("hypothesis_debates", tables)
        self.assertIn("hypothesis_meta_reviews", tables)

        # export-context on DB with 0 hypothesis rows omits hypothesis_tournament_summary (100% backward compat)
        ctx_p = self.root / "legacy_ctx.json"
        r_ctx = self._run_kb("export-context", "--db", str(db), "--output", str(ctx_p))
        self.assertEqual(r_ctx.returncode, 0, r_ctx.stdout + r_ctx.stderr)
        ctx_doc = json.loads(ctx_p.read_text(encoding="utf-8"))
        self.assertNotIn("hypothesis_tournament_summary", ctx_doc)

    def test_p8_06_subcommand_budget_exact_26_and_doc_budgets(self) -> None:
        parser = gewu_cli.build_parser()
        sub_actions = [
            a
            for a in parser._actions
            if getattr(a, "choices", None) is not None and "world-init" in a.choices
        ]
        self.assertEqual(len(sub_actions), 1)
        self.assertEqual(len(sub_actions[0].choices), 26)

        ideate_p = REPO_ROOT / "skills" / "gewu-ideate" / "SKILL.md"
        judge_p = REPO_ROOT / "agents" / "gewu-tournament-judge.md"
        self.assertLess(ideate_p.stat().st_size, 5000)
        self.assertLess(judge_p.stat().st_size, 5000)

        ideate_txt = ideate_p.read_text(encoding="utf-8")
        judge_txt = judge_p.read_text(encoding="utf-8")
        for cmd in (
            "register-hypothesis",
            "cluster-proximity",
            "record-debate",
            "evolve-hypothesis",
            "meta-review",
        ):
            self.assertIn(cmd, ideate_txt)
            self.assertIn(cmd, judge_txt)

        jargon_hits = evidence_pack.scan_public_jargon_lines(
            judge_txt.splitlines(), "gewu-tournament-judge.md"
        )
        self.assertEqual(jargon_hits, [], f"Unexpected internal jargon tokens: {jargon_hits}")


if __name__ == "__main__":
    unittest.main()
