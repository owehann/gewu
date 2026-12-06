# SIMULATION_ONLY: Unit tests for domain_kb L0.5 condensation, Living KB write-back, InsightPro adapter, and evidence_bundle integration.
# UNIT_OF_INFERENCE: isolated_domain_kb_test_case
from __future__ import annotations

import hashlib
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

import domain_kb  # noqa: E402
import evidence_pack  # noqa: E402


class GewuDomainKbTestSuite(unittest.TestCase):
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

    def _run_kb(self, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env.pop("GEWU_INSIGHTPRO_DB", None)
        env.pop("INSIGHTPRO_LIBRARY_DB", None)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "domain_kb.py"), *args],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_01_world_init_condensation_and_validation_guards(self) -> None:
        db = self.root / "00_governance" / "research_world.sqlite"
        r_init = self._run_gewu("world-init", "--db", str(db))
        self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
        tables = json.loads(r_init.stdout)["tables"]
        self.assertIn("domain_problems", tables)
        self.assertIn("domain_insights", tables)
        self.assertIn("domain_kb_fts", tables)

        # Record problem
        r_prob = self._run_kb(
            "add-problem",
            "--db", str(db),
            "--problem-id", "PROB_SPATIAL_01",
            "--domain", "spatial_oncology",
            "--statement", "Slide-to-arm collinearity confounds spatial niche comparisons",
            "--scope", "Spatial profiling N<=2 per arm",
            "--source-dois", "10.1038/s41586-024-00001-1",
        )
        self.assertEqual(r_prob.returncode, 0, r_prob.stdout + r_prob.stderr)
        self.assertEqual(json.loads(r_prob.stdout)["status"], "PROBLEM_RECORDED")

        # Empty applicability_boundary must fail
        r_empty_b = self._run_kb(
            "add-insight",
            "--db", str(db),
            "--insight-id", "INS_BAD_01",
            "--domain", "spatial_oncology",
            "--claim-text", "Claim without boundary",
            "--applicability-boundary", "   ",
            "--evidence-tier", "ASSOCIATIVE_COHORT",
        )
        self.assertEqual(r_empty_b.returncode, 1)
        self.assertEqual(json.loads(r_empty_b.stdout)["status"], "REJECTED")

        # Invalid evidence_tier must fail argparse
        r_bad_tier = self._run_kb(
            "add-insight",
            "--db", str(db),
            "--insight-id", "INS_BAD_02",
            "--domain", "spatial_oncology",
            "--claim-text", "Claim",
            "--applicability-boundary", "mouse",
            "--evidence-tier", "MADE_UP_TIER",
        )
        self.assertEqual(r_bad_tier.returncode, 2)

        # Valid 6-field insight card
        r_ins = self._run_kb(
            "add-insight",
            "--db", str(db),
            "--insight-id", "INS_SPATIAL_01",
            "--domain", "spatial_oncology",
            "--problem-id", "PROB_SPATIAL_01",
            "--claim-text", "Target immune infiltration density at invasive margin tracks resistance",
            "--mechanism", "Chemokine-mediated effector exclusion",
            "--applicability-boundary", "Synthetic preclinical spatial cohort",
            "--evidence-tier", "ASSOCIATIVE_COHORT",
            "--confounder-risks", "Slide-level batch collinearity",
            "--source-dois", "10.1038/s41586-024-00002-2",
            "--cite-check-verified",
        )
        self.assertEqual(r_ins.returncode, 0, r_ins.stdout + r_ins.stderr)
        self.assertEqual(json.loads(r_ins.stdout)["status"], "INSIGHT_RECORDED")

        # FTS5 query
        r_q = self._run_kb("query", "--db", str(db), "--q", "invasive margin exclusion")
        self.assertEqual(r_q.returncode, 0, r_q.stdout + r_q.stderr)
        q_rep = json.loads(r_q.stdout)
        self.assertEqual(q_rep["count"], 1)
        self.assertEqual(q_rep["results"][0]["insight_id"], "INS_SPATIAL_01")

        # Record replication FALSIFIED with RESEARCH_WIKI write-back
        wiki_p = self.root / "00_governance" / "RESEARCH_WIKI.md"
        r_rep = self._run_kb(
            "record-replication",
            "--db", str(db),
            "--insight-id", "INS_SPATIAL_01",
            "--status", "FALSIFIED",
            "--linked-claim-id", "CLM_NULL_SYNTH",
            "--notes", "Arm B vs Control synthetic null FDR=0.50",
            "--wiki-md", str(wiki_p),
        )
        self.assertEqual(r_rep.returncode, 0, r_rep.stdout + r_rep.stderr)
        self.assertTrue(json.loads(r_rep.stdout)["wiki_updated"])
        self.assertIn("FALSIFIED PRIOR `INS_SPATIAL_01`", wiki_p.read_text(encoding="utf-8"))

        # Condense KB
        kb_json = self.root / "00_governance" / "CONDENSED_DOMAIN_KB.json"
        kb_md = self.root / "00_governance" / "CONDENSED_DOMAIN_KB.md"
        r_cond = self._run_kb("condense", "--db", str(db), "--output", str(kb_json), "--md-out", str(kb_md))
        self.assertEqual(r_cond.returncode, 0, r_cond.stdout + r_cond.stderr)
        cond_doc = json.loads(kb_json.read_text(encoding="utf-8"))
        self.assertEqual(cond_doc["schema_version"], "gewu.condensed_domain_kb.v1.0")
        self.assertEqual(cond_doc["kb_sha256"], evidence_pack.canonical_payload_sha256(cond_doc, "kb_sha256"))
        self.assertEqual(cond_doc["stats"]["falsified_count"], 1)
        self.assertEqual(cond_doc["verified_dois"], ["10.1038/s41586-024-00002-2"])
        self.assertIn("INS_SPATIAL_01", kb_md.read_text(encoding="utf-8"))

    def test_02_blind_unseal_living_kb_writeback(self) -> None:
        db = self.root / "00_governance" / "research_world.sqlite"
        self._run_gewu("world-init", "--db", str(db))

        # Insert 2 priors before sealing: one matched by external_ref_id, one linked directly to blind_id later
        self._run_kb(
            "add-insight",
            "--db", str(db),
            "--insight-id", "INS_PRIOR_PASS",
            "--domain", "immunology",
            "--claim-text", "CD8 effector niche predicts response",
            "--applicability-boundary", "HCC ICB cohorts",
            "--evidence-tier", "PREDICTIVE_VALIDATED",
            "--external-ref-id", "Sig_CD8_Effector",
        )
        self._run_kb(
            "add-insight",
            "--db", str(db),
            "--insight-id", "INS_PRIOR_FAIL",
            "--domain", "immunology",
            "--claim-text", "Naive bulk score predicts response",
            "--applicability-boundary", "HCC ICB cohorts",
            "--evidence-tier", "DESCRIPTIVE_OBSERVATIONAL",
            "--external-ref-id", "Sig_Bulk_Artifact",
        )

        cands = [
            {"name": "Sig_CD8_Effector", "category": "PRIOR_LITERATURE", "definition": {"genes": ["CD8A", "GZMB"]}},
            {"name": "Sig_Bulk_Artifact", "category": "CONFOUNDER_CONTROL", "definition": {"genes": ["HOUSEKEEP1"]}},
        ]
        cand_p = self.root / "cands.json"
        cand_p.write_text(json.dumps(cands), encoding="utf-8")
        blinded_p = self.root / "blinded.json"
        r_seal = self._run_gewu(
            "blind-seal",
            "--candidates-json", str(cand_p),
            "--db", str(db),
            "--blinded-out", str(blinded_p),
            "--salt", "test_salt_01",
        )
        self.assertEqual(r_seal.returncode, 0, r_seal.stdout + r_seal.stderr)

        # Look up assigned blind_ids to build arena_tsv
        con = sqlite3.connect(str(db))
        con.row_factory = sqlite3.Row
        rows = con.execute("SELECT blind_id, real_name FROM blind_registry").fetchall()
        # Link INS_PRIOR_PASS via explicit linked_blind_id as well
        pass_bid = next(r["blind_id"] for r in rows if r["real_name"] == "Sig_CD8_Effector")
        fail_bid = next(r["blind_id"] for r in rows if r["real_name"] == "Sig_Bulk_Artifact")
        con.execute("UPDATE domain_insights SET linked_blind_id = ? WHERE insight_id = 'INS_PRIOR_PASS'", (pass_bid,))
        con.commit()
        con.close()

        arena_tsv = self.root / "arena_results.tsv"
        arena_tsv.write_text(
            "blind_id\tmeta_effect_g\tfinal_verdict\tfail_reasons\n"
            f"{pass_bid}\t0.72\tPASS_ALL_GATES\t\n"
            f"{fail_bid}\t0.05\tFAILED_SPECIFICITY_GATE\tspecificity_ctrl_g_collapsed\n",
            encoding="utf-8",
        )
        unsealed_tsv = self.root / "unsealed.tsv"
        r_unseal = self._run_gewu(
            "blind-unseal",
            "--arena-tsv", str(arena_tsv),
            "--db", str(db),
            "--out-tsv", str(unsealed_tsv),
        )
        self.assertEqual(r_unseal.returncode, 0, r_unseal.stdout + r_unseal.stderr)
        unseal_rep = json.loads(r_unseal.stdout)
        self.assertEqual(unseal_rep["kb_insights_updated"], 2)

        q_res = json.loads(self._run_kb("query", "--db", str(db), "--kind", "insight").stdout)["results"]
        by_id = {r["insight_id"]: r for r in q_res}
        self.assertEqual(by_id["INS_PRIOR_PASS"]["local_replication_status"], "REPLICATED")
        self.assertEqual(by_id["INS_PRIOR_FAIL"]["local_replication_status"], "FALSIFIED")
        self.assertIn("FAILED_SPECIFICITY_GATE", by_id["INS_PRIOR_FAIL"]["replication_notes"])

        # L05-M1: Verify FTS5 index was refreshed atomically during blind-unseal
        fts_fail = json.loads(self._run_kb("query", "--db", str(db), "--q", "FALSIFIED specificity_ctrl_g_collapsed").stdout)
        self.assertGreaterEqual(fts_fail["count"], 1)
        self.assertEqual(fts_fail["results"][0]["insight_id"], "INS_PRIOR_FAIL")
        fts_pass = json.loads(self._run_kb("query", "--db", str(db), "--q", "REPLICATED").stdout)
        self.assertEqual([r["insight_id"] for r in fts_pass["results"]], ["INS_PRIOR_PASS"])

    def _create_mini_insightpro_db(self, db_path: Path) -> None:
        (db_path.parent / "domains.json").write_text(
            json.dumps({"domains": [{"id": "spatial_ai", "name": "Spatial Representation Learning"}]}),
            encoding="utf-8",
        )
        con = sqlite3.connect(str(db_path))
        con.executescript(
            """
            CREATE TABLE entries(id TEXT PRIMARY KEY, kind TEXT, unit TEXT, data TEXT);
            CREATE VIRTUAL TABLE search USING fts5(id UNINDEXED, words);
            CREATE TABLE papers(id TEXT PRIMARY KEY, data TEXT);
            CREATE INDEX entries_kind_unit ON entries(kind, unit);
            """
        )
        p_card = {"id": "1001", "title": "Graph Spatial Attention", "doi": "10.1000/insightpro.1001"}
        con.execute("INSERT INTO papers VALUES (?, ?)", ("1001", json.dumps(p_card)))

        prob_entry = {
            "id": "prob_spatial_01",
            "kind": "problem",
            "unit": "spatial_ai",
            "unit_name": "Spatial Representation Learning",
            "statement": "Disjoint tissue islands cause spurious long-range graph edges",
            "scope": "2D tissue slices",
            "supporting_papers": ["1001"],
        }
        ins_entry = {
            "id": "ins_spatial_01",
            "kind": "insight",
            "unit": "spatial_ai",
            "unit_name": "Spatial Representation Learning",
            "statement": "Block-diagonal neighbor construction prevents cross-island leakage",
            "mechanism": "Construct kNN graphs strictly inside connected tissue components",
            "scope": "Multi-piece spatial arrays",
            "conditions": "Requires component labeling",
            "counter_evidence": "May reduce edge count on tiny fragmented biopsies",
            "supporting_papers": ["1001"],
        }
        for e in (prob_entry, ins_entry):
            con.execute("INSERT INTO entries VALUES (?, ?, ?, ?)", (e["id"], e["kind"], e["unit"], json.dumps(e)))
            toks = domain_kb._tokenize_fts(f"{e['unit']} {e['unit_name']} {e['statement']} {e.get('mechanism', '')}")
            con.execute("INSERT INTO search VALUES (?, ?)", (e["id"], " ".join(toks)))
        con.commit()
        con.close()

    def test_03_insightpro_readonly_adapter_and_import(self) -> None:
        # 1) Missing DB -> clean ADAPTER_MISSING exit 0
        r_miss = self._run_kb("query-insightpro", "--q", "graph")
        self.assertEqual(r_miss.returncode, 0, r_miss.stdout + r_miss.stderr)
        self.assertEqual(json.loads(r_miss.stdout)["status"], "ADAPTER_MISSING")

        # 2) Real synthetic miniature InsightPro DB opened strictly mode=ro&immutable=1
        ip_dir = self.root / "insightpro_ro"
        ip_dir.mkdir(parents=True, exist_ok=True)
        ip_db = ip_dir / "library.db"
        self._create_mini_insightpro_db(ip_db)

        r_q = self._run_kb("query-insightpro", "--insightpro-db", str(ip_db), "--q", "block diagonal tissue", "--kind", "insight")
        self.assertEqual(r_q.returncode, 0, r_q.stdout + r_q.stderr)
        q_json = json.loads(r_q.stdout)
        self.assertEqual(q_json["status"], "INSIGHTPRO_QUERY_OK")
        self.assertEqual(q_json["results"][0]["id"], "ins_spatial_01")

        r_show = self._run_kb("query-insightpro", "--insightpro-db", str(ip_db), "--show", "ins_spatial_01")
        self.assertEqual(r_show.returncode, 0)
        self.assertEqual(json.loads(r_show.stdout)["entry"]["id"], "ins_spatial_01")

        r_pap = self._run_kb("query-insightpro", "--insightpro-db", str(ip_db), "--paper", "1001")
        self.assertEqual(r_pap.returncode, 0)
        self.assertEqual(json.loads(r_pap.stdout)["paper"]["doi"], "10.1000/insightpro.1001")

        r_dom = self._run_kb("query-insightpro", "--insightpro-db", str(ip_db), "--list-domains")
        self.assertEqual(r_dom.returncode, 0)
        self.assertEqual(json.loads(r_dom.stdout)["domains"][0]["id"], "spatial_ai")

        # Ensure zero SQLite -wal or -shm sidecars created next to read-only library.db
        self.assertFalse((ip_dir / "library.db-wal").exists())
        self.assertFalse((ip_dir / "library.db-shm").exists())

        # 3) Import into research_world.sqlite tagged as UNVERIFIED_EXTERNAL_PRIOR
        world_db = self.root / "00_governance" / "research_world.sqlite"
        r_imp = self._run_kb(
            "import-insightpro",
            "--insightpro-db", str(ip_db),
            "--db", str(world_db),
            "--entry-ids", "prob_spatial_01,ins_spatial_01",
        )
        self.assertEqual(r_imp.returncode, 0, r_imp.stdout + r_imp.stderr)
        imp_rep = json.loads(r_imp.stdout)
        self.assertEqual(imp_rep["imported_count"], 2)

        q_world = json.loads(self._run_kb("query", "--db", str(world_db), "--kind", "insight").stdout)
        ins_item = q_world["results"][0]
        self.assertEqual(ins_item["source_origin"], "insightpro_external")
        self.assertEqual(ins_item["evidence_tier"], "UNVERIFIED_EXTERNAL_PRIOR")
        self.assertFalse(ins_item["cite_check_verified"])
        self.assertEqual(ins_item["source_dois"], ["10.1000/insightpro.1001"])

    def test_04_export_context_evidence_bundle_binding_and_jargon_guard(self) -> None:
        proj = self.root / "kb_proj"
        self._run_gewu("init", "--project-dir", str(proj), "--project-name", "KBProj", "--unit-of-inference", "patient")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "metrics.tsv").write_text("arm\teff\tpval\nT\t2.0\t0.005\n", encoding="utf-8")
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_01\tresults/metrics.tsv\tarm == 'T'\teff\tvalue\t2.0\t0.01\tpatient\tok\n",
            encoding="utf-8",
        )

        db = proj / "00_governance" / "research_world.sqlite"
        self._run_gewu("world-init", "--db", str(db))
        self._run_kb(
            "add-problem",
            "--db", str(db),
            "--problem-id", "PROB_01",
            "--domain", "hepatic_immunology",
            "--statement", "Microenvironment niche mechanisms remain heterogeneous across cohorts",
        )
        self._run_kb(
            "add-insight",
            "--db", str(db),
            "--insight-id", "INS_01",
            "--domain", "hepatic_immunology",
            "--problem-id", "PROB_01",
            "--claim-text", "Macrophage infiltration correlates with antigen presentation score",
            "--applicability-boundary", "Pre-treatment resected HCC biopsies",
            "--evidence-tier", "ASSOCIATIVE_COHORT",
            "--source-dois", "10.1038/s41586-024-00003-3",
            "--cite-check-verified",
        )

        ctx_p = proj / "00_governance" / "domain_knowledge_context.json"
        r_ctx = self._run_kb("export-context", "--db", str(db), "--output", str(ctx_p))
        self.assertEqual(r_ctx.returncode, 0, r_ctx.stdout + r_ctx.stderr)

        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        r_exp = self._run_gewu(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--domain-kb-json", str(ctx_p),
            "--output", str(bundle_p),
        )
        self.assertEqual(r_exp.returncode, 0, r_exp.stdout + r_exp.stderr)
        bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
        self.assertEqual(bundle["schema_version"], "gewu.evidence_bundle.v1.1")
        self.assertIn("domain_knowledge_context", bundle)
        self.assertEqual(bundle["domain_knowledge_context"]["domains_covered"], ["hepatic_immunology"])

        tmpl_p = proj / "manuscript.tmpl.md"
        tmpl_p.write_text("Primary metric equals {{CLAIM:CLM_01:.1f}} across biopsies.\n", encoding="utf-8")
        r_bind = self._run_gewu(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
        )
        self.assertEqual(r_bind.returncode, 0, r_bind.stdout + r_bind.stderr)
        self.assertEqual(json.loads(r_bind.stdout)["status"], "EVIDENCE-BOUND")

        # Tampering / public jargon leak inside domain_knowledge_context must be caught
        bad_ctx = json.loads(ctx_p.read_text(encoding="utf-8"))
        bad_ctx["open_problems"][0]["statement"] = "Passed Kill-Shot audit check"
        bad_ctx["kb_sha256"] = evidence_pack.canonical_payload_sha256(bad_ctx, "kb_sha256")
        bad_ctx_p = proj / "00_governance" / "bad_ctx.json"
        bad_ctx_p.write_text(json.dumps(bad_ctx), encoding="utf-8")
        r_exp_bad = self._run_gewu(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--domain-kb-json", str(bad_ctx_p),
            "--output", str(self.root / "bad_bundle.json"),
        )
        self.assertEqual(r_exp_bad.returncode, 1)
        self.assertEqual(json.loads(r_exp_bad.stdout)["status"], "EXPORT-FAILED")


if __name__ == "__main__":
    unittest.main()
