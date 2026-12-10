# SIMULATION_ONLY: Phase P6 unit tests for gewu-method-forge, ablation/label-shuffle gates, Contract E rebuttal tickets, legacy SQLite migration, and post-hoc anti-HARKing.
# UNIT_OF_INFERENCE: isolated_p6_test_case
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_pack  # noqa: E402
import gewu_cli  # noqa: E402
import recompute_oracle  # noqa: E402
import world_model  # noqa: E402


class GewuP6TestSuite(unittest.TestCase):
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

    def _write_clean_cohort(self) -> Path:
        raw_csv = self.root / "clean_cohort.csv"
        raw_csv.write_text(
            "donor_id,arm,outcome\n"
            "d1,ctrl,1.0\n"
            "d2,ctrl,1.2\n"
            "d3,ctrl,1.1\n"
            "d4,ctrl,0.9\n"
            "d5,trt,3.0\n"
            "d6,trt,3.2\n"
            "d7,trt,3.1\n"
            "d8,trt,2.9\n",
            encoding="utf-8",
        )
        return raw_csv

    def test_p6_01_method_forge_skill_and_cross_references(self) -> None:
        skill_p = REPO_ROOT / "skills" / "gewu-method-forge" / "SKILL.md"
        ref_p = REPO_ROOT / "skills" / "gewu-method-forge" / "references" / "compbio_ml_benchmark_gates.md"
        self.assertTrue(skill_p.exists())
        self.assertTrue(ref_p.exists())
        skill_bytes = skill_p.stat().st_size
        self.assertLess(skill_bytes, 5120, f"SKILL.md too large: {skill_bytes} bytes")
        skill_txt = skill_p.read_text(encoding="utf-8")
        ref_txt = ref_p.read_text(encoding="utf-8")
        self.assertGreater(len(ref_txt.strip()), 200)
        for token in (
            "name: gewu-method-forge",
            "donor_or_patient_or_slide",
            "PRUNE_COMPONENT",
            "LABEL_SHUFFLE_LEAKAGE",
            "REBUTTAL_EXPERIMENT_REQUIRED",
            "post_hoc_rebuttal",
        ):
            self.assertIn(token, skill_txt)

        core_txt = (REPO_ROOT / "skills" / "gewu-core" / "SKILL.md").read_text(encoding="utf-8")
        exp_txt = (REPO_ROOT / "skills" / "gewu-experiment" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("gewu-method-forge", core_txt)
        self.assertIn("gewu-method-forge", exp_txt)
        self.assertIn("--ablation-table", exp_txt)
        self.assertIn("--label-shuffle-metrics", exp_txt)

    def test_p6_02_subcommand_budget_exact_25(self) -> None:
        parser = gewu_cli.build_parser()
        sub_actions = [
            a
            for a in parser._actions
            if getattr(a, "choices", None) is not None and "verify-recompute" in a.choices
        ]
        self.assertEqual(len(sub_actions), 1)
        self.assertEqual(len(sub_actions[0].choices), 26)
        self.assertIn("audit-lineage", sub_actions[0].choices)

    def test_p6_03_ablation_pruning_and_strict_mode(self) -> None:
        raw_csv = self._write_clean_cohort()

        # 1) Clean ablation where all modules contribute >= min_delta
        ablation_clean = self.root / "ablation_clean.tsv"
        ablation_clean.write_text(
            "variant\tcomponent_removed\tmetric_value\tis_full_model\truntime_sec\tmemory_mb\n"
            "full\tnone\t0.880\ttrue\t12.5\t512\n"
            "no_spatial\tspatial_graph\t0.840\tfalse\t8.2\t340\n"
            "no_prior\tpathway_prior\t0.865\tfalse\t10.1\t420\n",
            encoding="utf-8",
        )
        res_ok = self._run_cli(
            "verify-recompute",
            "--raw-data", str(raw_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "outcome",
            "--unit-col", "donor_id",
            "--ablation-table", str(ablation_clean),
            "--strict-ablation",
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        rep_ok = json.loads(res_ok.stdout)
        self.assertEqual(rep_ok["status"], "RECOMPUTE-VERIFIED")
        self.assertEqual(rep_ok["ablation_audit"]["status"], "ABLATION-CLEAN")
        self.assertEqual(rep_ok["ablation_audit"]["prune_candidates"], [])

        # 2) Dead-weight (PRUNE_COMPONENT) and harmful (NEGATIVE_CONTRIBUTION) modules
        ablation_bad = self.root / "ablation_bad.csv"
        ablation_bad.write_text(
            "variant,component_removed,metric_value\n"
            "full,none,0.880\n"
            "no_essential,spatial_graph,0.820\n"
            "no_deadweight,auxiliary_head,0.878\n"
            "no_harmful,noisy_adapter,0.895\n",
            encoding="utf-8",
        )
        res_warn = self._run_cli(
            "verify-recompute",
            "--raw-data", str(raw_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "outcome",
            "--unit-col", "donor_id",
            "--ablation-table", str(ablation_bad),
            "--ablation-min-delta", "0.005",
        )
        self.assertEqual(res_warn.returncode, 0, res_warn.stdout + res_warn.stderr)
        rep_warn = json.loads(res_warn.stdout)
        self.assertEqual(rep_warn["ablation_audit"]["status"], "PRUNE_RECOMMENDED")
        self.assertEqual(rep_warn["ablation_audit"]["prune_candidates"], ["auxiliary_head", "noisy_adapter"])
        rules_warn = {f["rule"]: f["severity"] for f in rep_warn["findings"]}
        self.assertEqual(rules_warn.get("PRUNE_COMPONENT"), "WARNING")
        self.assertEqual(rules_warn.get("NEGATIVE_CONTRIBUTION"), "HIGH")

        # 3) Strict ablation rejects on PRUNE_COMPONENT / NEGATIVE_CONTRIBUTION
        res_strict = self._run_cli(
            "verify-recompute",
            "--raw-data", str(raw_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "outcome",
            "--unit-col", "donor_id",
            "--ablation-table", str(ablation_bad),
            "--ablation-min-delta", "0.005",
            "--strict-ablation",
        )
        self.assertEqual(res_strict.returncode, 1)
        rep_strict = json.loads(res_strict.stdout)
        self.assertEqual(rep_strict["status"], "REJECTED")
        self.assertEqual(rep_strict["ablation_audit"]["status"], "REJECTED")
        rules_strict = {f["rule"]: f["severity"] for f in rep_strict["findings"]}
        self.assertEqual(rules_strict.get("PRUNE_COMPONENT"), "HIGH")

        # 4) Minimize direction (loss/RMSE: removing module increases error if useful)
        ablation_min = self.root / "ablation_min.csv"
        ablation_min.write_text(
            "variant,component_removed,metric_value\n"
            "full,none,0.200\n"
            "no_useful,encoder,0.250\n"
            "no_bloat,extra_proj,0.190\n",
            encoding="utf-8",
        )
        min_rep = recompute_oracle.evaluate_ablation_table(
            ablation_min, min_delta=0.01, direction="minimize", strict_ablation=False
        )
        self.assertEqual(min_rep["prune_candidates"], ["extra_proj"])
        self.assertEqual(min_rep["findings"][0]["rule"], "NEGATIVE_CONTRIBUTION")

    def test_p6_04_label_shuffle_leakage_gate(self) -> None:
        raw_csv = self._write_clean_cohort()

        shuffle_clean = self.root / "shuffle_clean.json"
        shuffle_clean.write_text(
            json.dumps(
                {
                    "runs": [
                        {"metric_type": "auroc", "observed_null_value": 0.51, "seed": 11},
                        {"metric_type": "pearson_r", "observed_null_value": -0.04, "seed": 12},
                        {"metric_type": "auprc", "observed_null_value": 0.23, "baseline_prevalence": 0.20, "seed": 13},
                    ]
                }
            ),
            encoding="utf-8",
        )
        res_ok = self._run_cli(
            "verify-recompute",
            "--raw-data", str(raw_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "outcome",
            "--unit-col", "donor_id",
            "--label-shuffle-metrics", str(shuffle_clean),
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        rep_ok = json.loads(res_ok.stdout)
        self.assertEqual(rep_ok["status"], "RECOMPUTE-VERIFIED")
        self.assertFalse(rep_ok["label_shuffle_audit"]["leakage_detected"])
        self.assertEqual(rep_ok["label_shuffle_audit"]["status"], "SHUFFLE-NULL-CLEAN")

        shuffle_leak = self.root / "shuffle_leak.tsv"
        shuffle_leak.write_text(
            "metric_type\tobserved_null_value\tbaseline_prevalence\tseed\n"
            "auroc\t0.67\t0.50\t101\n"
            "spearman_r\t-0.28\t\t102\n"
            "auprc\t0.55\t0.20\t103\n",
            encoding="utf-8",
        )
        res_bad = self._run_cli(
            "verify-recompute",
            "--raw-data", str(raw_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "outcome",
            "--unit-col", "donor_id",
            "--label-shuffle-metrics", str(shuffle_leak),
        )
        self.assertEqual(res_bad.returncode, 1)
        rep_bad = json.loads(res_bad.stdout)
        self.assertEqual(rep_bad["status"], "REJECTED")
        self.assertTrue(rep_bad["label_shuffle_audit"]["leakage_detected"])
        leak_findings = [f for f in rep_bad["findings"] if f["rule"] == "LABEL_SHUFFLE_LEAKAGE"]
        self.assertEqual(len(leak_findings), 3)
        self.assertTrue(all(f["severity"] == "CRITICAL" for f in leak_findings))

    def test_p6_05_rebuttal_ticket_contract_e_and_legacy_sqlite_migration(self) -> None:
        # 1) Create a legacy pre-P6 SQLite database lacking REBUTTAL_EXPERIMENT_REQUIRED and rebuttal_spec_json
        legacy_db = self.root / "legacy_world.sqlite"
        conn = sqlite3.connect(str(legacy_db))
        try:
            conn.executescript(
                """
                CREATE TABLE defect_tickets (
                    ticket_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    source_pillar TEXT NOT NULL CHECK (source_pillar IN ('gewu', 'danqing', 'wenshu', 'steward')),
                    target_pillar TEXT NOT NULL CHECK (target_pillar IN ('gewu', 'danqing', 'wenshu', 'research_world')),
                    severity TEXT NOT NULL CHECK (severity IN ('CRITICAL', 'HIGH', 'WARNING')),
                    category TEXT NOT NULL CHECK (category IN (
                        'EXECUTION_DRIFT',
                        'IMAGE_DUPLICATION',
                        'SOURCE_DATA_MISMATCH',
                        'CITATION_ENTAILMENT',
                        'EQUATOR_OMISSION',
                        'STEALTH_FILLER',
                        'OVERCLAIM',
                        'RETRACTION_ALERT'
                    )),
                    claim_id TEXT,
                    evidence_path TEXT NOT NULL,
                    blocking INTEGER NOT NULL CHECK (blocking IN (0, 1)),
                    status TEXT NOT NULL CHECK (status IN ('OPEN', 'MITIGATED', 'CLOSED_VERIFIED', 'WONTFIX_DISCLOSED')),
                    created_at_utc TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    ticket_bundle_sha256 TEXT NOT NULL DEFAULT '',
                    ingested_at TEXT NOT NULL
                );
                INSERT INTO defect_tickets (
                    ticket_id, project_id, source_pillar, target_pillar, severity,
                    category, claim_id, evidence_path, blocking, status,
                    created_at_utc, detail, ticket_bundle_sha256, ingested_at
                ) VALUES (
                    'TKT-LEGACY', 'LegacyStudy', 'steward', 'gewu', 'WARNING',
                    'OVERCLAIM', NULL, 'results/table1.tsv', 0, 'CLOSED_VERIFIED',
                    '2026-12-01T00:00:00Z', 'Legacy row', 'abc123', '2026-12-01T00:01:00Z'
                );
                """
            )
            conn.commit()
        finally:
            conn.close()

        # 2) Invalid non-dict rebuttal_spec must fail validation
        bad_spec_ticket = {
            "schema_version": "suite.defect_ticket.v1.1",
            "created_at_utc": "2026-12-08T00:00:00Z",
            "project_id": "P6Study",
            "tickets": [
                {
                    "ticket_id": "TKT-REB-BAD",
                    "source_pillar": "steward",
                    "target_pillar": "gewu",
                    "severity": "HIGH",
                    "category": "REBUTTAL_EXPERIMENT_REQUIRED",
                    "claim_id": "CLM_REB",
                    "evidence_path": "results/rebuttal.tsv",
                    "blocking": False,
                    "status": "OPEN",
                    "created_at_utc": "2026-12-08T00:00:00Z",
                    "rebuttal_spec": "invalid-string-not-dict",
                }
            ],
        }
        bad_spec_ticket["ticket_bundle_sha256"] = evidence_pack.canonical_payload_sha256(
            bad_spec_ticket, "ticket_bundle_sha256"
        )
        bad_p = self.root / "ticket_bad_spec.json"
        bad_p.write_text(json.dumps(bad_spec_ticket, indent=2), encoding="utf-8")
        _, bad_defects, _ = evidence_pack.validate_defect_tickets(bad_p)
        self.assertTrue(any(d["rule"] == "INVALID_DEFECT_TICKET_ITEM" for d in bad_defects))

        # 3) Valid REBUTTAL_EXPERIMENT_REQUIRED ticket + rebuttal_spec migrates legacy DB cleanly
        rebuttal_spec = {
            "reviewer_question": "Test external OOD cohort with donor-grouped CV",
            "unit_of_inference": "donor",
            "required_controls": ["label_shuffle_null"],
        }
        good_ticket = {
            "schema_version": "suite.defect_ticket.v1.1",
            "created_at_utc": "2026-12-08T00:00:00Z",
            "project_id": "P6Study",
            "tickets": [
                {
                    "ticket_id": "TKT-REB-001",
                    "source_pillar": "steward",
                    "target_pillar": "gewu",
                    "severity": "HIGH",
                    "category": "REBUTTAL_EXPERIMENT_REQUIRED",
                    "claim_id": "CLM_REB",
                    "evidence_path": "results/rebuttal.tsv",
                    "blocking": True,
                    "status": "CLOSED_VERIFIED",
                    "created_at_utc": "2026-12-08T00:00:00Z",
                    "detail": "External OOD rebuttal experiment verified",
                    "rebuttal_spec": rebuttal_spec,
                }
            ],
        }
        good_ticket["ticket_bundle_sha256"] = evidence_pack.canonical_payload_sha256(
            good_ticket, "ticket_bundle_sha256"
        )
        good_p = self.root / "ticket_good_rebuttal.json"
        good_p.write_text(json.dumps(good_ticket, indent=2), encoding="utf-8")

        parsed_obj, defects, _ = evidence_pack.validate_defect_tickets(good_p)
        self.assertEqual(defects, [])
        self.assertIsNotNone(parsed_obj)
        self.assertEqual(parsed_obj["tickets"][0]["rebuttal_spec"], rebuttal_spec)

        ingested = world_model.ingest_defect_tickets(legacy_db, parsed_obj)
        self.assertEqual(ingested, 1)

        conn = sqlite3.connect(str(legacy_db))
        try:
            legacy_row = conn.execute(
                "SELECT ticket_id, category, status FROM defect_tickets WHERE ticket_id = 'TKT-LEGACY'"
            ).fetchone()
            self.assertEqual(tuple(legacy_row), ("TKT-LEGACY", "OVERCLAIM", "CLOSED_VERIFIED"))
            reb_row = conn.execute(
                "SELECT ticket_id, category, status, rebuttal_spec_json FROM defect_tickets WHERE ticket_id = 'TKT-REB-001'"
            ).fetchone()
            self.assertEqual(reb_row[0], "TKT-REB-001")
            self.assertEqual(reb_row[1], "REBUTTAL_EXPERIMENT_REQUIRED")
            self.assertEqual(reb_row[2], "CLOSED_VERIFIED")
            self.assertEqual(json.loads(reb_row[3]), rebuttal_spec)
        finally:
            conn.close()

    def test_p6_06_post_hoc_rebuttal_anti_harking_guard(self) -> None:
        proj = self.root / "proj_rebuttal"
        self._run_cli(
            "init",
            "--project-dir", str(proj),
            "--project-name", "P6Method",
            "--domain", "compbio",
            "--unit-of-inference", "donor",
        )
        res_dir = proj / "results"
        res_dir.mkdir(parents=True, exist_ok=True)
        res_tbl = res_dir / "rebuttal_metrics.tsv"
        res_tbl.write_text("cohort\tauroc\tpval\nOOD_Cohort\t0.84\t0.002\n", encoding="utf-8")

        ledger_p = proj / "00_governance" / "CLAIMS_LEDGER.tsv"
        ledger_p.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_REB\tresults/rebuttal_metrics.tsv\tcohort == 'OOD_Cohort'\tauroc\tvalue\t0.84\t0.001\tdonor\tPost-hoc rebuttal OOD AUROC\n",
            encoding="utf-8",
        )
        frz_p = proj / "00_governance" / "FROZEN_MANIFEST.tsv"
        self._run_cli("freeze", "--mode", "create", "--manifest", str(frz_p), "--root", str(proj), "--paths", str(res_tbl))

        claim_meta_p = proj / "claim_meta.json"
        claim_meta_p.write_text(
            json.dumps(
                {
                    "CLM_REB": {
                        "post_hoc_rebuttal": True,
                        "rebuttal_ticket_id": "TKT-REB-001",
                    }
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--project-id", "P6Method",
            "--strict-frozen",
            "--allowed-claim-scope", "PREDICTIVE_VALIDATED",
            "--claim-meta-json", str(claim_meta_p),
            "--output", str(bundle_p),
        )
        self.assertEqual(exp.returncode, 0, exp.stdout + exp.stderr)
        bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
        self.assertTrue(bundle["claims"][0]["post_hoc_rebuttal"])
        self.assertEqual(bundle["claims"][0]["rebuttal_ticket_id"], "TKT-REB-001")

        # 1) Disguised as preregistered in template -> CRITICAL OVERCLAIM + emitted defect ticket
        tmpl_bad = proj / "manuscript_bad.tmpl.md"
        tmpl_bad.write_text(
            "# Results\n"
            "Our preregistered analysis achieved OOD AUROC = {{CLAIM:CLM_REB}} across unseen donors.\n",
            encoding="utf-8",
        )
        emitted_p = proj / "emitted_tickets.json"
        vb_bad = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_bad),
            "--emit-defect-tickets", str(emitted_p),
        )
        self.assertEqual(vb_bad.returncode, 1)
        bad_rep = json.loads(vb_bad.stdout)
        self.assertEqual(bad_rep["status"], "REJECTED")
        disguise_defects = [d for d in bad_rep["defects"] if d["rule"] == "POST_HOC_DISGUISED_AS_PREREGISTERED"]
        self.assertEqual(len(disguise_defects), 1)
        self.assertEqual(disguise_defects[0]["severity"], "CRITICAL")
        self.assertEqual(disguise_defects[0]["category"], "OVERCLAIM")
        emitted = json.loads(emitted_p.read_text(encoding="utf-8"))
        self.assertEqual(emitted["tickets"][0]["category"], "OVERCLAIM")
        self.assertEqual(emitted["tickets"][0]["claim_id"], "CLM_REB")

        # 2) Disguised as Day-0 primary in compiled-only prose -> CRITICAL
        comp_bad = proj / "manuscript_bad.md"
        comp_bad.write_text(
            "# Results\n"
            "As a Day-0 primary endpoint, the OOD cohort reached AUROC = 0.84.\n",
            encoding="utf-8",
        )
        vb_comp_bad = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--compiled", str(comp_bad),
        )
        self.assertEqual(vb_comp_bad.returncode, 1)
        self.assertIn(
            "POST_HOC_DISGUISED_AS_PREREGISTERED",
            {d["rule"] for d in json.loads(vb_comp_bad.stdout)["defects"]},
        )

        # 2b) Disguised under a Preregistered section heading without explicit post-hoc disclosure -> CRITICAL
        tmpl_head_bad = proj / "manuscript_head_bad.tmpl.md"
        tmpl_head_bad.write_text(
            "## Pre-registered Primary Results\n"
            "The OOD cohort reached AUROC = {{CLAIM:CLM_REB}}.\n",
            encoding="utf-8",
        )
        vb_head_bad = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_head_bad),
        )
        self.assertEqual(vb_head_bad.returncode, 1)
        self.assertIn(
            "POST_HOC_DISGUISED_AS_PREREGISTERED",
            {d["rule"] for d in json.loads(vb_head_bad.stdout)["defects"]},
        )

        # 3) Explicit post-hoc rebuttal disclosure (negated preregistered) -> CLAIMS-VERIFIED
        tmpl_good = proj / "manuscript_good.tmpl.md"
        tmpl_good.write_text(
            "# Results\n"
            "In an exploratory post-hoc rebuttal analysis (not preregistered, distinct from Day-0 primary endpoints), "
            "the unseen OOD cohort achieved AUROC = {{CLAIM:CLM_REB}}.\n",
            encoding="utf-8",
        )
        vb_good = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_good),
        )
        self.assertEqual(vb_good.returncode, 0, vb_good.stdout + vb_good.stderr)
        good_rep = json.loads(vb_good.stdout)
        self.assertEqual(good_rep["status"], "EVIDENCE-BOUND")
        self.assertEqual(good_rep["tier"], "CLAIMS-VERIFIED")


if __name__ == "__main__":
    unittest.main()
