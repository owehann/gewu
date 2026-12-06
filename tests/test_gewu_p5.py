# SIMULATION_ONLY: Phase P5 unit tests for AST rules, FP exemptions, empirical table gates, public jargon firewall, v1.1 provenance fields, and 3-source DOI cascade.
# UNIT_OF_INFERENCE: isolated_p5_test_case
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib import error as urllib_error

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_pack  # noqa: E402
import gewu_cli  # noqa: E402
import r_forensics  # noqa: E402


class _FakeResp:
    def __init__(self, body: dict) -> None:
        self._raw = json.dumps(body).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class GewuP5TestSuite(unittest.TestCase):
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

    def test_p5_01_python_ast_rules_and_clean_controls(self) -> None:
        bad_dir = self.root / "py_bad"
        bad_dir.mkdir()
        (bad_dir / "bad_ops.py").write_text(
            "# UNIT_OF_INFERENCE: independent_subject\n"
            "import numpy as np\n"
            "def f(df, W_post, cell_weights, raw_counts):\n"
            "    a = df['col_a'] if 'col_a' in df.columns else np.zeros(len(df))\n"
            "    b = df['col_b'] if 'col_b' in df.columns else 0.0\n"
            "    c = df['col_c'] if 'col_c' in df.columns else True\n"
            "    w_clean = np.nan_to_num(W_post, nan=0.0)\n"
            "    m1 = np.mean(w_clean, axis=0)\n"
            "    m2 = np.mean(np.nan_to_num(cell_weights, nan=0.0))\n"
            "    f32 = raw_counts.astype(np.float32)\n"
            "    pb = f32.sum(axis=0)\n"
            "    pb2 = np.asarray(raw_counts, dtype=np.float32).sum(axis=0)\n"
            "    return a, b, c, m1, m2, pb, pb2\n",
            encoding="utf-8",
        )
        res = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict")
        self.assertEqual(res.returncode, 0, res.stdout)  # HIGH severity only -> critical=0
        rep = json.loads(res.stdout)
        rules = [f["rule"] for f in rep["findings"]]
        self.assertEqual(rules.count("SILENT_COLUMN_ZERO_FALLBACK"), 3)
        self.assertEqual(rules.count("NAN_TO_ZERO_MEAN_DILUTION"), 2)
        self.assertEqual(rules.count("FLOAT32_PSEUDOBULK_ACCUMULATOR"), 2)
        self.assertTrue(all(f["severity"] == "HIGH" for f in rep["findings"]))

        # Clean equivalents must produce zero findings
        clean_dir = self.root / "py_clean"
        clean_dir.mkdir()
        (clean_dir / "good_ops.py").write_text(
            "# UNIT_OF_INFERENCE: independent_subject\n"
            "import numpy as np\n"
            "def f(df, W_post, raw_counts):\n"
            "    if 'col_a' not in df.columns:\n"
            "        raise KeyError('col_a')\n"
            "    m1 = np.nanmean(W_post, axis=0)\n"
            "    f32 = raw_counts.astype(np.float32)\n"
            "    pb = f32.sum(axis=0, dtype=np.float64)\n"
            "    return m1, pb\n",
            encoding="utf-8",
        )
        res_ok = self._run_cli("audit-code", "--target-dir", str(clean_dir), "--strict")
        self.assertEqual(res_ok.returncode, 0)
        rep_ok = json.loads(res_ok.stdout)
        self.assertEqual(rep_ok["critical_count"], 0)
        self.assertEqual(rep_ok["high_count"], 0)

    def test_p5_02_r_forensics_p5_rules_and_dual_engine_parity(self) -> None:
        r_bad = self.root / "r_p5_bad"
        r_bad.mkdir()
        (r_bad / "bad_r_p5.R").write_text(
            "# UNIT_OF_INFERENCE: independent_patient\n"
            "p_two <- pmin(p_pos, p_neg)\n"
            "p_two_named <- pmin(pval_up, pval_down, na.rm = TRUE)\n"
            "s1 <- ScoreSignatures_UCell(expr_mat[panel_genes, ], features = sigs, maxRank = 50)\n"
            "sub_mat <- expr_mat[1:40, ]\n"
            "s2 <- AUCell_calcAUC(gsets, sub_mat, aucMaxRank = nrow(sub_mat))\n"
            "s3 <- gsva(expr_mat[sig_genes, ], gsets)\n",
            encoding="utf-8",
        )

        r_good = self.root / "r_p5_good"
        r_good.mkdir()
        (r_good / "good_r_p5.R").write_text(
            "# UNIT_OF_INFERENCE: independent_patient\n"
            "p_two <- pmin(1.0, 2 * pmin(p_pos, p_neg))\n"
            "p_two_alt <- 2 * pmin(pval_up, pval_down)\n"
            "cell_sub <- expr_mat[, keep_cells]\n"
            "s1 <- ScoreSignatures_UCell(cell_sub, features = sigs, maxRank = 1500)\n"
            "s2 <- AUCell_calcAUC(gsets, rankings, aucMaxRank = ceiling(0.05 * nrow(rankings)))\n"
            "s3 <- gsva(expr_mat, gsets)\n",
            encoding="utf-8",
        )

        for mode in ("fallback", "rscript"):
            bad_res = self._run_cli("audit-code", "--target-dir", str(r_bad), "--strict", "--r-parser", mode)
            bad_rep = json.loads(bad_res.stdout)
            rules = [f["rule"] for f in bad_rep["findings"]]
            self.assertEqual(rules.count("ONE_SIDED_PVAL_COMBINATION_BUG"), 2, f"{mode}: {bad_rep}")
            self.assertEqual(rules.count("RANK_SCORER_SUBSET_BACKGROUND_TRAP"), 3, f"{mode}: {bad_rep}")
            self.assertEqual(bad_rep["critical_count"], 0, f"{mode} should not false-trigger CRITICAL: {bad_rep}")

            good_res = self._run_cli("audit-code", "--target-dir", str(r_good), "--strict", "--r-parser", mode)
            self.assertEqual(good_res.returncode, 0, f"{mode}: {good_res.stdout}")
            good_rep = json.loads(good_res.stdout)
            self.assertEqual(good_rep["critical_count"], 0, f"{mode}: {good_rep}")
            self.assertEqual(good_rep["high_count"], 0, f"{mode}: {good_rep}")

    def test_p5_03_false_positive_exemptions(self) -> None:
        # 1) BT.601 & BT.709 RGB-to-luminance blends + interval tuple constants in Python and R
        fp_dir = self.root / "fp_clean"
        fp_dir.mkdir()
        (fp_dir / "luma_and_bins.py").write_text(
            "# UNIT_OF_INFERENCE: image_roi\n"
            "DIST_BANDS = (0, 25, 50, 100, 200)\n"
            "ROI_SHELLS_UM = (0.0, 50.0, 150.0)\n"
            "HIST_BINS = [0, 10, 20, 30]\n"
            "GRID_EDGES = (0, 1, 2, 4)\n"
            "def rgb_to_luma(r, g, b):\n"
            "    luma601 = 0.299 * r + 0.587 * g + 0.114 * b\n"
            "    luma709 = 0.2126 * r + 0.7152 * g + 0.0722 * b\n"
            "    return luma601, luma709\n",
            encoding="utf-8",
        )
        (fp_dir / "infra_and_luma.R").write_text(
            "# UNIT_OF_INFERENCE: cohort_sample\n"
            "n_cores <- ifelse(is.na(n_cores), 4, n_cores)\n"
            "ncores <- replace_na(ncores, 8)\n"
            "threads <- coalesce(threads, 4)\n"
            "n_jobs <- ifelse(is.na(n_jobs), 2, n_jobs)\n"
            "workers <- replace_na(workers, 4)\n"
            "seed <- ifelse(is.na(seed), 42, seed)\n"
            "dpi <- coalesce(dpi, 300)\n"
            "width <- ifelse(is.na(width), 10, width)\n"
            "height <- ifelse(is.na(height), 6, height)\n"
            "luma601 <- 0.299 * r + 0.587 * g + 0.114 * b\n"
            "luma709 <- 0.2126 * r + 0.7152 * g + 0.0722 * b\n",
            encoding="utf-8",
        )
        res = self._run_cli("audit-code", "--target-dir", str(fp_dir), "--strict")
        self.assertEqual(res.returncode, 0, res.stdout)
        rep = json.loads(res.stdout)
        self.assertEqual(rep["critical_count"], 0)
        self.assertEqual(rep["high_count"], 0)

        # Verify monotonic interval helper directly
        import ast
        mod = ast.parse("SHELL_BANDS = (0, 25, 50, 100)\nBAD_TUPLE = (10, 2, 5)\n")
        self.assertTrue(gewu_cli._is_exempt_monotonic_interval("SHELL_BANDS", mod.body[0].value))
        self.assertFalse(gewu_cli._is_exempt_monotonic_interval("BAD_TUPLE", mod.body[1].value))
        self.assertFalse(gewu_cli._is_exempt_monotonic_interval("EFFECT_SIZES", mod.body[0].value))

        # 2) Negation-prefix guard before overclaim/dosage regexes in verify-evidence-binding
        proj = self.root / "neg_proj"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "NegTest", "--unit-of-inference", "mouse")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "res.tsv").write_text("arm\tval\tpval\nT\t1.2\t0.01\n", encoding="utf-8")
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "C1\tresults/res.tsv\tarm == 'T'\tval\tvalue\t1.2\t0.01\tmouse\tok\n",
            encoding="utf-8",
        )
        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--forbidden-terms", "causal,transgene dosage",
            "--output", str(bundle_p),
        )
        self.assertEqual(exp.returncode, 0, exp.stdout)

        tmpl_ok = proj / "tmpl_ok.md"
        tmpl_ok.write_text(
            "Result {{CLAIM:C1:.2f}} is not causal and never implies causal mechanism; "
            "it provides zero transgene dosage information, cannot support causal inference, "
            "and we forbid causal interpretation without perturbation.\n",
            encoding="utf-8",
        )
        vb_ok = self._run_cli("verify-evidence-binding", "--bundle", str(bundle_p), "--repo-root", str(proj), "--template", str(tmpl_ok))
        self.assertEqual(vb_ok.returncode, 0, vb_ok.stdout)

        tmpl_bad = proj / "tmpl_bad.md"
        tmpl_bad.write_text("Result {{CLAIM:C1:.2f}} directly measures transgene dosage.\n", encoding="utf-8")
        vb_bad = self._run_cli("verify-evidence-binding", "--bundle", str(bundle_p), "--repo-root", str(proj), "--template", str(tmpl_bad))
        self.assertEqual(vb_bad.returncode, 1)
        self.assertIn("SCOPE_OVERCLAIM_VIOLATION", {d["rule"] for d in json.loads(vb_bad.stdout)["defects"]})

    def test_p5_04_audit_tables_empirical_gates(self) -> None:
        # 1) EMPTY_STRATUM_P1_DILUTION
        d1 = self.root / "tbl_p1"
        d1.mkdir()
        (d1 / "empty_stratum.tsv").write_text(
            "stratum\tn_cells\tn_eval_genes\tp_val\tfdr\n"
            "S1\t0\t12\t1.0\t1.0\n"
            "S2\t50\t0\t0.02\t1.0\n"
            "S3\t40\t15\t0.03\t0.04\n",
            encoding="utf-8",
        )
        r1 = self._run_cli("audit-tables", "--results-dir", str(d1))
        self.assertEqual(r1.returncode, 0)  # HIGH only
        rules1 = {f["rule"] for f in json.loads(r1.stdout)["findings"]}
        self.assertIn("EMPTY_STRATUM_P1_DILUTION", rules1)

        # 2) VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE (CRITICAL -> returncode 1)
        d2 = self.root / "tbl_collapse"
        d2.mkdir()
        long_rows = ["sample_id\tstate\tshare_pct"]
        for i in range(12):
            long_rows.append(f"SMP_1\tCellState_{i}\t{8.3333:.4f}")
        (d2 / "deconv_collapsed.tsv").write_text("\n".join(long_rows) + "\n", encoding="utf-8")
        r2 = self._run_cli("audit-tables", "--results-dir", str(d2))
        self.assertEqual(r2.returncode, 1)
        rep2 = json.loads(r2.stdout)
        self.assertEqual(rep2["status"], "TABLES-FLAGGED")
        self.assertIn("VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE", {f["rule"] for f in rep2["findings"]})

        # Clean non-collapsed proportions must NOT trigger
        d2_ok = self.root / "tbl_noncollapsed"
        d2_ok.mkdir()
        ok_rows = ["sample_id\tstate\tshare_pct", "SMP_1\tCellState_0\t45.0", "SMP_1\tCellState_1\t25.0"]
        for i in range(2, 12):
            ok_rows.append(f"SMP_1\tCellState_{i}\t3.0")
        (d2_ok / "deconv_ok.tsv").write_text("\n".join(ok_rows) + "\n", encoding="utf-8")
        r2_ok = self._run_cli("audit-tables", "--results-dir", str(d2_ok))
        self.assertEqual(r2_ok.returncode, 0)
        self.assertEqual(json.loads(r2_ok.stdout)["findings"], [])

        # 3) HOST_FLOOR_EXCEEDS_NONHOST_DELTA & 4) SELF_CENTERED_CEILING_COLLAPSE
        d3 = self.root / "tbl_floor_ceil"
        d3.mkdir()
        (d3 / "floor_and_ceiling.tsv").write_text(
            "feature\tdelta_host\tdelta_nonhost\tfloor_status\tassay_tech_ceiling\tassay_negctrl\n"
            "F1\t0.85\t0.40\tABOVE_FLOOR\t0.10\t0.50\n"
            "F2\t0.10\t0.60\tABOVE_FLOOR\t0.40\t0.50\n",
            encoding="utf-8",
        )
        r3 = self._run_cli("audit-tables", "--results-dir", str(d3))
        self.assertEqual(r3.returncode, 0)
        rules3 = {f["rule"] for f in json.loads(r3.stdout)["findings"]}
        self.assertIn("HOST_FLOOR_EXCEEDS_NONHOST_DELTA", rules3)
        self.assertIn("SELF_CENTERED_CEILING_COLLAPSE", rules3)

    def test_p5_05_public_jargon_firewall_v11_provenance_and_superseded_ids(self) -> None:
        proj = self.root / "pub_proj"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "PubProj", "--unit-of-inference", "patient")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "metrics.tsv").write_text("arm\teff\tpval\nT\t1.5\t0.01\n", encoding="utf-8")
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_A\tresults/metrics.tsv\tarm == 'T'\teff\tvalue\t1.5\t0.01\tpatient\tok\n",
            encoding="utf-8",
        )

        # Create curated_modules_provenance + superseded_identifiers
        curated_p = proj / "00_governance" / "curated_modules.json"
        curated_p.write_text(
            json.dumps(
                [
                    {
                        "module_name": "Exhaustion_Program",
                        "source_type": "custom_literature_curated",
                        "absent_genes": ["GENE_MISSING_X"],
                        "omission_reason": "Not included in targeted panel probes",
                    },
                    {
                        "module_name": "Hallmark_Glycolysis",
                        "source_type": "platform_builtin",
                    },
                ]
            ),
            encoding="utf-8",
        )
        sup_p = proj / "00_governance" / "superseded_ids.json"
        sup_p.write_text(json.dumps(["ROI_72x500_legacy", {"old_id": "Sig_v1_deprecated", "replaced_by": "Sig_v2"}]), encoding="utf-8")

        # Include an ADMISSIBLE internal verdict receipt to verify internal verdict tier does NOT self-trigger Admissible leak
        verdict_p = proj / "00_governance" / "review_verdict.md"
        verdict_p.write_text("## Fatal Flaws\nNone.\n## Verification Evidence\n`results/metrics.tsv` `CLAIM:CLM_A`\n## Verdict\n**ADMISSIBLE**\n", encoding="utf-8")

        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--verdicts", str(verdict_p),
            "--curated-modules-json", str(curated_p),
            "--superseded-identifiers-json", str(sup_p),
            "--output", str(bundle_p),
        )
        self.assertEqual(exp.returncode, 0, exp.stdout)
        bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
        self.assertEqual(bundle["schema_version"], "gewu.evidence_bundle.v1.1")
        self.assertEqual(len(bundle["curated_modules_provenance"]), 2)
        self.assertEqual(len(bundle["superseded_identifiers"]), 2)

        # Clean scientific prose using H0/H1, M1/M2, C1q/C3, D1 must PASS!
        clean_md = proj / "clean_manuscript.md"
        clean_md.write_text(
            "Testing H0 versus H1 across M1/M2 macrophages and C1q/C3 complement in D1 yields {{CLAIM:CLM_A:.2f}}. "
            "Note that legacy ROI_72x500_legacy was superseded prior to release.\n",
            encoding="utf-8",
        )
        vb_clean = self._run_cli("verify-evidence-binding", "--bundle", str(bundle_p), "--repo-root", str(proj), "--template", str(clean_md))
        self.assertEqual(vb_clean.returncode, 0, vb_clean.stdout)

        # Leaked internal jargon + active superseded ID must FAIL + emit Contract E defect tickets
        dirty_md = proj / "dirty_manuscript.md"
        dirty_md.write_text(
            "Figure 1B (Honest) passes Kill-Shot Prosecutor Anti-Leniency Track3 Clean7 Admissible "
            "with slide-floor honesty and Honest Limitations using ROI_72x500_legacy and {{CLAIM:CLM_A:.2f}}.\n",
            encoding="utf-8",
        )
        tkt_out = proj / "00_governance" / "emitted_tickets.json"
        vb_dirty = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(dirty_md),
            "--emit-defect-tickets", str(tkt_out),
        )
        self.assertEqual(vb_dirty.returncode, 1)
        rep_dirty = json.loads(vb_dirty.stdout)
        jargon_hits = [d for d in rep_dirty["defects"] if d["rule"] == "PUBLIC_INTERNAL_JARGON_LEAK"]
        self.assertEqual(len(jargon_hits), 9, jargon_hits)
        self.assertIn("SUPERSEDED_IDENTIFIER_LEAK", {d["rule"] for d in rep_dirty["defects"]})
        self.assertTrue(tkt_out.exists())
        tkt_payload = json.loads(tkt_out.read_text(encoding="utf-8"))
        self.assertEqual(tkt_payload["schema_version"], "suite.defect_ticket.v1.1")

        # audit-privacy default (without flag) ignores jargon; with --check-public-jargon catches it
        pub_dir = self.root / "pub_check"
        pub_dir.mkdir()
        (pub_dir / "slide_copy.md").write_text("M1/M2 C1q C3 H0 H1 D1\nPanel A (Honest) Prosecutor Track2\n", encoding="utf-8")
        ap_default = self._run_cli("audit-privacy", "--target-dir", str(pub_dir))
        self.assertEqual(ap_default.returncode, 0, ap_default.stdout)
        ap_jargon = self._run_cli("audit-privacy", "--target-dir", str(pub_dir), "--check-public-jargon")
        self.assertEqual(ap_jargon.returncode, 1)
        ap_rep = json.loads(ap_jargon.stdout)
        self.assertEqual(ap_rep["finding_count"], 3)
        self.assertTrue(all(f["rule"] == "PUBLIC_INTERNAL_JARGON_LEAK" for f in ap_rep["findings"]))

    def test_p5_06_three_source_doi_cascade(self) -> None:
        dois_file = self.root / "recent_dois.txt"
        dois_file.write_text(
            "10.1000/oa.hit\n"
            "10.1000/cr.hit\n"
            "10.1000/pubmed.recent\n"
            "10.1000/handle.brandnew\n"
            "10.1000/nonexistent.404\n",
            encoding="utf-8",
        )

        def _fake_urlopen(req: object, timeout: int = 15) -> _FakeResp:
            url = getattr(req, "full_url", str(req))
            if "api.openalex.org" in url:
                return _FakeResp(
                    {
                        "results": [
                            {
                                "doi": "https://doi.org/10.1000/oa.hit",
                                "is_retracted": False,
                                "title": "OA Hit",
                                "publication_year": 2025,
                                "type": "article",
                            }
                        ]
                    }
                )
            if "api.crossref.org" in url:
                if "10.1000%2Fcr.hit" in url:
                    return _FakeResp(
                        {
                            "message": {
                                "title": ["CR Hit"],
                                "type": "journal-article",
                                "issued": {"date-parts": [[2026, 1, 1]]},
                                "update-to": [],
                            }
                        }
                    )
                raise urllib_error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))  # type: ignore[arg-type]
            if "api.datacite.org" in url:
                raise urllib_error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))  # type: ignore[arg-type]
            if "eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi" in url:
                if "10.1000%2Fpubmed.recent" in url:
                    return _FakeResp({"esearchresult": {"idlist": ["40123456"]}})
                return _FakeResp({"esearchresult": {"idlist": []}})
            if "eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi" in url:
                return _FakeResp(
                    {
                        "result": {
                            "40123456": {
                                "title": "Recent PubMed Study",
                                "pubdate": "2026 Dec 1",
                                "pubtype": ["Journal Article"],
                            }
                        }
                    }
                )
            if "doi.org/api/handles" in url:
                if "10.1000/handle.brandnew" in url:
                    return _FakeResp({"responseCode": 1, "values": [{"type": "URL", "data": {"value": "https://example.org/preprint"}}]})
                return _FakeResp({"responseCode": 100, "values": []})
            raise AssertionError(f"Unexpected URL: {url}")

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = gewu_cli.main(["cite-check", "--dois-file", str(dois_file), "--provider", "auto"])
            self.assertEqual(rc, 1)  # 10.1000/nonexistent.404 remains unresolved
            rep = json.loads(buf.getvalue())
            by_doi = {c["doi"]: c for c in rep["online_checks"]}
            self.assertEqual(by_doi["10.1000/oa.hit"]["provider"], "openalex")
            self.assertEqual(by_doi["10.1000/cr.hit"]["provider"], "crossref")
            self.assertEqual(by_doi["10.1000/pubmed.recent"]["provider"], "pubmed")
            self.assertEqual(by_doi["10.1000/pubmed.recent"]["pmid"], "40123456")
            self.assertTrue(by_doi["10.1000/pubmed.recent"]["exists"])
            self.assertEqual(by_doi["10.1000/handle.brandnew"]["provider"], "doi_handle")
            self.assertTrue(by_doi["10.1000/handle.brandnew"]["exists"])
            self.assertFalse(by_doi["10.1000/nonexistent.404"]["exists"])
            self.assertEqual(rep["clean_count"], 4)
            self.assertEqual(rep["unresolved_count"], 1)

    def test_p5_07_agents_rules_size_budget_and_checklist_exists(self) -> None:
        agents_p = REPO_ROOT / "rules" / "AGENTS.md"
        self.assertLess(agents_p.stat().st_size, 5120)
        checklist_p = REPO_ROOT / "skills" / "gewu-tribunal" / "references" / "empirical_postrun_checklist.md"
        self.assertTrue(checklist_p.exists())


if __name__ == "__main__":
    unittest.main()
