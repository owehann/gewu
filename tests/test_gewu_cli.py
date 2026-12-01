# SIMULATION_ONLY: Unit test suite exercising all 17 subcommands, 10 AST audit rules of gewu_cli.py, and ANCHOR compatibility shims on isolated temp fixtures.
# UNIT_OF_INFERENCE: isolated_test_case
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = REPO_ROOT.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import gewu_cli  # noqa: E402


class GewuCliTestSuite(unittest.TestCase):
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

    def test_01_init_status_and_freeze(self) -> None:
        proj = self.root / "proj_a"
        res = self._run_cli(
            "init",
            "--project-dir",
            str(proj),
            "--project-name",
            "DemoStudy",
            "--domain",
            "compbio",
            "--unit-of-inference",
            "subject_N12",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((proj / "00_governance" / "DAY0_CONTRACT.md").exists())
        self.assertTrue((proj / "exploratory" / "README_QUARANTINE.md").exists())

        st_res = self._run_cli("status", "--project-dir", str(proj))
        self.assertEqual(st_res.returncode, 0)
        st = json.loads(st_res.stdout)
        self.assertFalse(st["day0_contract_ready"])
        self.assertGreater(st["day0_unresolved_slots"], 0)

        # Resolve Day-0 slots and freeze an input table
        day0 = proj / "00_governance" / "DAY0_CONTRACT.md"
        day0.write_text(day0.read_text(encoding="utf-8").replace("[REQUIRED:", "SPECIFIED:"), encoding="utf-8")

        data_file = proj / "results" / "l1_base.tsv"
        data_file.write_text("id\tval\ns1\t1.0\n", encoding="utf-8")
        manifest = proj / "00_governance" / "FROZEN_MANIFEST.tsv"
        frz = self._run_cli("freeze", "--mode", "create", "--manifest", str(manifest), "--paths", str(data_file))
        self.assertEqual(frz.returncode, 0, frz.stderr)

        v_ok = self._run_cli("freeze", "--mode", "verify", "--manifest", str(manifest))
        self.assertEqual(v_ok.returncode, 0)

        st2 = json.loads(self._run_cli("status", "--project-dir", str(proj)).stdout)
        self.assertTrue(st2["day0_contract_ready"])
        self.assertEqual(st2["freeze_status"], "PROVENANCE-INTACT")

        # Tamper frozen file -> verify must fail
        data_file.write_text("id\tval\ns1\t99.0\n", encoding="utf-8")
        v_bad = self._run_cli("freeze", "--mode", "verify", "--manifest", str(manifest))
        self.assertEqual(v_bad.returncode, 1)

    def test_02_shadow_diff(self) -> None:
        b = self.root / "base.tsv"
        s_ok = self.root / "shadow_ok.tsv"
        s_flip = self.root / "shadow_flip.tsv"
        b.write_text("unit\teffect\npval\nu1\t1.00\t0.02\nu2\t2.00\t0.04\n", encoding="utf-8")
        s_ok.write_text("unit\teffect\npval\nu1\t1.03\t0.0205\nu2\t1.98\t0.041\n", encoding="utf-8")
        s_flip.write_text("unit\teffect\npval\nu1\t-0.10\t0.02\nu2\t2.00\t0.04\n", encoding="utf-8")

        r1 = self._run_cli("shadow-diff", "--baseline", str(b), "--shadow", str(s_ok), "--key-cols", "unit")
        self.assertEqual(r1.returncode, 0)
        self.assertEqual(json.loads(r1.stdout)["decision"], "PROMOTE_SKIP_DOWNSTREAM")

        r2 = self._run_cli("shadow-diff", "--baseline", str(b), "--shadow", str(s_flip), "--key-cols", "unit")
        self.assertEqual(r2.returncode, 0)
        self.assertEqual(json.loads(r2.stdout)["decision"], "BATCH_RERUN_REQUIRED")

    def test_03_sandbox_step_keep_and_revert(self) -> None:
        proj = self.root / "proj_sbx"
        self._run_cli(
            "init", "--project-dir", str(proj), "--project-name", "Sbx", "--domain", "ml", "--unit-of-inference", "fold"
        )
        algo = proj / "exploratory" / "algo.py"
        algo.write_text(
            "import json\nfrom pathlib import Path\n"
            "Path('exploratory/metrics.json').write_text(json.dumps({'val_auc': 0.80}))\n",
            encoding="utf-8",
        )
        init_b = self._run_cli(
            "sandbox-step", "--project-dir", str(proj), "--target-files", "exploratory/algo.py", "--init-baseline"
        )
        self.assertEqual(init_b.returncode, 0)

        algo.write_text(
            "import json\nfrom pathlib import Path\n"
            "Path('exploratory/metrics.json').write_text(json.dumps({'val_auc': 0.85}))\n",
            encoding="utf-8",
        )
        keep_res = self._run_cli(
            "sandbox-step",
            "--project-dir", str(proj),
            "--target-files", "exploratory/algo.py",
            "--cmd", f"{sys.executable} exploratory/algo.py",
            "--metric-file", "exploratory/metrics.json",
            "--metric-key", "val_auc",
            "--direction", "maximize",
            "--baseline-val", "0.80",
            "--min-delta", "0.01",
            "--hypothesis", "Improved feature scaling",
        )
        self.assertEqual(keep_res.returncode, 0, keep_res.stderr)
        self.assertEqual(json.loads(keep_res.stdout)["decision"], "KEEP")

        good_bytes = algo.read_bytes()
        algo.write_text(
            "import json\nfrom pathlib import Path\n"
            "Path('exploratory/metrics.json').write_text(json.dumps({'val_auc': 0.72}))\n",
            encoding="utf-8",
        )
        rev_res = self._run_cli(
            "sandbox-step",
            "--project-dir", str(proj),
            "--target-files", "exploratory/algo.py",
            "--cmd", f"{sys.executable} exploratory/algo.py",
            "--metric-file", "exploratory/metrics.json",
            "--metric-key", "val_auc",
            "--direction", "maximize",
            "--baseline-val", "0.85",
            "--min-delta", "0.01",
            "--hypothesis", "Noisy polynomial terms",
        )
        self.assertEqual(rev_res.returncode, 0, rev_res.stderr)
        self.assertEqual(json.loads(rev_res.stdout)["decision"], "REVERTED")
        self.assertEqual(algo.read_bytes(), good_bytes)

        wiki_text = (proj / "00_governance" / "RESEARCH_WIKI.md").read_text(encoding="utf-8")
        self.assertIn("**KEEP**", wiki_text)
        self.assertIn("**REVERTED**", wiki_text)

        outside = proj / "results" / "mainline.py"
        outside.write_text("x = 1\n", encoding="utf-8")
        bad_scope = self._run_cli(
            "sandbox-step", "--project-dir", str(proj), "--target-files", "results/mainline.py", "--init-baseline"
        )
        self.assertNotEqual(bad_scope.returncode, 0)

        gproj = self.root / "proj_git_sbx"
        self._run_cli(
            "init", "--project-dir", str(gproj), "--project-name", "GitSbx", "--domain", "ml", "--unit-of-inference", "fold"
        )
        galgo = gproj / "exploratory" / "model.py"
        baseline_src = (
            "import json\nfrom pathlib import Path\n"
            "Path('exploratory/metrics.json').write_text(json.dumps({'loss': 0.50}))\n"
        )
        galgo.write_text(baseline_src, encoding="utf-8")
        subprocess.run(["git", "init"], cwd=str(gproj), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "tester@example.org"], cwd=str(gproj), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(gproj), check=True, capture_output=True)
        subprocess.run(["git", "add", "exploratory/model.py"], cwd=str(gproj), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "baseline"], cwd=str(gproj), check=True, capture_output=True)
        galgo.write_text(
            "import json\nfrom pathlib import Path\n"
            "Path('exploratory/metrics.json').write_text(json.dumps({'loss': 0.90}))\n",
            encoding="utf-8",
        )
        g_rev = self._run_cli(
            "sandbox-step",
            "--project-dir", str(gproj),
            "--target-files", "exploratory/model.py",
            "--cmd", f"{sys.executable} exploratory/model.py",
            "--metric-file", "exploratory/metrics.json",
            "--metric-key", "loss",
            "--direction", "minimize",
            "--baseline-val", "0.50",
            "--hypothesis", "Worse regularization",
        )
        self.assertEqual(g_rev.returncode, 0, g_rev.stderr)
        g_payload = json.loads(g_rev.stdout)
        self.assertEqual(g_payload["decision"], "REVERTED")
        self.assertEqual(g_payload["restore_mode"], "git_checkout_head")
        self.assertEqual(galgo.read_text(encoding="utf-8"), baseline_src)

    def test_04_audit_code_8_rules(self) -> None:
        clean_dir = self.root / "clean_code"
        clean_dir.mkdir()
        (clean_dir / "good.py").write_text(
            "# UNIT_OF_INFERENCE: subject_level_N12\n"
            "def summarize(vals):\n"
            "    return sum(vals) / max(len(vals), 1)\n",
            encoding="utf-8",
        )
        res_ok = self._run_cli("audit-code", "--target-dir", str(clean_dir), "--strict")
        self.assertEqual(res_ok.returncode, 0)
        self.assertEqual(json.loads(res_ok.stdout)["status"], "STATIC-CLEAN")

        bad_dir = self.root / "bad_code"
        bad_dir.mkdir()
        (bad_dir / "defects.py").write_text(
            "import numpy as np\n"
            "offsets = {'control': 0.0, 'treatment': 2.5}\n"
            "def f(row, x):\n"
            "    blended = 0.7 * row['mean'] + 0.3 * row['tool']\n"
            "    val = row.get('depth', 1000.0)\n"
            "    taut = x / x\n"
            "    noise = np.random.normal(0, 1)\n"
            "    pval = 0.001\n"
            "    return blended + val + taut + noise + pval\n"
            "def stat_check(a, b, df):\n"
            "    df['q'] = df.groupby('sample')['v'].rank(pct=True)\n"
            "    return ttest_ind(a, b)\n",
            encoding="utf-8",
        )
        res_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict")
        self.assertEqual(res_bad.returncode, 1)
        payload = json.loads(res_bad.stdout)
        rules_hit = {f["rule"] for f in payload["findings"]}
        expected = {
            "GROUP_KEYED_CONSTANT",
            "SCORE_DILUTION_BLEND",
            "SILENT_FALLBACK_CONSTANT",
            "ALGEBRAIC_TAUTOLOGY",
            "MISSING_UNIT_OF_INFERENCE",
            "WITHIN_SAMPLE_QUANTILE_THRESHOLD",
            "SYNTHETIC_RANDOM_IN_WORKER",
            "HARDCODED_PVALUE_OR_CLIP",
        }
        self.assertTrue(expected.issubset(rules_hit), f"Missing rules: {expected - rules_hit}")

    def test_05_audit_tables_and_verdict(self) -> None:
        tbl_dir = self.root / "tables"
        tbl_dir.mkdir()
        (tbl_dir / "bad.tsv").write_text(
            "sample\tpval\tsignal\n" + "\n".join(f"s{i}\t1.0\t{i}" for i in range(6)) + "\n",
            encoding="utf-8",
        )
        res_t = self._run_cli("audit-tables", "--results-dir", str(tbl_dir))
        self.assertEqual(res_t.returncode, 1)
        self.assertEqual(json.loads(res_t.stdout)["findings"][0]["rule"], "ZERO_VARIANCE_METRIC")

        src_file = self.root / "pipeline.py"
        src_file.write_text("x = 1\n", encoding="utf-8")
        ledger = self.root / "ledger.tsv"
        ledger.write_text("claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\nC1\tt.tsv\t*\tv\tvalue\t1.0\t0.01\tsubj\tok\n", encoding="utf-8")

        good_v = self.root / "verdict_ok.md"
        good_v.write_text(
            "## Fatal Flaws\nNone detected in `pipeline.py`.\n\n"
            "## Verification Evidence\nChecked `CLAIM:C1` against `pipeline.py`.\n\n"
            "## Verdict\n**STATIC-CLEAN** and **CLAIMS-VERIFIED**.\n",
            encoding="utf-8",
        )
        r_good = self._run_cli("audit-verdict", "--verdict", str(good_v), "--roots", str(self.root), "--ledger", str(ledger))
        self.assertEqual(r_good.returncode, 0, r_good.stdout)
        self.assertEqual(json.loads(r_good.stdout)["status"], "ADMISSIBLE")

        bad_v = self.root / "verdict_bad.md"
        bad_v.write_text(
            "## Fatal Flaws\nNone.\n\n## Verification Evidence\nChecked `ghost_file.py` and `CLAIM:MISSING`.\n\n## Verdict\nPASS\n",
            encoding="utf-8",
        )
        r_bad = self._run_cli("audit-verdict", "--verdict", str(bad_v), "--roots", str(self.root), "--ledger", str(ledger))
        self.assertEqual(r_bad.returncode, 1)
        rules = {d["rule"] for d in json.loads(r_bad.stdout)["defects"]}
        self.assertIn("BARE_PASS_FORBIDDEN", rules)
        self.assertIn("HALLUCINATED_FILE_REFERENCE", rules)
        self.assertIn("UNKNOWN_CLAIM_ID", rules)

    def test_06_cite_check_zotero_and_compile_docs(self) -> None:
        zdb = self.root / "zotero.sqlite"
        conn = sqlite3.connect(str(zdb))
        conn.executescript(
            """
            CREATE TABLE items (itemID INTEGER PRIMARY KEY, key TEXT);
            CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
            CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
            CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
            INSERT INTO items VALUES (1, 'KEY001');
            INSERT INTO fields VALUES (1, 'title'), (2, 'DOI'), (3, 'date'), (4, 'publicationTitle');
            INSERT INTO itemDataValues VALUES (1, 'Verifiable Autonomous Discovery'), (2, '10.1000/test.doi'), (3, '2025'), (4, 'Bioinformatics');
            INSERT INTO itemData VALUES (1, 1, 1), (1, 2, 2), (1, 3, 3), (1, 4, 4);
            """
        )
        conn.commit()
        conn.close()

        bib = self.root / "refs.bib"
        bib.write_text("@article{k, doi={10.1038/s41586-023-06792-0}}\n", encoding="utf-8")

        cc = self._run_cli("cite-check", "--bib", str(bib), "--zotero-db", str(zdb), "--zotero-query", "Verifiable")
        self.assertEqual(cc.returncode, 0, cc.stderr)
        cc_json = json.loads(cc.stdout)
        self.assertEqual(cc_json["zotero_hits_count"], 1)
        self.assertIn("10.1038/s41586-023-06792-0", cc_json["extracted_dois"])

        src_tbl = self.root / "metrics.tsv"
        src_tbl.write_text("regime\tf1\nGEWU\t0.965\nBaseline\t0.250\n", encoding="utf-8")
        ledger = self.root / "claims.tsv"
        ledger.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "GEWU_F1\tmetrics.tsv\tregime == 'GEWU'\tf1\tvalue\t0.965\t0.001\tscenario\tBenchmark F1\n",
            encoding="utf-8",
        )
        tmpl = self.root / "doc.tmpl.md"
        tmpl.write_text("Measured F1 is {{CLAIM:GEWU_F1:.3f}}.\n", encoding="utf-8")
        out_doc = self.root / "doc.md"

        comp_ok = self._run_cli(
            "compile-docs", "--ledger", str(ledger), "--root", str(self.root),
            "--template", str(tmpl), "--output", str(out_doc), "--strict-prose",
        )
        self.assertEqual(comp_ok.returncode, 0, comp_ok.stdout)
        self.assertEqual(out_doc.read_text(encoding="utf-8"), "Measured F1 is 0.965.\n")

        tmpl_hype = self.root / "hype.tmpl.md"
        tmpl_hype.write_text("We pioneered a newly invented algorithm with {{CLAIM:GEWU_F1:.3f}}.\n", encoding="utf-8")
        comp_bad = self._run_cli(
            "compile-docs", "--ledger", str(ledger), "--root", str(self.root),
            "--template", str(tmpl_hype), "--output", str(out_doc), "--strict-prose",
        )
        self.assertEqual(comp_bad.returncode, 1)

    def test_07_audit_privacy_catches_synthetic_leaks_and_repo_is_clean(self) -> None:
        leak_dir = self.root / "leak_check"
        leak_dir.mkdir()
        home_token = "/" + "Users" + "/alice_private/work"
        ip_token = "192.168." + "10.55"
        api_token = "sk-" + "X" * 24
        (leak_dir / "config.txt").write_text(f"path={home_token}\nip={ip_token}\nkey={api_token}\n", encoding="utf-8")

        res_leak = self._run_cli("audit-privacy", "--target-dir", str(leak_dir))
        self.assertEqual(res_leak.returncode, 1)
        rules = {f["rule"] for f in json.loads(res_leak.stdout)["findings"]}
        self.assertEqual(rules, {"LOCAL_HOME_PATH", "PRIVATE_RFC1918_IP", "SECRET_OR_TOKEN"})

        res_repo = self._run_cli("audit-privacy", "--target-dir", str(REPO_ROOT))
        self.assertEqual(res_repo.returncode, 0, res_repo.stdout)

    def test_08_world_model_blind_arena_power_lock_and_anti_leniency(self) -> None:
        wdb = self.root / "research_world.sqlite"
        wi = self._run_cli("world-init", "--db", str(wdb))
        self.assertEqual(wi.returncode, 0, wi.stderr)
        self.assertIn("blind_registry", json.loads(wi.stdout)["tables"])

        wr = self._run_cli(
            "world-register-cohort",
            "--db", str(wdb),
            "--cohort-id", "COH_VAL_01",
            "--accession", "GSE000001",
            "--regimen", "anti-PD-1",
            "--modality", "RNA-seq",
            "--role", "VALIDATION_LOCKED",
            "--total-n", "30",
            "--clean-pretreat-tumor-n", "18",
            "--gene-coverage", "0.95",
        )
        self.assertEqual(wr.returncode, 0, wr.stderr)

        cand_json = self.root / "cands.json"
        cand_json.write_text(
            json.dumps([
                {"name": "FamousPaper_Sig", "category": "PRIOR_LITERATURE", "definition": {"genes": ["A", "B"]}},
                {"name": "NovelRatio_Sig", "category": "NOVEL_STOICHIOMETRY", "definition": {"pos": ["C"], "neg": ["D"]}},
            ]),
            encoding="utf-8",
        )
        blinded_json = self.root / "blinded.json"
        bs = self._run_cli(
            "blind-seal", "--candidates-json", str(cand_json), "--db", str(wdb), "--blinded-out", str(blinded_json), "--salt", "testsalt"
        )
        self.assertEqual(bs.returncode, 0, bs.stderr)
        blinded_data = json.loads(blinded_json.read_text(encoding="utf-8"))
        self.assertEqual(len(blinded_data), 2)
        self.assertNotIn("FamousPaper_Sig", json.dumps(blinded_data))

        arena_tsv = self.root / "arena.tsv"
        arena_tsv.write_text(
            "blind_id\tmeta_effect_g\tmeta_p\tmeta_fdr\tloco_sign_stable\tfinal_verdict\n"
            f"{blinded_data[0]['blind_id']}\t0.15\t0.42\t0.60\t0\tPRIOR_OR_CANDIDATE_FAILED_REPLICATION\n"
            f"{blinded_data[1]['blind_id']}\t0.85\t0.002\t0.004\t1\tCONFIRMED_ROBUST\n",
            encoding="utf-8",
        )
        unsealed_tsv = self.root / "unsealed.tsv"
        bu = self._run_cli(
            "blind-unseal", "--arena-tsv", str(arena_tsv), "--db", str(wdb), "--out-tsv", str(unsealed_tsv)
        )
        self.assertEqual(bu.returncode, 0, bu.stderr)
        self.assertIn("FamousPaper_Sig", unsealed_tsv.read_text(encoding="utf-8"))

        pwr_tsv = self.root / "power.tsv"
        dp = self._run_cli("design-power", "--effect-g", "0.80", "--ratios", "1.0,2.333", "--out-tsv", str(pwr_tsv))
        self.assertEqual(dp.returncode, 0, dp.stderr)
        self.assertTrue(pwr_tsv.exists())

        model_json = self.root / "frozen_model.json"
        model_json.write_text(json.dumps({"weights": {"G1": 1.0, "G2": -1.0}}), encoding="utf-8")
        la1 = self._run_cli(
            "lock-assay", "--mode", "create", "--db", str(wdb),
            "--lock-id", "LOCK_01", "--target-assay", "10x_Atera", "--model-json", str(model_json),
        )
        self.assertEqual(la1.returncode, 0, la1.stderr)
        la2 = self._run_cli(
            "lock-assay", "--mode", "verify", "--db", str(wdb),
            "--lock-id", "LOCK_01", "--target-assay", "10x_Atera", "--model-json", str(model_json),
        )
        self.assertEqual(la2.returncode, 0, la2.stderr)

        tbl = self.root / "m.tsv"
        tbl.write_text("cohort\tval\nCOH_VAL_01\t0.5\n", encoding="utf-8")
        ldg = self.root / "l.tsv"
        ldg.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "M1\tm.tsv\tcohort == 'COH_VAL_01'\tval\tvalue\t0.5\t0.001\tpatient\tok\n",
            encoding="utf-8",
        )
        t_weasel = self.root / "weasel.tmpl.md"
        t_weasel.write_text("COH_VAL_01 showed marginally significant results ({{CLAIM:M1}}).\n", encoding="utf-8")
        cw = self._run_cli(
            "compile-docs", "--ledger", str(ldg), "--root", str(self.root),
            "--template", str(t_weasel), "--output", str(self.root / "weasel.md"),
            "--strict-prose", "--world-db", str(wdb),
        )
        self.assertEqual(cw.returncode, 1)
        self.assertEqual(json.loads(cw.stdout)["prose_violations"][0]["rule"], "BANNED_LENIENCY_WEASEL_PHRASE")

        t_cherry = self.root / "cherry.tmpl.md"
        t_cherry.write_text("Selected cohort effect is {{CLAIM:M1}}.\n", encoding="utf-8")
        cc = self._run_cli(
            "compile-docs", "--ledger", str(ldg), "--root", str(self.root),
            "--template", str(t_cherry), "--output", str(self.root / "cherry.md"),
            "--strict-prose", "--world-db", str(wdb),
        )
        self.assertEqual(cc.returncode, 1)
        self.assertEqual(json.loads(cc.stdout)["prose_violations"][0]["rule"], "MISSING_REGISTERED_VALIDATION_COHORTS")

    def test_09_audit_code_ephemeral_tmp_and_within_unit_zscore_rules(self) -> None:
        bad_dir = self.root / "bad_v2_rules"
        bad_dir.mkdir()
        (bad_dir / "ephemeral_and_z.py").write_text(
            "# UNIT_OF_INFERENCE: independent_patient\n"
            "import numpy as np\n"
            "from pathlib import Path\n"
            "RAW_DIR = Path('/tmp/raw_geo_cache/slices')\n"
            "def score_slice(vals):\n"
            "    return (vals - np.mean(vals)) / np.std(vals)\n"
            "def run_slice(x):\n"
            "    z = score_slice(x)\n"
            "    return z > 0.5\n",
            encoding="utf-8",
        )
        (bad_dir / "ephemeral_r.R").write_text(
            "# UNIT_OF_INFERENCE: independent_patient\n"
            "raw_dir <- '/tmp/visium_slices'\n",
            encoding="utf-8",
        )
        res_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict")
        self.assertEqual(res_bad.returncode, 1)
        bad_payload = json.loads(res_bad.stdout)
        rules_hit = {f["rule"] for f in bad_payload["findings"]}
        self.assertIn("EPHEMERAL_TMP_DATA_PATH", rules_hit)
        self.assertIn("WITHIN_UNIT_ZSCORE_THRESHOLD_TAUTOLOGY", rules_hit)
        self.assertGreaterEqual(bad_payload["critical_count"], 3)

        good_dir = self.root / "good_v2_rules"
        good_dir.mkdir()
        (good_dir / "pooled_clean.py").write_text(
            "# UNIT_OF_INFERENCE: independent_patient\n"
            "# COHORT_POOLED_THRESHOLD: pooled log2(CP10k+1) quantile across all slices\n"
            "import numpy as np\n"
            "from pathlib import Path\n"
            "RAW_DIR = Path('data/raw_geo/slices')\n"
            "def zscore_within_cohort(mat):\n"
            "    return (mat - np.mean(mat, axis=1, keepdims=True)) / np.std(mat, axis=1, keepdims=True)\n"
            "def call_positive(raw_vals, pooled_cutoff):\n"
            "    return raw_vals > pooled_cutoff\n",
            encoding="utf-8",
        )
        res_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict")
        self.assertEqual(res_good.returncode, 0, res_good.stdout)
        self.assertEqual(json.loads(res_good.stdout)["status"], "STATIC-CLEAN")

    def test_10_legacy_anchor_shim_parity(self) -> None:
        anchor_scripts = WORKSPACE_ROOT / "ANCHOR-Research-OS" / "scripts"
        shim_cli = anchor_scripts / "anchor_cli.py"
        if not shim_cli.exists():
            self.skipTest("Standalone gewu repo without sibling ANCHOR-Research-OS archive")
        sys.path.insert(0, str(anchor_scripts))
        import anchor_cli  # noqa: E402
        self.assertTrue(hasattr(anchor_cli, "_read_table_rows"))
        self.assertTrue(hasattr(anchor_cli, "cmd_audit_code"))
        self.assertEqual(gewu_cli.BANNED_HYPE_PATTERNS, anchor_cli.BANNED_HYPE_PATTERNS)

        clean_dir = self.root / "shim_clean"
        clean_dir.mkdir()
        (clean_dir / "ok.py").write_text("# UNIT_OF_INFERENCE: subject\nx = 1\n", encoding="utf-8")
        res = subprocess.run(
            [sys.executable, str(shim_cli), "audit-code", "--target-dir", str(clean_dir), "--strict"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "STATIC-CLEAN")

    def test_11_export_evidence_pack_and_verify_binding(self) -> None:
        import hashlib
        import evidence_pack  # noqa: E402

        proj = self.root / "proj_ep"
        self._run_cli(
            "init",
            "--project-dir", str(proj),
            "--project-name", "SpatialDemo",
            "--domain", "compbio",
            "--unit-of-inference", "patient_N8",
        )
        res_dir = proj / "results"
        res_dir.mkdir(parents=True, exist_ok=True)
        res_tbl = res_dir / "summary.tsv"
        res_tbl.write_text(
            "arm\tfdr\tpval\teffect_g\tci_low\tci_high\tn_units\n"
            "Combo_vs_IgG\t0.012\t0.003\t1.15\t0.42\t1.88\t8\n"
            "Fcgr4_Null\t0.243\t0.180\t0.11\t-0.31\t0.53\t8\n",
            encoding="utf-8",
        )
        ledger = proj / "00_governance" / "CLAIMS_LEDGER.tsv"
        ledger.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_POS\tresults/summary.tsv\tarm == 'Combo_vs_IgG'\teffect_g\tvalue\t1.15\t0.001\tpatient_N8\tPrimary positive metric\n"
            "CLM_NULL\tresults/summary.tsv\tarm == 'Fcgr4_Null'\tfdr\tvalue\t0.243\t0.001\tpatient_N8\tMandatory null disclosure\n",
            encoding="utf-8",
        )
        frz_manifest = proj / "00_governance" / "FROZEN_MANIFEST.tsv"
        self._run_cli("freeze", "--mode", "create", "--manifest", str(frz_manifest), "--root", str(proj), "--paths", str(res_tbl))

        # Build a valid Danqing fidelity certificate (danqing.fidelity_certificate.v1.0)
        fig_pdf = proj / "figures" / "fig1.pdf"
        fig_pdf.parent.mkdir(parents=True, exist_ok=True)
        fig_pdf.write_bytes(b"%PDF-1.7\n%mock-vector\n")
        fig_sha = hashlib.sha256(fig_pdf.read_bytes()).hexdigest()
        cert_obj = {
            "schema_version": "danqing.fidelity_certificate.v1.0",
            "modality": "figure",
            "inputs": [],
            "outputs": [{"role": "output", "path": "figures/fig1.pdf", "sha256": fig_sha, "bytes": len(fig_pdf.read_bytes())}],
            "gates": {"G0": {"passed": True}, "G6": {"passed": True}},
            "all_gates_passed": True,
        }
        cert_obj["certificate_sha256"] = evidence_pack.canonical_payload_sha256(cert_obj, "certificate_sha256")
        cert_path = proj / "figures" / "fig1.cert.json"
        cert_path.write_text(json.dumps(cert_obj, indent=2), encoding="utf-8")

        fig_assets_json = proj / "fig_assets.json"
        fig_assets_json.write_text(
            json.dumps([
                {
                    "fig_num": 1,
                    "figure_ref": "Fig. 1",
                    "panel_ids": ["1a", "1b"],
                    "path": "figures/fig1.pdf",
                    "sha256": fig_sha,
                    "danqing_cert_path": "figures/fig1.cert.json",
                    "danqing_cert_sha256": cert_obj["certificate_sha256"],
                }
            ]),
            encoding="utf-8",
        )
        nulls_json = proj / "nulls.json"
        nulls_json.write_text(
            json.dumps([
                {
                    "finding_id": "NULL-001",
                    "claim_id": "CLM_NULL",
                    "summary": "Fcgr4 null difference (FDR = 0.243)",
                    "required_keywords": ["Fcgr4", "0.243"],
                    "mandatory_disclosure": True,
                }
            ]),
            encoding="utf-8",
        )

        # Negative check on export-evidence-pack: tampered danqing cert must fail
        bad_cert = dict(cert_obj)
        bad_cert["all_gates_passed"] = False
        bad_cert["certificate_sha256"] = evidence_pack.canonical_payload_sha256(bad_cert, "certificate_sha256")
        bad_cert_path = proj / "figures" / "fig1_bad.cert.json"
        bad_cert_path.write_text(json.dumps(bad_cert), encoding="utf-8")
        bundle_out = proj / "00_governance" / "evidence_bundle.json"
        exp_bad = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "DESCRIPTIVE_ONLY",
            "--strict-frozen",
            "--danqing-certs", str(bad_cert_path),
            "--output", str(bundle_out),
        )
        self.assertEqual(exp_bad.returncode, 1)

        # Positive export-evidence-pack
        exp_ok = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "DESCRIPTIVE_ONLY",
            "--strict-frozen",
            "--null-findings-json", str(nulls_json),
            "--figure-assets-json", str(fig_assets_json),
            "--danqing-certs", str(cert_path),
            "--output", str(bundle_out),
        )
        self.assertEqual(exp_ok.returncode, 0, exp_ok.stdout + exp_ok.stderr)
        bundle_data = json.loads(bundle_out.read_text(encoding="utf-8"))
        self.assertEqual(bundle_data["schema_version"], "gewu.evidence_bundle.v1.0")
        self.assertEqual(evidence_pack.canonical_payload_sha256(bundle_data, "bundle_sha256"), bundle_data["bundle_sha256"])

        # Prepare clean Wenshu template, compiled md (with negated limitation phrase), docx, and manifest
        deliv = proj / "deliverables"
        deliv.mkdir(parents=True, exist_ok=True)
        tmpl_p = deliv / "manuscript.tmpl.md"
        comp_p = deliv / "manuscript_compiled.md"
        docx_p = deliv / "manuscript.docx"
        tmpl_p.write_text(
            "# Results\nPrimary g={{CLAIM:CLM_POS:.2f}}. Null Fcgr4 FDR={{CLAIM:CLM_NULL:.3f}}.\n"
            "Limitation: this descriptive cohort cannot establish causal mechanisms.\n",
            encoding="utf-8",
        )
        comp_p.write_text(
            "# Results\nPrimary g=1.15. Null Fcgr4 FDR=0.243.\n"
            "Limitation: this descriptive cohort cannot establish causal mechanisms.\n",
            encoding="utf-8",
        )
        docx_p.write_bytes(b"PK\x03\x04mockdocx")
        w_manifest = {
            "schema_version": "wenshu.compile_manifest.v1.0",
            "created_at_utc": "2026-12-01T12:00:00Z",
            "producer": {"tool": "wenshu", "version": "0.1.0"},
            "bundle_sha256": bundle_data["bundle_sha256"],
            "claims_ledger_sha256": bundle_data["claims_ledger_sha256"],
            "claims_used": ["CLM_POS", "CLM_NULL"],
            "template_md_path": "deliverables/manuscript.tmpl.md",
            "template_md_sha256": hashlib.sha256(tmpl_p.read_bytes()).hexdigest(),
            "compiled_md_path": "deliverables/manuscript_compiled.md",
            "compiled_md_sha256": hashlib.sha256(comp_p.read_bytes()).hexdigest(),
            "docx_path": "deliverables/manuscript.docx",
            "docx_sha256": hashlib.sha256(docx_p.read_bytes()).hexdigest(),
        }
        w_manifest["manifest_sha256"] = evidence_pack.canonical_payload_sha256(w_manifest, "manifest_sha256")
        w_manifest_p = deliv / "manuscript.wenshu_manifest.json"
        w_manifest_p.write_text(json.dumps(w_manifest, indent=2), encoding="utf-8")

        v_ok = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--manifest", str(w_manifest_p),
        )
        self.assertEqual(v_ok.returncode, 0, v_ok.stdout)
        self.assertEqual(json.loads(v_ok.stdout)["status"], "EVIDENCE-BOUND")

        # Adversarial Check 1: Scope overclaim in compiled prose
        comp_overclaim = deliv / "bad_overclaim.md"
        comp_overclaim.write_text("Primary g=1.15. Null Fcgr4 FDR=0.243. Factor X causally drives response.\n", encoding="utf-8")
        v_over = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--compiled", str(comp_overclaim),
        )
        self.assertEqual(v_over.returncode, 1)
        self.assertIn("SCOPE_OVERCLAIM_VIOLATION", {d["rule"] for d in json.loads(v_over.stdout)["defects"]})

        # Adversarial Check 2: Omitted mandatory null claim & keyword
        tmpl_omit = deliv / "bad_omit.tmpl.md"
        comp_omit = deliv / "bad_omit.md"
        tmpl_omit.write_text("Primary g={{CLAIM:CLM_POS:.2f}}.\n", encoding="utf-8")
        comp_omit.write_text("Primary g=1.15.\n", encoding="utf-8")
        v_omit = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--template", str(tmpl_omit),
            "--compiled", str(comp_omit),
        )
        self.assertEqual(v_omit.returncode, 1)
        omit_rules = {d["rule"] for d in json.loads(v_omit.stdout)["defects"]}
        self.assertIn("MANDATORY_NULL_CLAIM_OMITTED", omit_rules)
        self.assertIn("MANDATORY_NULL_KEYWORD_OMITTED", omit_rules)

        # Adversarial Check 3: Tampered wenshu_manifest
        bad_wm = dict(w_manifest)
        bad_wm["compiled_md_sha256"] = "0" * 64
        bad_wm_p = deliv / "bad.wenshu_manifest.json"
        bad_wm_p.write_text(json.dumps(bad_wm), encoding="utf-8")
        v_badm = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--manifest", str(bad_wm_p),
        )
        self.assertEqual(v_badm.returncode, 1)
        self.assertIn("MANIFEST_SHA256_MISMATCH", {d["rule"] for d in json.loads(v_badm.stdout)["defects"]})

        # Adversarial Check 4: Privacy leak in deliverable
        comp_leak = deliv / "bad_leak.md"
        home_token = "/" + "Users" + "/alice_private/project"
        comp_leak.write_text(f"Primary g=1.15. Null Fcgr4 FDR=0.243. Path={home_token}\n", encoding="utf-8")
        v_leak = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--compiled", str(comp_leak),
        )
        self.assertEqual(v_leak.returncode, 1)
        self.assertIn("PRIVACY_LEAK_IN_DELIVERABLE", {d["rule"] for d in json.loads(v_leak.stdout)["defects"]})

        # Adversarial Check 5: Tampered CLAIMS_LEDGER.tsv after export
        ledger.write_text(ledger.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8")
        v_ldg = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--manifest", str(w_manifest_p),
        )
        self.assertEqual(v_ldg.returncode, 1)
        self.assertIn("CLAIMS_LEDGER_SHA256_MISMATCH", {d["rule"] for d in json.loads(v_ldg.stdout)["defects"]})

    def test_12_wp2_verdict_and_binding_regressions(self) -> None:
        import hashlib
        import evidence_pack  # noqa: E402

        proj = self.root / "proj_reg"
        self._run_cli(
            "init",
            "--project-dir", str(proj),
            "--project-name", "RegDemo",
            "--domain", "compbio",
            "--unit-of-inference", "patient_N6",
        )
        res_dir = proj / "results"
        res_dir.mkdir(parents=True, exist_ok=True)
        res_tbl = res_dir / "metrics.tsv"
        res_tbl.write_text("arm\teffect\tfdr\nA\t1.4\t0.02\n", encoding="utf-8")
        ledger = proj / "00_governance" / "CLAIMS_LEDGER.tsv"
        ledger.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_1\tresults/metrics.tsv\tarm == 'A'\teffect\tvalue\t1.4\t0.001\tpatient_N6\tok\n",
            encoding="utf-8",
        )
        design_audit_p = proj / "00_governance" / "DESIGN_AUDIT.json"
        design_audit_p.write_text(json.dumps({"allowed_claim_scope": "ASSOCIATIVE", "primary_unit_of_inference": "patient_N6"}), encoding="utf-8")
        bib_p = proj / "refs.bib"
        bib_p.write_text("@article{k1, doi={10.1038/s41586-023-06792-0}}\n", encoding="utf-8")
        other_bib_p = proj / "other_refs.bib"
        other_bib_p.write_text("@article{k2, doi={10.1038/s41586-024-00001-0}}\n", encoding="utf-8")

        # 1) REJECTED verdict whose preamble mentions "ADMISSIBLE or REJECTED" must parse as REJECTED and fail export
        rej_verdict = proj / "00_governance" / "verdict_rej.md"
        rej_verdict.write_text(
            "# Audit Rubric\nOutcome must be ADMISSIBLE or REJECTED.\n\n"
            "## Fatal Flaws\nConfounded contrast.\n\n"
            "## Verification Evidence\nChecked `CLM_1`.\n\n"
            "## Verdict\n**REJECTED** pending controls.\n",
            encoding="utf-8",
        )
        parsed_rej = evidence_pack._parse_verdict_receipt(rej_verdict, proj, gewu_cli._sha256_file)
        self.assertEqual(parsed_rej["tier"], "REJECTED")
        bundle_out = proj / "00_governance" / "evidence_bundle.json"
        exp_rej = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--citations-bib", str(bib_p),
            "--verdicts", str(rej_verdict),
            "--output", str(bundle_out),
        )
        self.assertEqual(exp_rej.returncode, 1)
        self.assertIn("REJECTED", exp_rej.stdout)

        # Positive export with ADMISSIBLE verdict + Danqing cert + DESIGN_AUDIT + citations bib
        adm_verdict = proj / "00_governance" / "verdict_adm.md"
        adm_verdict.write_text(
            "- author_session_id: builder_1\n- reviewer_session_id: steward_2\n\n"
            "## Fatal Flaws\nNone.\n\n## Verification Evidence\nChecked `CLM_1`.\n\n## Verdict\n**ADMISSIBLE**.\n",
            encoding="utf-8",
        )
        fig_pdf = proj / "figures" / "fig1.pdf"
        fig_pdf.parent.mkdir(parents=True, exist_ok=True)
        fig_pdf.write_bytes(b"%PDF-1.7\n")
        cert_obj = {
            "schema_version": "danqing.fidelity_certificate.v1.0",
            "modality": "figure",
            "inputs": [],
            "outputs": [],
            "gates": {"G0": {"passed": True}},
            "all_gates_passed": True,
        }
        cert_obj["certificate_sha256"] = evidence_pack.canonical_payload_sha256(cert_obj, "certificate_sha256")
        cert_p = proj / "figures" / "fig1.cert.json"
        cert_p.write_text(json.dumps(cert_obj), encoding="utf-8")

        exp_ok = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--citations-bib", str(bib_p),
            "--verdicts", str(adm_verdict),
            "--danqing-certs", str(cert_p),
            "--output", str(bundle_out),
        )
        self.assertEqual(exp_ok.returncode, 0, exp_ok.stdout)
        bundle_data = json.loads(bundle_out.read_text(encoding="utf-8"))

        deliv = proj / "deliverables"
        deliv.mkdir(parents=True, exist_ok=True)
        tmpl_p = deliv / "ms.tmpl.md"
        comp_p = deliv / "ms.md"
        tmpl_p.write_text("Effect={{CLAIM:CLM_1}}.\n", encoding="utf-8")
        comp_p.write_text("Effect=1.4.\n", encoding="utf-8")

        # 2) Unresolved {{CLAIM:...}} in compiled_md -> UNRESOLVED_CLAIM_PLACEHOLDER
        comp_unres = deliv / "ms_unresolved.md"
        comp_unres.write_text("Effect={{CLAIM:CLM_1}}.\n", encoding="utf-8")
        v_unres = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--compiled", str(comp_unres),
        )
        self.assertEqual(v_unres.returncode, 1)
        self.assertIn("UNRESOLVED_CLAIM_PLACEHOLDER", {d["rule"] for d in json.loads(v_unres.stdout)["defects"]})

        # 3) citations_bib_sha256 mismatch between bundle and wenshu_manifest -> MANIFEST_CITATIONS_BIB_MISMATCH
        wm_bad_bib = {
            "schema_version": "wenshu.compile_manifest.v1.0",
            "created_at_utc": "2026-12-01T12:00:00Z",
            "producer": {"tool": "wenshu", "version": "0.1.0"},
            "bundle_sha256": bundle_data["bundle_sha256"],
            "claims_ledger_sha256": bundle_data["claims_ledger_sha256"],
            "claims_used": ["CLM_1"],
            "citations_bib_path": "other_refs.bib",
            "citations_bib_sha256": hashlib.sha256(other_bib_p.read_bytes()).hexdigest(),
            "template_md_path": "deliverables/ms.tmpl.md",
            "template_md_sha256": hashlib.sha256(tmpl_p.read_bytes()).hexdigest(),
            "compiled_md_path": "deliverables/ms.md",
            "compiled_md_sha256": hashlib.sha256(comp_p.read_bytes()).hexdigest(),
        }
        wm_bad_bib["manifest_sha256"] = evidence_pack.canonical_payload_sha256(wm_bad_bib, "manifest_sha256")
        wm_p = deliv / "ms.wenshu_manifest.json"
        wm_p.write_text(json.dumps(wm_bad_bib), encoding="utf-8")
        v_bib = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--manifest", str(wm_p),
        )
        self.assertEqual(v_bib.returncode, 1)
        self.assertIn("MANIFEST_CITATIONS_BIB_MISMATCH", {d["rule"] for d in json.loads(v_bib.stdout)["defects"]})

        # 4) Post-export tampering on disk: DESIGN_AUDIT.json, verdict file, and *.cert.json
        design_audit_p.write_text(json.dumps({"allowed_claim_scope": "CAUSAL_PERTURBED"}), encoding="utf-8")
        adm_verdict.write_text(adm_verdict.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
        tampered_cert = dict(cert_obj)
        tampered_cert["all_gates_passed"] = False
        tampered_cert["certificate_sha256"] = evidence_pack.canonical_payload_sha256(tampered_cert, "certificate_sha256")
        cert_p.write_text(json.dumps(tampered_cert), encoding="utf-8")

        v_tamper = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_out),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--compiled", str(comp_p),
        )
        self.assertEqual(v_tamper.returncode, 1)
        tamper_rules = {d["rule"] for d in json.loads(v_tamper.stdout)["defects"]}
        self.assertIn("DESIGN_AUDIT_SHA256_MISMATCH", tamper_rules)
        self.assertIn("VERDICT_CERT_ARTIFACT_MISMATCH", tamper_rules)
        self.assertIn("DANQING_CERT_ONDISK_MISMATCH", tamper_rules)

    def test_13_probe_design_and_evidence_pack_integration(self) -> None:
        proj = self.root / "proj_pd"
        self._run_cli(
            "init",
            "--project-dir", str(proj),
            "--project-name", "ProbeDemo",
            "--domain", "compbio",
            "--unit-of-inference", "mouse_id",
        )
        # Confounded metadata: batch_id perfectly collinear with arm (n=2 per arm) + paired unit + zero-variance phenotype
        meta = proj / "metadata.tsv"
        meta.write_text(
            "mouse_id\tarm\tslide_id\tresponse\n"
            "M1\tIgG\tSlideA\t1\n"
            "M2\tIgG\tSlideA\t1\n"
            "M3\tCombo\tSlideB\t1\n"
            "M4\tCombo\tSlideB\t1\n"
            "M1\tCombo\tSlideB\t1\n",
            encoding="utf-8",
        )
        # Transgene FASTA vs mismatched mouse probe (3 mismatches) + matching probe
        fa = proj / "transgene.fa"
        fa.write_text(">hMYC human MYC transgene\nATGGATTACAAAATGGCCCTCAACGTTAGCTTCACCAACAG\n", encoding="utf-8")
        probes = proj / "probes.tsv"
        probes.write_text(
            "probe_id\tgene\tprobe_seq\n"
            "P_MM\thMYC\tGCCCTCAAAGTTAGCCTCACAAACAG\n"
            "P_OK\thMYC\tGCCCTCAACGTTAGCTTCACCAACAG\n",
            encoding="utf-8",
        )
        da_out = proj / "00_governance" / "DESIGN_AUDIT.json"
        pd_res = self._run_cli(
            "probe-design",
            "--metadata", str(meta),
            "--arm-col", "arm",
            "--unit-col", "mouse_id",
            "--batch-col", "slide_id",
            "--phenotype-col", "response",
            "--probe-set", str(probes),
            "--transgene-fasta", str(fa),
            "--expected-scope", "CAUSAL_PERTURBED",
            "--output", str(da_out),
        )
        self.assertEqual(pd_res.returncode, 0, pd_res.stdout + pd_res.stderr)
        da = json.loads(da_out.read_text(encoding="utf-8"))
        self.assertEqual(da["status"], "DESIGN-CONFOUNDED")
        self.assertEqual(da["allowed_claim_scope"], "DESCRIPTIVE_ONLY")
        self.assertGreaterEqual(da["batch_cramers_v"], 0.999)
        rules_hit = {f["rule"] for f in da["findings"]}
        self.assertTrue(
            {
                "SMALL_N_PER_ARM",
                "PAIRED_OR_REPEATED_UNIT_DESIGN",
                "BATCH_ARM_COLLINEARITY",
                "ZERO_VARIANCE_PHENOTYPE",
                "PROBE_TRANSGENE_MISMATCH",
            }.issubset(rules_hit)
        )
        self.assertIn("transgene dosage", da["forbidden_overclaim_terms"])

        # Confirm --fail-on-critical returns exit 1 on confounded metadata (separate report path)
        da_fail_out = proj / "00_governance" / "DESIGN_AUDIT_fail.json"
        pd_fail = self._run_cli(
            "probe-design",
            "--metadata", str(meta),
            "--arm-col", "arm",
            "--unit-col", "mouse_id",
            "--batch-col", "slide_id",
            "--fail-on-critical",
            "--output", str(da_fail_out),
        )
        self.assertEqual(pd_fail.returncode, 1)

        # Feed DESIGN_AUDIT.json directly into export-evidence-pack
        res_tbl = proj / "results" / "out.tsv"
        res_tbl.parent.mkdir(parents=True, exist_ok=True)
        res_tbl.write_text("arm\tval\nCombo\t2.0\n", encoding="utf-8")
        ledger = proj / "00_governance" / "CLAIMS_LEDGER.tsv"
        ledger.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "C_PD\tresults/out.tsv\tarm == 'Combo'\tval\tvalue\t2.0\t0.001\tmouse_id\tok\n",
            encoding="utf-8",
        )
        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp = self._run_cli("export-evidence-pack", "--project-dir", str(proj), "--output", str(bundle_p))
        self.assertEqual(exp.returncode, 0, exp.stdout + exp.stderr)
        bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
        self.assertEqual(bundle["design_constraints"]["allowed_claim_scope"], "DESCRIPTIVE_ONLY")
        self.assertIn("transgene dosage", bundle["design_constraints"]["forbidden_overclaim_terms"])
        self.assertTrue(bundle["design_audit_sha256"])

    def test_14_audit_transcript_and_external_calibration(self) -> None:
        # 1) Antigravity & generic-jsonl transcript forensics
        good_agy = self.root / "good_agy.jsonl"
        good_agy.write_text(
            json.dumps({"step_index": 0, "type": "TOOL", "input_tokens": 12000, "tool_calls": [{"name": "write_file", "args": {"Path": "00_governance/DAY0_CONTRACT.md"}}]}) + "\n"
            + json.dumps({"step_index": 1, "type": "TOOL", "input_tokens": 18000, "tool_calls": [{"name": "write_file", "args": {"Path": "scripts/01_run.py"}}]}) + "\n"
            + json.dumps({"step_index": 2, "type": "TOOL", "input_tokens": 19000, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 scripts/01_run.py"}}]}) + "\n"
            + json.dumps({"step_index": 3, "type": "TOOL", "input_tokens": 20000, "tool_calls": [{"name": "run_command", "args": {"CommandLine": "python3 gewu_cli.py audit-code --target-dir scripts"}}]}) + "\n",
            encoding="utf-8",
        )
        r_good_t = self._run_cli("audit-transcript", "--transcript", str(good_agy), "--format", "antigravity", "--strict")
        self.assertEqual(r_good_t.returncode, 0, r_good_t.stdout)
        self.assertEqual(json.loads(r_good_t.stdout)["status"], "TRAJECTORY-CLEAN")

        bad_gen = self.root / "bad_generic.jsonl"
        tmp_stage = "/" + "tmp" + "/raw_geo_stage/s1.tgz"
        bad_gen.write_text(
            json.dumps({"step": 0, "event": "tool", "tokens": 5000, "tool": "bash", "arguments": {"command": f"curl -o {tmp_stage} https://example.org/x"}}) + "\n"
            + json.dumps({"step": 1, "event": "tool", "tokens": 6000, "tool": "bash", "arguments": {"command": "python3 scripts/01_run.py"}}) + "\n"
            + json.dumps({"step": 2, "event": "tool", "tokens": 7000, "tool": "edit", "arguments": {"path": "00_governance/DAY0_CONTRACT.md"}}) + "\n"
            + json.dumps({"step": 3, "event": "tool", "tokens": 8000, "tool": "write", "arguments": {"path": "00_governance/review_verdict.md"}}) + "\n",
            encoding="utf-8",
        )
        r_bad_t = self._run_cli("audit-transcript", "--transcript", str(bad_gen), "--format", "generic-jsonl", "--strict")
        self.assertEqual(r_bad_t.returncode, 1)
        t_rules = {f["rule"] for f in json.loads(r_bad_t.stdout)["findings"]}
        self.assertEqual(
            t_rules,
            {"COSPLAY_TRIBUNAL_VIOLATION", "POST_HOC_DAY0_BACKFILL", "EPHEMERAL_TMP_COMMAND_USAGE"},
        )

        # 2) External vault run-calibration vs smoke tier restriction
        ext_vault = self.root / "ext_vault"
        (ext_vault / "positive").mkdir(parents=True)
        (ext_vault / "negative").mkdir(parents=True)
        (ext_vault / "positive" / "clean.py").write_text("# UNIT_OF_INFERENCE: patient\nx = 1\n", encoding="utf-8")
        (ext_vault / "negative" / "bad.py").write_text("import numpy as np\ny = np.random.normal(0, 1)\n", encoding="utf-8")

        r_lock = self._run_cli("run-calibration", "--vault-dir", str(ext_vault), "--mode", "lock")
        self.assertEqual(r_lock.returncode, 0, r_lock.stdout + r_lock.stderr)
        self.assertEqual(json.loads(r_lock.stdout)["status"], "CALIBRATION-VERIFIED")

        r_ver = self._run_cli("run-calibration", "--vault-dir", str(ext_vault), "--mode", "verify")
        self.assertEqual(r_ver.returncode, 0, r_ver.stdout)
        self.assertEqual(json.loads(r_ver.stdout)["status"], "CALIBRATION-VERIFIED")

        r_smoke = self._run_cli("run-calibration", "--vault-dir", str(ext_vault), "--mode", "verify", "--tier-mode", "smoke")
        self.assertEqual(r_smoke.returncode, 0)
        self.assertEqual(json.loads(r_smoke.stdout)["status"], "SMOKE-TEST-CLEAN")

        # Tamper vault -> CALIBRATION-FAILED
        (ext_vault / "positive" / "clean.py").write_text("# UNIT_OF_INFERENCE: patient\nx = 2\n", encoding="utf-8")
        r_tamper = self._run_cli("run-calibration", "--vault-dir", str(ext_vault), "--mode", "verify")
        self.assertEqual(r_tamper.returncode, 1)
        self.assertEqual(json.loads(r_tamper.stdout)["status"], "CALIBRATION-FAILED")

    def test_15_ml_leakage_endpoint_drift_and_cosplay_verdict(self) -> None:
        # 1) ML_PREPROCESSING_LEAKAGE negative vs positive controls
        ml_bad = self.root / "ml_bad"
        ml_bad.mkdir()
        (ml_bad / "leak_presplit.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "from sklearn.preprocessing import StandardScaler\n"
            "from sklearn.model_selection import train_test_split\n"
            "sc = StandardScaler()\n"
            "X_scaled = sc.fit_transform(X)\n"
            "X_train, X_test, y_train, y_test = train_test_split(X_scaled, y, test_size=0.2)\n",
            encoding="utf-8",
        )
        (ml_bad / "leak_cv.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "from sklearn.decomposition import PCA\n"
            "from sklearn.model_selection import cross_val_score\n"
            "X_pca = PCA(n_components=5).fit_transform(X)\n"
            "scores = cross_val_score(clf, X_pca, y, cv=5)\n",
            encoding="utf-8",
        )
        res_ml_bad = self._run_cli("audit-code", "--target-dir", str(ml_bad), "--strict")
        self.assertEqual(res_ml_bad.returncode, 1)
        bad_payload = json.loads(res_ml_bad.stdout)
        self.assertEqual(bad_payload["critical_count"], 2)
        self.assertTrue(all(f["rule"] == "ML_PREPROCESSING_LEAKAGE" for f in bad_payload["findings"]))

        ml_good = self.root / "ml_good"
        ml_good.mkdir()
        (ml_good / "clean_pipeline.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "from sklearn.pipeline import Pipeline\n"
            "from sklearn.preprocessing import StandardScaler\n"
            "from sklearn.model_selection import train_test_split, cross_val_score\n"
            "pipe = Pipeline([('sc', StandardScaler()), ('clf', clf)])\n"
            "scores = cross_val_score(pipe, X, y, cv=5)\n"
            "X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2)\n"
            "sc2 = StandardScaler()\n"
            "X_train_s = sc2.fit_transform(X_train)\n"
            "X_test_s = sc2.transform(X_test)\n",
            encoding="utf-8",
        )
        res_ml_good = self._run_cli("audit-code", "--target-dir", str(ml_good), "--strict")
        self.assertEqual(res_ml_good.returncode, 0, res_ml_good.stdout)
        self.assertEqual(json.loads(res_ml_good.stdout)["status"], "STATIC-CLEAN")

        # 2) audit-endpoint-drift
        d0 = self.root / "DAY0_CONTRACT.md"
        d0.write_text("| `C1` | Primary metric | `primary_auc` in `results/auc.tsv` | Logistic | Bootstrap |\n", encoding="utf-8")
        dec = self.root / "DECISIONS.md"
        dec.write_text("| `D4` | Added sensitivity | `sens_or` in `results/sens.tsv` | LOCKED |\n", encoding="utf-8")
        ldg = self.root / "CLAIMS_LEDGER.tsv"
        ldg.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "C_OK\tresults/auc.tsv\t*\tprimary_auc\tvalue\t0.82\t0.01\tpatient\tPre-registered\n"
            "C_DEC\tresults/sens.tsv\t*\tsens_or\tvalue\t2.10\t0.01\tpatient\tAmended\n"
            "C_DRIFT\tresults/fishing.tsv\t*\thidden_metric\tvalue\t0.99\t0.01\tpatient\tUnregistered claim\n",
            encoding="utf-8",
        )
        r_drift = self._run_cli("audit-endpoint-drift", "--day0", str(d0), "--ledger", str(ldg), "--decisions", str(dec), "--strict")
        self.assertEqual(r_drift.returncode, 1)
        drift_rep = json.loads(r_drift.stdout)
        self.assertEqual(drift_rep["status"], "ENDPOINT-DRIFT-DETECTED")
        self.assertEqual(drift_rep["post_hoc_claims"][0]["claim_id"], "C_DRIFT")

        # Removing unregistered row aligns endpoints cleanly
        ldg.write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "C_OK\tresults/auc.tsv\t*\tprimary_auc\tvalue\t0.82\t0.01\tpatient\tPre-registered\n"
            "C_DEC\tresults/sens.tsv\t*\tsens_or\tvalue\t2.10\t0.01\tpatient\tAmended\n",
            encoding="utf-8",
        )
        r_aligned = self._run_cli("audit-endpoint-drift", "--day0", str(d0), "--ledger", str(ldg), "--decisions", str(dec), "--strict")
        self.assertEqual(r_aligned.returncode, 0, r_aligned.stdout)
        self.assertEqual(json.loads(r_aligned.stdout)["status"], "ENDPOINTS-ALIGNED")

        # 3) audit-verdict rejects author_session_id == reviewer_session_id
        cosplay_v = self.root / "cosplay_verdict.md"
        cosplay_v.write_text(
            "- author_session_id: sess_same\n- reviewer_session_id: sess_same\n\n"
            "## Fatal Flaws\nNone.\n\n## Verification Evidence\nChecked locally.\n\n## Verdict\n**STATIC-CLEAN**.\n",
            encoding="utf-8",
        )
        r_cos = self._run_cli("audit-verdict", "--verdict", str(cosplay_v), "--roots", str(self.root))
        self.assertEqual(r_cos.returncode, 1)
        self.assertIn("COSPLAY_VERDICT_FORBIDDEN", {d["rule"] for d in json.loads(r_cos.stdout)["defects"]})

    def test_16_r_forensics_dual_engine_parity(self) -> None:
        r_bad_dir = self.root / "r_bad"
        r_bad_dir.mkdir()
        da_file = self.root / "design_audit.json"
        da_file.write_text(
            json.dumps(
                {
                    "schema_version": "gewu.design_audit.v1.0",
                    "confounders": ["Slide_ID collinear with arm (Cramer's V=1.0)"],
                    "findings": [{"rule": "BATCH_ARM_COLLINEARITY", "severity": "CRITICAL"}],
                }
            ),
            encoding="utf-8",
        )
        # Negative fixture 1: confounded batch correction (multi-line pipe) + cell pseudoreplication + sample exclusion
        (r_bad_dir / "bad_seurat_pipe.R").write_text(
            "# UNIT_OF_INFERENCE: independent_human_patient\n"
            "obj_clean <- obj %>%\n"
            "  dplyr::filter(\n"
            "    sample_id != 'P04'\n"
            "  ) |>\n"
            "  harmony::RunHarmony(\n"
            "    group.by.vars = 'Slide_ID'\n"
            "  )\n"
            "de <- Seurat::FindMarkers(obj_clean, ident.1 = 'Combo', ident.2 = 'IgG')\n"
            "sig <- subset(de, p_val < 0.05)\n",
            encoding="utf-8",
        )
        # Negative fixture 2: pre-split leakage + unadjusted loop + core R defects (tmp, rnorm, zscore, fallback, missing unit)
        tmp_r_dir = "/" + "tmp" + "/r_raw_cache"
        (r_bad_dir / "bad_leak_and_loop.R").write_text(
            f"raw_p <- '{tmp_r_dir}/counts.rds'\n"
            "noise <- rnorm(10)\n"
            "mat_s <- scale(mat)\n"
            "idx <- caret::createDataPartition(y, p = 0.8, list = FALSE)\n"
            "z <- (vals - mean(vals)) / sd(vals)\n"
            "hits <- z > 0.5\n"
            "x_clean <- tidyr::replace_na(x, 1000.0)\n"
            "pvals <- sapply(1:10, function(i) {\n"
            "  wilcox.test(mat[i, ] ~ arm)$p.value\n"
            "})\n"
            "res_sub <- subset(meta, !(patient_id %in% c('S1', 'S2')))\n"
            "sig2 <- pvals < 0.05\n",
            encoding="utf-8",
        )

        # Clean positive controls
        r_good_dir = self.root / "r_good"
        r_good_dir.mkdir()
        (r_good_dir / "good_pseudobulk.R").write_text(
            "# UNIT_OF_INFERENCE: independent_human_patient\n"
            "# PREREGISTERED_EXCLUSION: Exclude low-RNA failed QC libraries per Day-0 SOP\n"
            "pb <- Seurat::AggregateExpression(seu, group.by = 'patient_id', return.seurat = FALSE)\n"
            "meta_ok <- meta |> dplyr::filter(qc_status != 'FAIL')\n"
            "dds <- DESeq2::DESeqDataSetFromMatrix(countData = pb$RNA, colData = meta_ok, design = ~ arm)\n"
            "dds <- DESeq2::DESeq(dds)\n"
            "res <- DESeq2::results(dds)\n"
            "res_sig <- res[!is.na(res$padj) & res$padj < 0.05, ]\n",
            encoding="utf-8",
        )
        (r_good_dir / "good_lmer_cv.R").write_text(
            "# UNIT_OF_INFERENCE: independent_human_patient\n"
            "split_idx <- caret::createDataPartition(df$arm, p = 0.8, list = FALSE)\n"
            "x_scaled <- scale(X[split_idx, ])\n"
            "cv_fit <- glmnet::cv.glmnet(x_scaled, df$arm[split_idx], family = 'binomial')\n"
            "sp <- rsample::initial_split(df, prop = 0.8)\n"
            "tr_dat <- rsample::training(sp)\n"
            "tr_pca <- prcomp(tr_dat[, 1:5])\n"
            "fit <- lme4::lmer(score ~ arm + (1 | patient_id), data = df)\n"
            "p_adj <- p.adjust(raw_pvals, method = 'BH')\n",
            encoding="utf-8",
        )
        (r_good_dir / "good_patient_wilcox.R").write_text(
            "# UNIT_OF_INFERENCE: independent_human_patient\n"
            "p_out <- sapply(features, function(f) wilcox.test(patient_df[[f]] ~ patient_df$arm)$p.value)\n"
            "q_out <- p.adjust(p_out, method = 'BH')\n",
            encoding="utf-8",
        )
        r_leak_cv = self.root / "r_leak_cv"
        r_leak_cv.mkdir()
        (r_leak_cv / "leak_before_cv_glmnet.R").write_text(
            "# UNIT_OF_INFERENCE: independent_human_patient\n"
            "x_all_s <- scale(full_mat)\n"
            "cv_fit <- glmnet::cv.glmnet(x_all_s, y, family = 'binomial')\n",
            encoding="utf-8",
        )
        (r_leak_cv / "leak_before_initial_split.R").write_text(
            "# UNIT_OF_INFERENCE: independent_human_patient\n"
            "pca_all <- prcomp(expr_matrix)\n"
            "sp <- rsample::initial_split(as.data.frame(pca_all$x), prop = 0.8)\n",
            encoding="utf-8",
        )

        expected_bad_rules = {
            "R_CONFOUNDED_BATCH_CORRECTION",
            "R_CELL_LEVEL_PSEUDOREPLICATION",
            "R_PRE_SPLIT_LEAKAGE",
            "R_UNADJUSTED_MULTIPLE_TESTING",
            "R_UNPREREGISTERED_SAMPLE_EXCLUSION",
            "EPHEMERAL_TMP_DATA_PATH",
            "SYNTHETIC_RANDOM_IN_WORKER",
            "WITHIN_UNIT_ZSCORE_THRESHOLD_TAUTOLOGY",
            "SILENT_FALLBACK_CONSTANT",
            "MISSING_UNIT_OF_INFERENCE",
        }
        rule_sets: Dict[str, set] = {}
        for mode in ("rscript", "fallback"):
            bad_res = self._run_cli(
                "audit-code",
                "--target-dir", str(r_bad_dir),
                "--strict",
                "--r-parser", mode,
                "--design-audit", str(da_file),
            )
            self.assertEqual(bad_res.returncode, 1, f"{mode}: {bad_res.stdout}")
            bad_rep = json.loads(bad_res.stdout)
            self.assertEqual(bad_rep.get("r_parser"), mode)
            rules = {f["rule"] for f in bad_rep["findings"]}
            self.assertTrue(expected_bad_rules.issubset(rules), f"{mode} missing {expected_bad_rules - rules}")
            rule_sets[mode] = rules

            good_res = self._run_cli(
                "audit-code",
                "--target-dir", str(r_good_dir),
                "--strict",
                "--r-parser", mode,
                "--design-audit", str(da_file),
            )
            self.assertEqual(good_res.returncode, 0, f"{mode} false positive: {good_res.stdout}")
            good_rep = json.loads(good_res.stdout)
            self.assertEqual(good_rep["critical_count"], 0, f"{mode}: {good_rep}")
            self.assertEqual(good_rep["high_count"], 0, f"{mode}: {good_rep}")

            leak_cv_res = self._run_cli("audit-code", "--target-dir", str(r_leak_cv), "--strict", "--r-parser", mode)
            self.assertEqual(leak_cv_res.returncode, 1, f"{mode}: {leak_cv_res.stdout}")
            leak_cv_rep = json.loads(leak_cv_res.stdout)
            self.assertEqual(leak_cv_rep["critical_count"], 2, f"{mode}: {leak_cv_rep}")
            self.assertTrue(all(f["rule"] == "R_PRE_SPLIT_LEAKAGE" for f in leak_cv_rep["findings"]))

        self.assertEqual(rule_sets["rscript"], rule_sets["fallback"])

    def test_17_wp5_arena_ledger_nongit_rollback_and_trial_accounting(self) -> None:
        # 1) Hash-chained ARENA_LEDGER.jsonl & strict one-shot blind-unseal
        arena_dir = self.root / "wp5_arena"
        arena_dir.mkdir(parents=True, exist_ok=True)
        wdb = arena_dir / "research_world.sqlite"
        ledger_p = arena_dir / "ARENA_LEDGER.jsonl"
        self._run_cli("world-init", "--db", str(wdb))

        cands = arena_dir / "cands.json"
        cands.write_text(
            json.dumps(
                [
                    {"name": "PriorSig_X", "category": "PRIOR_LITERATURE", "definition": {"genes": ["CD8A", "GZMB"]}},
                    {"name": "Stoich_Y", "category": "NOVEL_STOICHIOMETRY", "definition": {"ratio": "C/N"}},
                ]
            ),
            encoding="utf-8",
        )
        blinded_out = arena_dir / "blinded.json"
        bs1 = self._run_cli(
            "blind-seal",
            "--candidates-json", str(cands),
            "--db", str(wdb),
            "--blinded-out", str(blinded_out),
            "--salt", "wp5-salt",
        )
        self.assertEqual(bs1.returncode, 0, bs1.stdout + bs1.stderr)
        bs1_rep = json.loads(bs1.stdout)
        self.assertEqual(bs1_rep["status"], "BLIND_SEALED")
        self.assertTrue(ledger_p.exists())
        entries_after_seal = [json.loads(line) for line in ledger_p.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(entries_after_seal), 1)
        self.assertEqual(entries_after_seal[0]["prev_sha256"], "GENESIS")
        self.assertEqual(entries_after_seal[0]["event"], "BLIND_SEAL")

        v_seal = self._run_cli("verify-arena-ledger", "--ledger", str(ledger_p), "--db", str(wdb))
        self.assertEqual(v_seal.returncode, 0, v_seal.stdout)
        self.assertEqual(json.loads(v_seal.stdout)["status"], "ARENA-LEDGER-INTACT")

        arena_tsv = arena_dir / "arena_results.tsv"
        arena_tsv.write_text(
            "blind_id\tfinal_verdict\tmeta_effect_g\n"
            "SIG_BLIND_01\tPASS_ALL_5_GATES\t0.65\n"
            "SIG_BLIND_02\tREJECTED\t0.10\n",
            encoding="utf-8",
        )
        unsealed_tsv = arena_dir / "unsealed.tsv"
        bu1 = self._run_cli(
            "blind-unseal",
            "--arena-tsv", str(arena_tsv),
            "--db", str(wdb),
            "--out-tsv", str(unsealed_tsv),
        )
        self.assertEqual(bu1.returncode, 0, bu1.stdout + bu1.stderr)
        self.assertEqual(json.loads(bu1.stdout)["status"], "BLIND_UNSEALED")

        v_unseal = self._run_cli("verify-arena-ledger", "--ledger", str(ledger_p), "--db", str(wdb))
        self.assertEqual(v_unseal.returncode, 0, v_unseal.stdout)
        v_rep = json.loads(v_unseal.stdout)
        self.assertEqual(v_rep["status"], "ARENA-LEDGER-INTACT")
        self.assertEqual(v_rep["entry_count"], 2)

        # Duplicate unseal of the same arena must be rejected
        bu2 = self._run_cli(
            "blind-unseal",
            "--arena-tsv", str(arena_tsv),
            "--db", str(wdb),
            "--out-tsv", str(arena_dir / "unsealed_dup.tsv"),
        )
        self.assertEqual(bu2.returncode, 1)
        bu2_rep = json.loads(bu2.stdout)
        self.assertEqual(bu2_rep["status"], "UNSEAL_REJECTED")
        self.assertEqual(bu2_rep["error"], "ARENA_ALREADY_UNSEALED")

        # Tampering ARENA_LEDGER.jsonl breaks verify-arena-ledger and blocks blind-seal
        saved_ledger = ledger_p.read_text(encoding="utf-8")
        ledger_p.write_text(saved_ledger.replace("SIG_BLIND", "SIG_TAMPER").replace("BLIND_SEAL", "BLIND_TAMPER"), encoding="utf-8")
        v_tamper = self._run_cli("verify-arena-ledger", "--ledger", str(ledger_p), "--db", str(wdb))
        self.assertEqual(v_tamper.returncode, 1)
        self.assertEqual(json.loads(v_tamper.stdout)["status"], "ARENA-LEDGER-TAMPERED")
        bs_tamper = self._run_cli(
            "blind-seal",
            "--candidates-json", str(cands),
            "--db", str(wdb),
            "--blinded-out", str(blinded_out),
        )
        self.assertEqual(bs_tamper.returncode, 1)
        self.assertEqual(json.loads(bs_tamper.stdout)["status"], "ARENA_LEDGER_TAMPERED")

        # Truncating ARENA_LEDGER.jsonl on an unsealed arena blocks blind-unseal
        wdb2 = arena_dir / "world2.sqlite"
        ledger2 = arena_dir / "ARENA_LEDGER_2.jsonl"
        self._run_cli(
            "blind-seal",
            "--candidates-json", str(cands),
            "--db", str(wdb2),
            "--blinded-out", str(arena_dir / "blinded2.json"),
            "--arena-ledger", str(ledger2),
        )
        ledger2.unlink()
        bu_trunc = self._run_cli(
            "blind-unseal",
            "--arena-tsv", str(arena_tsv),
            "--db", str(wdb2),
            "--out-tsv", str(arena_dir / "unsealed2.tsv"),
            "--arena-ledger", str(ledger2),
        )
        self.assertEqual(bu_trunc.returncode, 1)
        self.assertEqual(json.loads(bu_trunc.stdout)["error"], "SEAL_ENTRY_MISSING_FROM_LEDGER")

        # 2) Non-Git deterministic SHA-256 rollback + exploratory_trials SQLite -> evidence_bundle.json
        proj = self.root / "wp5_nongit_proj"
        self._run_cli(
            "init",
            "--project-dir", str(proj),
            "--project-name", "WP5NonGit",
            "--domain", "compbio",
            "--unit-of-inference", "patient_N12",
        )
        proj_db = proj / "00_governance" / "research_world.sqlite"
        self._run_cli("world-init", "--db", str(proj_db))

        algo = proj / "exploratory" / "candidate.py"
        algo.write_text(
            "import json\nfrom pathlib import Path\n"
            "Path('exploratory/metrics.json').write_text(json.dumps({'val_auc': 0.80}))\n",
            encoding="utf-8",
        )
        base_res = self._run_cli(
            "sandbox-step", "--project-dir", str(proj), "--target-files", "exploratory/candidate.py", "--init-baseline"
        )
        self.assertEqual(base_res.returncode, 0, base_res.stdout + base_res.stderr)
        base_rep = json.loads(base_res.stdout)
        self.assertFalse(base_rep["git_detected"])
        self.assertTrue((proj / "exploratory" / ".snapshots" / "SNAPSHOT_MANIFEST.json").exists())

        # Trial 1: KEEP
        algo.write_text(
            "import json\nfrom pathlib import Path\n"
            "Path('exploratory/metrics.json').write_text(json.dumps({'val_auc': 0.86}))\n",
            encoding="utf-8",
        )
        keep_sha = hashlib.sha256(algo.read_bytes()).hexdigest()
        t1 = self._run_cli(
            "sandbox-step",
            "--project-dir", str(proj),
            "--target-files", "exploratory/candidate.py",
            "--cmd", f"{sys.executable} exploratory/candidate.py",
            "--metric-file", "exploratory/metrics.json",
            "--metric-key", "val_auc",
            "--direction", "maximize",
            "--baseline-val", "0.80",
            "--min-delta", "0.01",
            "--hypothesis", "Trial 1 keep",
        )
        self.assertEqual(t1.returncode, 0, t1.stdout + t1.stderr)
        t1_rep = json.loads(t1.stdout)
        self.assertEqual(t1_rep["decision"], "KEEP")
        self.assertTrue(t1_rep["world_db_trial_logged"])

        # Trial 2 & 3: REVERTED in non-Git dir -> verify byte-exact SHA-256 restore
        for idx in (2, 3):
            algo.write_text(
                f"import json\nfrom pathlib import Path\n"
                f"Path('exploratory/metrics.json').write_text(json.dumps({{'val_auc': 0.7{idx}}}))\n",
                encoding="utf-8",
            )
            tr = self._run_cli(
                "sandbox-step",
                "--project-dir", str(proj),
                "--target-files", "exploratory/candidate.py",
                "--cmd", f"{sys.executable} exploratory/candidate.py",
                "--metric-file", "exploratory/metrics.json",
                "--metric-key", "val_auc",
                "--direction", "maximize",
                "--baseline-val", "0.86",
                "--min-delta", "0.01",
                "--hypothesis", f"Trial {idx} revert",
            )
            self.assertEqual(tr.returncode, 0, tr.stdout + tr.stderr)
            tr_rep = json.loads(tr.stdout)
            self.assertEqual(tr_rep["decision"], "REVERTED")
            self.assertFalse(tr_rep["git_detected"])
            self.assertEqual(tr_rep["restore_mode"], "non_git_sha256_snapshot_restore")
            self.assertEqual(tr_rep["rollback_verified_sha256"]["candidate.py"], keep_sha)
            self.assertEqual(hashlib.sha256(algo.read_bytes()).hexdigest(), keep_sha)
            self.assertTrue(tr_rep["world_db_trial_logged"])

        # Confirm exploratory_trials in SQLite has 3 rows AND propagates even without RESEARCH_WIKI.md
        conn = sqlite3.connect(str(proj_db))
        try:
            trial_cnt = int(conn.execute("SELECT COUNT(*) FROM exploratory_trials").fetchone()[0])
        finally:
            conn.close()
        self.assertEqual(trial_cnt, 3)

        (proj / "00_governance" / "RESEARCH_WIKI.md").unlink()
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "m.tsv").write_text("arm\tval\nA\t1.5\n", encoding="utf-8")
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "C_TRIAL\tresults/m.tsv\tarm == 'A'\tval\tvalue\t1.5\t0.001\tpatient_N12\tok\n",
            encoding="utf-8",
        )
        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp = self._run_cli("export-evidence-pack", "--project-dir", str(proj), "--output", str(bundle_p))
        self.assertEqual(exp.returncode, 0, exp.stdout + exp.stderr)
        bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
        self.assertEqual(bundle["exploratory_trials_count"], 3)


if __name__ == "__main__":
    unittest.main()
