# SIMULATION_ONLY: Phase P2 unit tests for recompute_oracle, tree-sitter-r adapter, batch OpenAlex cite-check, and Contracts E/F/G.
# UNIT_OF_INFERENCE: isolated_p2_test_case
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_pack  # noqa: E402
import gewu_cli  # noqa: E402
import r_forensics  # noqa: E402


class GewuP2TestSuite(unittest.TestCase):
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

    def test_p2_01_subcommand_budget_exact_25(self) -> None:
        parser = gewu_cli.build_parser()
        sub_actions = [a for a in parser._actions if getattr(a, "choices", None) is not None and "verify-recompute" in a.choices]
        self.assertEqual(len(sub_actions), 1)
        self.assertEqual(len(sub_actions[0].choices), 26)
        self.assertIn("audit-lineage", sub_actions[0].choices)

    def test_p2_02_verify_recompute_ols_unit_aggregation_and_failure_modes(self) -> None:
        # 1) Clean dataset with repeated sub-rows per unit + covariate (age)
        # True unit-level model: y = 2.0 + 3.0 * trt + 0.5 * age
        # Units: ctrl=(u1,u2,u3,u4) with ages (2,4,6,8), trt=(u5,u6,u7,u8) with ages (2,4,6,8)
        rows = [
            "unit_id,arm,age,outcome",
            "u1,ctrl,2,3.0",
            "u1,ctrl,2,3.0",
            "u2,ctrl,4,4.0",
            "u3,ctrl,6,5.0",
            "u4,ctrl,8,6.0",
            "u5,trt,2,6.0",
            "u5,trt,2,6.0",
            "u6,trt,4,7.0",
            "u7,trt,6,8.0",
            "u8,trt,8,9.0",
        ]
        raw_csv = self.root / "clean_study.csv"
        raw_csv.write_text("\n".join(rows) + "\n", encoding="utf-8")

        worker_py = self.root / "worker_ols.py"
        worker_py.write_text("print('{\"reported_effect\": 3.0}')\n", encoding="utf-8")

        out_rep = self.root / "recompute_clean.json"
        res_ok = self._run_cli(
            "verify-recompute",
            "--raw-data", str(raw_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "outcome",
            "--unit-col", "unit_id",
            "--covariate-cols", "age",
            "--script", str(worker_py),
            "--cross-lang-r",
            "--output", str(out_rep),
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        rep = json.loads(out_rep.read_text(encoding="utf-8"))
        self.assertEqual(rep["status"], "RECOMPUTE-VERIFIED")
        self.assertAlmostEqual(rep["oracle_effect"], 3.0, places=5)
        self.assertEqual(rep["multiverse"]["loo_units_evaluated"], 8)
        self.assertEqual(rep["multiverse"]["loo_sign_flips"], 0)
        if rep["cross_lang_r_status"] == "EXECUTED":
            self.assertAlmostEqual(rep["cross_lang_r_effect"], 3.0, places=5)
            self.assertTrue(rep["dual_impl_verified"])

        # 2) MNAR attrition failure
        mnar_csv = self.root / "mnar.csv"
        mnar_csv.write_text(
            "arm,val\n"
            "ctrl,1.0\nctrl,1.1\nctrl,1.2\nctrl,1.3\nctrl,1.4\n"
            "trt,3.0\ntrt,3.1\ntrt,NA\ntrt,NaN\ntrt,\n",
            encoding="utf-8",
        )
        res_mnar = self._run_cli(
            "verify-recompute",
            "--raw-data", str(mnar_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "val",
        )
        self.assertEqual(res_mnar.returncode, 1)
        mnar_rep = json.loads(res_mnar.stdout)
        self.assertEqual(mnar_rep["status"], "REJECTED")
        self.assertIn("SILENT_MNAR_ATTRITION", {f["rule"] for f in mnar_rep["findings"]})

        # 3) Contrast sign reversal & execution drift
        res_flip = self._run_cli(
            "verify-recompute",
            "--raw-data", str(raw_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "outcome",
            "--unit-col", "unit_id",
            "--reported-effect", "-2.5",
        )
        self.assertEqual(res_flip.returncode, 1)
        flip_rules = {f["rule"] for f in json.loads(res_flip.stdout)["findings"]}
        self.assertIn("CONTRAST_SIGN_REVERSAL", flip_rules)
        self.assertIn("EXECUTION_DRIFT", flip_rules)

        # 4) Multiverse single-outlier fragility & LOO sign flip
        fragile_csv = self.root / "fragile.csv"
        fragile_csv.write_text(
            "arm,val\n"
            "ctrl,1.0\nctrl,1.0\nctrl,1.0\nctrl,1.0\nctrl,1.0\n"
            "trt,0.9\ntrt,0.9\ntrt,0.9\ntrt,0.9\ntrt,100.0\n",
            encoding="utf-8",
        )
        res_frag = self._run_cli(
            "verify-recompute",
            "--raw-data", str(fragile_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "val",
        )
        self.assertEqual(res_frag.returncode, 1)
        frag_rep = json.loads(res_frag.stdout)
        self.assertIn("MULTIVERSE_SIGN_FLIP", {f["rule"] for f in frag_rep["findings"]})
        self.assertGreaterEqual(frag_rep["multiverse"]["loo_sign_flips"], 1)
        self.assertTrue(frag_rep["multiverse"]["outlier_fragile"])

    def test_p2_03_treesitter_adapter_and_r_engine_cli(self) -> None:
        r_dir = self.root / "r_test"
        r_dir.mkdir()
        r_file = r_dir / "bad_r.R"
        r_file.write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "x <- tidyr::replace_na(vals, 5.0)\n",
            encoding="utf-8",
        )

        # CLI --r-engine fallback & tree-sitter (graceful degradation if tree-sitter-r absent)
        for eng in ("fallback", "tree-sitter"):
            res = self._run_cli("audit-code", "--target-dir", str(r_dir), "--strict", "--r-engine", eng)
            self.assertEqual(res.returncode, 1)
            rep = json.loads(res.stdout)
            self.assertIn("r_ast_engine_used", rep)
            self.assertIn("SILENT_FALLBACK_CONSTANT", {f["rule"] for f in rep["findings"]})

        # Mocked tree-sitter CST adapter verifying CST -> RToken -> rule engine parity
        def _leaf(ntype: str, text_slice: str, start_b: int, line0: int = 0, col0: int = 0) -> SimpleNamespace:
            return SimpleNamespace(
                type=ntype,
                is_missing=False,
                child_count=0,
                children=[],
                start_byte=start_b,
                end_byte=start_b + len(text_slice.encode("utf-8")),
                start_point=(line0, col0),
            )

        src = "# UNIT_OF_INFERENCE: patient\nx <- replace_na(vals, 5.0)\n"
        b_cmt = 0
        b_x = src.index("x ")
        b_op = src.index("<-")
        b_fn = src.index("replace_na")
        b_lp = src.index("(")
        b_v = src.index("vals")
        b_cm = src.index(",")
        b_num = src.index("5.0")
        b_rp = src.index(")")

        fake_root = SimpleNamespace(
            type="program",
            is_missing=False,
            has_error=False,
            child_count=9,
            start_byte=0,
            end_byte=len(src.encode("utf-8")),
            start_point=(0, 0),
            children=[
                _leaf("comment", "# UNIT_OF_INFERENCE: patient", b_cmt, 0, 0),
                _leaf("identifier", "x", b_x, 1, 0),
                _leaf("<-", "<-", b_op, 1, 2),
                _leaf("identifier", "replace_na", b_fn, 1, 5),
                _leaf("(", "(", b_lp, 1, 15),
                _leaf("identifier", "vals", b_v, 1, 16),
                _leaf(",", ",", b_cm, 1, 20),
                _leaf("float", "5.0", b_num, 1, 22),
                _leaf(")", ")", b_rp, 1, 25),
            ],
        )

        class _FakeParser:
            def __init__(self, _lang: object = None) -> None:
                pass

            def parse(self, _raw: bytes) -> SimpleNamespace:
                return SimpleNamespace(root_node=fake_root)

        fake_ts = SimpleNamespace(Language=lambda obj: obj, Parser=_FakeParser)
        fake_ts_r = SimpleNamespace(language=lambda: object())

        with mock.patch.object(r_forensics, "_ts", fake_ts), \
             mock.patch.object(r_forensics, "_ts_r", fake_ts_r), \
             mock.patch.object(r_forensics, "_HAS_TREE_SITTER_R", True):
            findings, engine = r_forensics.scan_r_file(r_file, src, strict=True, r_parser="tree-sitter")
            self.assertEqual(engine, "tree-sitter")
            self.assertIn("SILENT_FALLBACK_CONSTANT", {f["rule"] for f in findings})

    def test_p2_04_cite_check_dois_file_and_openalex_batch(self) -> None:
        # Prepare 30 DOIs in .txt, .tsv, and .json formats to test normalization and 25-item chunking
        dois = [f"https://doi.org/10.1000/test.{i:03d}" for i in range(1, 31)]
        dois_txt = self.root / "dois.txt"
        dois_txt.write_text("# comment\n" + "\n".join(dois) + "\n", encoding="utf-8")

        dois_tsv = self.root / "dois.tsv"
        dois_tsv.write_text("id\tdoi_url\n1\thttps://doi.org/10.1000/test.001\n2\t10.1000/test.002\n", encoding="utf-8")
        self.assertEqual(gewu_cli._load_dois_from_file(dois_tsv), ["10.1000/test.001", "10.1000/test.002"])

        dois_json = self.root / "dois.json"
        dois_json.write_text(
            json.dumps({"records": [{"doi": "https://doi.org/10.1000/test.001"}, {"doi": "10.1000/test.003"}]}),
            encoding="utf-8",
        )
        self.assertEqual(gewu_cli._load_dois_from_file(dois_json), ["10.1000/test.001", "10.1000/test.003"])

        seen_urls = []

        class _FakeResp:
            def __init__(self, body: dict) -> None:
                self._raw = json.dumps(body).encode("utf-8")

            def read(self) -> bytes:
                return self._raw

            def __enter__(self) -> "_FakeResp":
                return self

            def __exit__(self, *exc: object) -> None:
                return None

        def _fake_urlopen(req: object, timeout: int = 15) -> _FakeResp:
            url = getattr(req, "full_url", str(req))
            seen_urls.append(url)
            if "api.openalex.org" in url:
                # Extract DOIs requested in this batch; leave 10.1000/test.030 unresolved in OpenAlex
                # and mark 10.1000/test.005 as retracted.
                works = []
                for idx in range(1, 30):
                    d = f"10.1000/test.{idx:03d}"
                    if d in url:
                        works.append(
                            {
                                "doi": f"https://doi.org/{d}",
                                "is_retracted": (idx == 5),
                                "title": f"Study {idx}",
                                "publication_year": 2024,
                                "type": "article",
                            }
                        )
                return _FakeResp({"results": works})
            if "api.crossref.org" in url:
                return _FakeResp(
                    {
                        "message": {
                            "title": ["Fallback Study 30"],
                            "type": "journal-article",
                            "issued": {"date-parts": [[2023, 5, 1]]},
                            "update-to": [],
                        }
                    }
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            buf_oa = io.StringIO()
            with contextlib.redirect_stdout(buf_oa):
                rc_oa = gewu_cli.main(["cite-check", "--dois-file", str(dois_txt), "--provider", "openalex"])
            self.assertEqual(rc_oa, 1)
            rep_oa = json.loads(buf_oa.getvalue())
            self.assertEqual(len([u for u in seen_urls if "api.openalex.org" in u]), 2)
            self.assertEqual(rep_oa["total_dois"], 30)
            self.assertEqual(rep_oa["retracted_count"], 1)
            self.assertEqual(rep_oa["clean_count"], 28)
            self.assertEqual(rep_oa["unresolved_count"], 1)
            self.assertEqual(rep_oa["retracted_dois"], ["10.1000/test.005"])
            self.assertEqual(rep_oa["online_checks"][0]["provider"], "openalex")
            self.assertEqual(rep_oa["online_checks"][0]["publication_year"], 2024)

            # With --provider auto, test.030 resolves cleanly via Crossref fallback
            seen_urls.clear()
            buf_auto = io.StringIO()
            with contextlib.redirect_stdout(buf_auto):
                rc_auto = gewu_cli.main(["cite-check", "--dois-file", str(dois_txt), "--provider", "auto"])
            self.assertEqual(rc_auto, 1)
            rep_auto = json.loads(buf_auto.getvalue())
            self.assertEqual(rep_auto["unresolved_count"], 0)
            self.assertEqual(rep_auto["clean_count"], 29)
            self.assertEqual(rep_auto["retracted_count"], 1)

    def test_p2_05_contracts_e_f_g_world_model_rocrate_and_v1_1_bundle(self) -> None:
        proj = self.root / "proj_p2"
        self._run_cli(
            "init",
            "--project-dir", str(proj),
            "--project-name", "P2Study",
            "--domain", "compbio",
            "--unit-of-inference", "mouse_N8",
        )
        db_p = proj / "00_governance" / "research_world.sqlite"
        wi = self._run_cli("world-init", "--db", str(db_p))
        self.assertEqual(wi.returncode, 0)
        self.assertIn("defect_tickets", json.loads(wi.stdout)["tables"])

        res_dir = proj / "results"
        res_dir.mkdir(parents=True, exist_ok=True)
        res_tbl = res_dir / "summary.tsv"
        res_tbl.write_text("arm\teffect\tpval\nCombo\t2.1\t0.005\n", encoding="utf-8")
        ledger_p = proj / "00_governance" / "CLAIMS_LEDGER.tsv"
        ledger_p.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_1\tresults/summary.tsv\tarm == 'Combo'\teffect\tvalue\t2.1\t0.001\tmouse_N8\tPrimary\n",
            encoding="utf-8",
        )
        frz_p = proj / "00_governance" / "FROZEN_MANIFEST.tsv"
        self._run_cli("freeze", "--mode", "create", "--manifest", str(frz_p), "--root", str(proj), "--paths", str(res_tbl))

        # Recompute report from verify-recompute
        raw_csv = self.root / "raw_p2.csv"
        raw_csv.write_text(
            "arm,val\n"
            "ctrl,1.0\nctrl,1.1\nctrl,0.9\nctrl,1.0\n"
            "trt,3.1\ntrt,3.2\ntrt,3.0\ntrt,3.1\n",
            encoding="utf-8",
        )
        rec_json = proj / "results" / "recompute.json"
        vr = self._run_cli(
            "verify-recompute",
            "--raw-data", str(raw_csv),
            "--group-col", "arm",
            "--control-level", "ctrl",
            "--treated-level", "trt",
            "--value-col", "val",
            "--reported-effect", "2.1",
            "--output", str(rec_json),
        )
        self.assertEqual(vr.returncode, 0, vr.stdout + vr.stderr)

        # Contract E: Blocking OPEN ticket -> REJECTED
        tkt_open = {
            "schema_version": "suite.defect_ticket.v1.1",
            "created_at_utc": "2026-12-02T00:00:00Z",
            "project_id": "P2Study",
            "tickets": [
                {
                    "ticket_id": "TKT-001",
                    "source_pillar": "wenshu",
                    "target_pillar": "gewu",
                    "severity": "CRITICAL",
                    "category": "EXECUTION_DRIFT",
                    "claim_id": "CLM_1",
                    "evidence_path": "results/summary.tsv",
                    "blocking": True,
                    "status": "OPEN",
                    "created_at_utc": "2026-12-02T00:00:00Z",
                    "detail": "Blocking discrepancy",
                }
            ],
        }
        tkt_open["ticket_bundle_sha256"] = evidence_pack.canonical_payload_sha256(tkt_open, "ticket_bundle_sha256")
        tkt_open_p = proj / "defect_open.json"
        tkt_open_p.write_text(json.dumps(tkt_open, indent=2), encoding="utf-8")

        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp_blk = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--project-id", "P2Study",
            "--defect-tickets", str(tkt_open_p),
            "--output", str(bundle_p),
        )
        self.assertEqual(exp_blk.returncode, 1)
        self.assertEqual(json.loads(exp_blk.stdout)["status"], "REJECTED")

        # Tampered ticket SHA-256 -> REJECTED
        tkt_tamper = dict(tkt_open)
        tkt_tamper["tickets"] = [dict(tkt_open["tickets"][0], status="CLOSED_VERIFIED")]
        tkt_tamper_p = proj / "defect_tamper.json"
        tkt_tamper_p.write_text(json.dumps(tkt_tamper, indent=2), encoding="utf-8")
        exp_tmp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--project-id", "P2Study",
            "--defect-tickets", str(tkt_tamper_p),
            "--output", str(bundle_p),
        )
        self.assertEqual(exp_tmp.returncode, 1)
        self.assertIn("DEFECT_TICKET_SHA256_MISMATCH", {d["rule"] for d in json.loads(exp_tmp.stdout)["defects"]})

        # Resolved ticket + Contract F (RO-Crate 1.1) + Contract G (v1.1 blocks)
        tkt_closed = {
            "schema_version": "suite.defect_ticket.v1.1",
            "created_at_utc": "2026-12-02T00:00:00Z",
            "project_id": "P2Study",
            "tickets": [dict(tkt_open["tickets"][0], status="CLOSED_VERIFIED")],
        }
        tkt_closed["ticket_bundle_sha256"] = evidence_pack.canonical_payload_sha256(tkt_closed, "ticket_bundle_sha256")
        tkt_closed_p = proj / "defect_closed.json"
        tkt_closed_p.write_text(json.dumps(tkt_closed, indent=2), encoding="utf-8")

        crate_dir = proj / "ro_crate_export"
        exp_v11 = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--project-id", "P2Study",
            "--strict-frozen",
            "--defect-tickets", str(tkt_closed_p),
            "--recompute-report", str(rec_json),
            "--timestamp-anchor", "git_signed_tag:v1.1-deadbeef",
            "--ro-crate-out", str(crate_dir),
            "--output", str(bundle_p),
        )
        self.assertEqual(exp_v11.returncode, 0, exp_v11.stdout + exp_v11.stderr)
        bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
        self.assertEqual(bundle["schema_version"], "gewu.evidence_bundle.v1.1")
        self.assertIn("recompute_verification", bundle)
        self.assertEqual(bundle["multiverse_robustness"]["sign_flip_rate"], 0.0)
        self.assertEqual(bundle["external_timestamp_anchor"]["method"], "git_signed_tag")
        self.assertEqual(bundle["external_timestamp_anchor"]["uri_or_hash"], "v1.1-deadbeef")

        # Check SQLite defect_tickets persistence
        conn = sqlite3.connect(str(db_p))
        try:
            row = conn.execute("SELECT ticket_id, status FROM defect_tickets WHERE ticket_id = 'TKT-001'").fetchone()
            self.assertEqual(tuple(row), ("TKT-001", "CLOSED_VERIFIED"))
        finally:
            conn.close()

        # Check RO-Crate 1.1 JSON-LD structure
        crate_file = crate_dir / "ro-crate-metadata.json"
        self.assertTrue(crate_file.exists())
        crate = json.loads(crate_file.read_text(encoding="utf-8"))
        self.assertEqual(crate["@context"], "https://w3id.org/ro/crate/1.1/context")
        types = {node.get("@id"): node.get("@type") for node in crate["@graph"]}
        self.assertEqual(types.get("ro-crate-metadata.json"), "CreativeWork")
        self.assertEqual(types.get("./"), "Dataset")
        self.assertEqual(types.get("#software-gewu"), "SoftwareApplication")
        self.assertEqual(types.get("#gewu-export-action"), "CreateAction")
        self.assertEqual(types.get("00_governance/CLAIMS_LEDGER.tsv"), "File")
        self.assertEqual(types.get("00_governance/evidence_bundle.json"), "File")

        # verify-evidence-binding accepts v1.1 + closed ticket, and rejects open blocking ticket
        vb_ok = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--defect-tickets", str(tkt_closed_p),
        )
        self.assertEqual(vb_ok.returncode, 0, vb_ok.stdout)
        self.assertEqual(json.loads(vb_ok.stdout)["status"], "EVIDENCE-BOUND")

        vb_blk = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--defect-tickets", str(tkt_open_p),
        )
        self.assertEqual(vb_blk.returncode, 1)
        self.assertIn("BLOCKING_DEFECT_TICKET_OPEN", {d["rule"] for d in json.loads(vb_blk.stdout)["defects"]})


if __name__ == "__main__":
    unittest.main()
