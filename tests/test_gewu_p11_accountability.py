# SIMULATION_ONLY: Unit tests for Gewu Phase P11 accountability fixes (#1-#5, v2.1.0)
# UNIT_OF_INFERENCE: isolated_test_case
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_pack  # noqa: E402
import forensics_ext  # noqa: E402
import gewu_cli  # noqa: E402


class GewuPhaseP11AccountabilityTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_cli(
        self,
        *cli_args: str,
        env_overrides: dict[str, str] | None = None,
        clear_env: tuple[str, ...] = (),
    ) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        for k in clear_env:
            env.pop(k, None)
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "gewu_cli.py"), *cli_args],
            capture_output=True,
            text=True,
            env=env,
        )

    # -----------------------------------------------------------------------
    # Fix #1: Partial-Scope Audit Bypass & Release Seal Block
    # -----------------------------------------------------------------------
    def test_p11_01_partial_scope_audit_bypass_and_release_seal_block(self) -> None:
        proj = self.root / "study_scope"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "ScopeP11", "--unit-of-inference", "patient")

        # Active code directories across multiple nested folders
        (proj / "scripts").mkdir(parents=True, exist_ok=True)
        (proj / "cohort_alpha" / "pipeline").mkdir(parents=True, exist_ok=True)
        (proj / "cohort_beta" / "pipeline").mkdir(parents=True, exist_ok=True)
        (proj / "exploratory").mkdir(parents=True, exist_ok=True)
        (proj / "scripts" / "s01_clean.py").write_text("# UNIT_OF_INFERENCE: patient\nx = 1\n", encoding="utf-8")
        (proj / "cohort_alpha" / "pipeline" / "a01.py").write_text("# UNIT_OF_INFERENCE: patient\na = 2\n", encoding="utf-8")
        (proj / "cohort_beta" / "pipeline" / "b01.R").write_text("# UNIT_OF_INFERENCE: patient\nb <- 3\n", encoding="utf-8")
        (proj / "exploratory" / "exp01.py").write_text("# UNIT_OF_INFERENCE: patient\ne = 4\n", encoding="utf-8")

        # Archived / skipped directories (must NOT trigger PARTIAL_SCOPE_AUDIT_BYPASS)
        (proj / "01_inputs_ro").mkdir(parents=True, exist_ok=True)
        (proj / "01_inputs_ro" / "ro_helper.py").write_text("bad = 1\n", encoding="utf-8")
        (proj / "legacy_bak").mkdir(parents=True, exist_ok=True)
        (proj / "legacy_bak" / "old.py").write_text("old = 1\n", encoding="utf-8")
        (proj / "archived_v1").mkdir(parents=True, exist_ok=True)
        (proj / "archived_v1" / ".SUPERSEDED_ARCHIVED").write_text("archived\n", encoding="utf-8")
        (proj / "archived_v1" / "retired.py").write_text("retired = 1\n", encoding="utf-8")
        (proj / "superseded_mod").mkdir(parents=True, exist_ok=True)
        (proj / "superseded_mod" / "old_step.py").write_text("sup = 1\n", encoding="utf-8")
        (proj / "00_governance" / "CODE_TO_SLIDE_TRACEABILITY_MANIFEST.tsv").write_text(
            "script_path\tstatus\n"
            "cohort_alpha/pipeline/a01.py\tVERIFIED_ON_DISK\n"
            "superseded_mod/old_step.py\tSUPERSEDED_ARCHIVED\n",
            encoding="utf-8",
        )

        # 1) Narrow strict audit without --allow-partial-scope -> REJECTED + PARTIAL_SCOPE_AUDIT_BYPASS
        r_narrow = self._run_cli("audit-code", "--target-dir", str(proj / "cohort_alpha" / "pipeline"), "--strict")
        self.assertEqual(r_narrow.returncode, 1)
        rep_narrow = json.loads(r_narrow.stdout)
        self.assertEqual(rep_narrow["status"], "REJECTED")
        self.assertTrue(rep_narrow["partial_scope"])
        self.assertIn("PARTIAL_SCOPE_AUDIT_BYPASS", {f["rule"] for f in rep_narrow["findings"]})
        self.assertEqual(
            rep_narrow["uncovered_active_dirs"],
            ["cohort_beta/pipeline", "exploratory", "scripts"],
        )
        self.assertEqual(rep_narrow["scanned_dirs"], ["cohort_alpha/pipeline"])

        # 2) Narrow strict audit WITH --allow-partial-scope -> PARTIAL-SCOPE-UNVERIFIED (NEVER STATIC-CLEAN)
        partial_json = proj / "00_governance" / "partial_code_audit.json"
        r_allow = self._run_cli(
            "audit-code",
            "--target-dir", str(proj / "cohort_alpha" / "pipeline"),
            "--strict",
            "--allow-partial-scope",
            "--output", str(partial_json),
        )
        self.assertEqual(r_allow.returncode, 0, r_allow.stdout)
        rep_allow = json.loads(r_allow.stdout)
        self.assertEqual(rep_allow["status"], "PARTIAL-SCOPE-UNVERIFIED")
        self.assertTrue(rep_allow["partial_scope"])
        self.assertEqual(
            rep_allow["uncovered_active_dirs"],
            ["cohort_beta/pipeline", "exploratory", "scripts"],
        )

        # 3) Full-project strict audit -> STATIC-CLEAN, partial_scope=False
        full_json = proj / "00_governance" / "full_code_audit.json"
        r_full = self._run_cli(
            "audit-code",
            "--target-dir", str(proj),
            "--strict",
            "--r-parser", "fallback",
            "--output", str(full_json),
        )
        self.assertEqual(r_full.returncode, 0, r_full.stdout)
        rep_full = json.loads(r_full.stdout)
        self.assertEqual(rep_full["status"], "STATIC-CLEAN")
        self.assertFalse(rep_full["partial_scope"])
        self.assertEqual(rep_full["uncovered_active_dirs"], [])
        self.assertEqual(
            rep_full["scanned_dirs"],
            ["cohort_alpha/pipeline", "cohort_beta/pipeline", "exploratory", "scripts"],
        )

        # 4) verify-evidence-binding --code-audit-json blocks seal on PARTIAL-SCOPE-UNVERIFIED, passes on STATIC-CLEAN
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "summary.tsv").write_text("metric\tval\texact_p\tadj_p\neff\t1.50\t0.01\t0.02\n", encoding="utf-8")
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_1\tresults/summary.tsv\tmetric == 'eff'\tval\tvalue\t1.50\t0.01\tpatient\tprimary\n",
            encoding="utf-8",
        )
        bundle_p = proj / "00_governance" / "evidence_bundle.json"
        cid_author = "p11_author_001"
        cid_sealer = "p11_sealer_002"
        r_exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--schema-version", "v2.0",
            "--output", str(bundle_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": cid_author},
        )
        self.assertEqual(r_exp.returncode, 0, r_exp.stdout + r_exp.stderr)
        tmpl_p = proj / "manuscript.tmpl.md"
        tmpl_p.write_text("Effect size was {{CLAIM:CLM_1:.2f}} across patients.\n", encoding="utf-8")
        seal_p = proj / "00_governance" / "release_seal.v2.json"

        r_block = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--code-audit-json", str(partial_json),
            "--emit-release-seal", str(seal_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": cid_sealer},
        )
        self.assertEqual(r_block.returncode, 1)
        self.assertIn("PARTIAL_SCOPE_SEAL_FORBIDDEN", {d["rule"] for d in json.loads(r_block.stdout)["defects"]})
        self.assertFalse(seal_p.exists())

        sg_p11 = proj / "00_governance" / "WENSHU_DECK_SHIP_GATE.json"
        sg_p11_obj = {
            "schema_version": "wenshu.ship_gate.v1.0",
            "status": "SHIP-GATE-PASSED",
            "verdict": "SHIP-GATE-PASSED",
            "passed": True,
            "unsafe_draft": False,
            "critical_count": 0,
            "high_count": 0,
            "created_at_utc": "2099-01-01T00:00:00Z",
        }
        sg_p11_obj["report_sha256"] = evidence_pack.canonical_payload_sha256(sg_p11_obj, "report_sha256")
        sg_p11.write_text(json.dumps(sg_p11_obj), encoding="utf-8")

        r_seal = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle_p),
            "--repo-root", str(proj),
            "--template", str(tmpl_p),
            "--code-audit-json", str(full_json),
            "--emit-release-seal", str(seal_p),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": cid_sealer},
        )
        self.assertEqual(r_seal.returncode, 0, r_seal.stdout + r_seal.stderr)
        self.assertTrue(seal_p.exists())
        self.assertEqual(json.loads(seal_p.read_text(encoding="utf-8"))["status"], "RELEASE-SEALED")

    # -----------------------------------------------------------------------
    # Fix #2(a): Clinical Antonym Keywords in FUZZY_ENTITY_REGEX_MATCH
    # -----------------------------------------------------------------------
    def test_p11_02_clinical_antonym_regex_python_and_r(self) -> None:
        bad_dir = self.root / "bad_antonym"
        bad_dir.mkdir()
        py_bad = bad_dir / "bad_clinical_filter.py"
        py_bad.write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import re\n"
            "def filter_cohorts(df, label):\n"
            "    m1 = df['tissue'].str.contains('Tumor')\n"
            "    m2 = df['response'].str.contains('Responder')\n"
            "    m3 = re.search('Treated', label)\n"
            "    return m1, m2, m3\n",
            encoding="utf-8",
        )
        r_bad = bad_dir / "bad_clinical_filter.R"
        r_bad.write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "is_t <- grepl('Tumor', df$Tissue)\n"
            "is_r <- grep('Responder', meta$Status)\n",
            encoding="utf-8",
        )
        res_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict", "--r-parser", "fallback")
        self.assertEqual(res_bad.returncode, 1)
        findings = json.loads(res_bad.stdout)["findings"]
        py_hits = [f for f in findings if f["file"].endswith("bad_clinical_filter.py") and f["rule"] == "FUZZY_ENTITY_REGEX_MATCH"]
        r_hits = [f for f in findings if f["file"].endswith("bad_clinical_filter.R") and f["rule"] == "FUZZY_ENTITY_REGEX_MATCH"]
        self.assertEqual(len(py_hits), 3, py_hits)
        self.assertEqual(len(r_hits), 2, r_hits)

        # Direct forensics_ext bridge also detects all 3 Python hits
        ext_hits = forensics_ext.scan_python_p11_physics_and_antonyms(py_bad, py_bad.read_text(encoding="utf-8"))
        self.assertEqual(len([h for h in ext_hits if h["rule"] == "FUZZY_ENTITY_REGEX_MATCH"]), 3)

        # Clean anchored / negated / exact / comment / log controls -> 0 FP
        good_dir = self.root / "good_antonym"
        good_dir.mkdir()
        (good_dir / "clean_clinical_filter.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "# Note: distinguish Tumor from Non-Tumor and Responder from Non-Responder\n"
            "import logging\n"
            "import re\n"
            "def filter_cohorts(df, label):\n"
            "    logging.info('Filtering Tumor vs Non-Tumor samples')\n"
            "    m1 = df['tissue'].str.contains(r'^Tumor$')\n"
            "    m2 = df['tissue'].str.contains('Tumor') & ~df['tissue'].str.contains('Non-Tumor')\n"
            "    m3 = df['response'].isin(['Responder'])\n"
            "    m4 = re.search(r'(?<!Un)Treated$', label)\n"
            "    return m1, m2, m3, m4\n",
            encoding="utf-8",
        )
        (good_dir / "clean_clinical_filter.R").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "# Filter Tumor vs Non-Tumor cleanly\n"
            "is_t1 <- grepl('^Tumor$', df$Tissue)\n"
            "is_t2 <- grepl('Tumor', df$Tissue) & !grepl('Non-Tumor', df$Tissue)\n"
            "is_t3 <- grepl('Tumor', df$Tissue, fixed = TRUE)\n"
            "is_r <- meta$Status == 'Responder'\n",
            encoding="utf-8",
        )
        res_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict", "--r-parser", "fallback")
        self.assertEqual(res_good.returncode, 0, res_good.stdout)
        self.assertEqual(json.loads(res_good.stdout)["critical_count"], 0)

    # -----------------------------------------------------------------------
    # Fix #2(b): UNNORMALIZED_ANNDATA_RAW_MEAN (per-variable, per-block)
    # -----------------------------------------------------------------------
    def test_p11_03_unnormalized_anndata_raw_mean_per_block(self) -> None:
        bad_dir = self.root / "bad_h5ad"
        bad_dir.mkdir()
        mixed_py = bad_dir / "mixed_blocks.py"
        mixed_py.write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import anndata as ad\n"
            "import numpy as np\n"
            "import pandas as pd\n"
            "def run_cohorts(p1, p2, idx, genes):\n"
            "    # Block 1: properly library-size normalized -> MUST NOT flag\n"
            "    av = ad.read_h5ad(p1, backed='r')\n"
            "    sub_a = av[:, idx].X.toarray()\n"
            "    tot_umi = av.obs['n_counts'].values\n"
            "    expr_a = np.log2(sub_a / tot_umi[:, None] * 1e6 + 1.0)\n"
            "    df_a = pd.DataFrame(expr_a, columns=genes)\n"
            "    mean_a = df_a.groupby('patient')['G1'].mean()\n"
            "    # Block 2: unnormalized raw .X mean -> MUST flag\n"
            "    ah = ad.read_h5ad(p2, backed='r')\n"
            "    subX = ah[:, idx].X\n"
            "    df_b = pd.DataFrame(subX, columns=genes)\n"
            "    out = []\n"
            "    for pat, grp in df_b.groupby('patient'):\n"
            "        out.append(grp['G1'].mean())\n"
            "    return mean_a, out\n",
            encoding="utf-8",
        )
        res_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict")
        self.assertEqual(res_bad.returncode, 1)
        h5_hits = [f for f in json.loads(res_bad.stdout)["findings"] if f["rule"] == "UNNORMALIZED_ANNDATA_RAW_MEAN"]
        self.assertEqual(len(h5_hits), 1, h5_hits)
        self.assertIn("'ah'", h5_hits[0]["detail"])
        self.assertGreaterEqual(h5_hits[0]["line"], 14)

        # Clean scanpy normalize_total + log1p, and # ANNDATA_X_SCALE_VERIFIED: -> 0 FP
        good_dir = self.root / "good_h5ad"
        good_dir.mkdir()
        (good_dir / "clean_scanpy.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import scanpy as sc\n"
            "import numpy as np\n"
            "def summarize(path, idx):\n"
            "    adata = sc.read_h5ad(path)\n"
            "    sc.pp.normalize_total(adata, target_sum=1e4)\n"
            "    sc.pp.log1p(adata)\n"
            "    return np.mean(adata[:, idx].X, axis=0)\n",
            encoding="utf-8",
        )
        (good_dir / "clean_verified_scale.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "# ANNDATA_X_SCALE_VERIFIED: upstream log1p(CP10k) matrix verified\n"
            "import anndata as ad\n"
            "import numpy as np\n"
            "def summarize(path, idx):\n"
            "    adata = ad.read_h5ad(path, backed='r')\n"
            "    return np.nanmean(adata[:, idx].X, axis=0)\n",
            encoding="utf-8",
        )
        res_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict")
        self.assertEqual(res_good.returncode, 0, res_good.stdout)
        self.assertEqual(json.loads(res_good.stdout)["critical_count"], 0)

    # -----------------------------------------------------------------------
    # Fix #2(c): UNSCALED_SPATIAL_PIXEL_AS_MICRON
    # -----------------------------------------------------------------------
    def test_p11_04_unscaled_spatial_pixel_as_micron(self) -> None:
        bad_dir = self.root / "bad_spatial"
        bad_dir.mkdir()
        (bad_dir / "mixed_spatial.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "from scipy.spatial import cKDTree\n"
            "CODEX_UM_PER_PX = 0.3774\n"
            "def run_scaled(df):\n"
            "    xy_um = df[['X', 'Y']].values * CODEX_UM_PER_PX\n"
            "    tree = cKDTree(xy_um)\n"
            "    nbrs = tree.query_ball_point(xy_um, r=50)\n"
            "    return {'Margin_Radius_um': 50, 'n': len(nbrs)}\n"
            "def run_unscaled(df):\n"
            "    coords = df[['X', 'Y']].values\n"
            "    tree_bad = cKDTree(coords)\n"
            "    rad_um = 100\n"
            "    nbrs = tree_bad.query_ball_point(coords, r=rad_um)\n"
            "    return {'r100': len(nbrs)}\n",
            encoding="utf-8",
        )
        res_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict")
        self.assertEqual(res_bad.returncode, 1)
        sp_hits = [f for f in json.loads(res_bad.stdout)["findings"] if f["rule"] == "UNSCALED_SPATIAL_PIXEL_AS_MICRON"]
        self.assertEqual(len(sp_hits), 1, sp_hits)
        self.assertIn("coords", sp_hits[0]["detail"])
        self.assertGreaterEqual(sp_hits[0]["line"], 9)

        # Clean scaled, native um columns, annotated microns, and non-micron KDTree -> 0 FP
        good_dir = self.root / "good_spatial"
        good_dir.mkdir()
        (good_dir / "clean_spatial.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import numpy as np\n"
            "from scipy.spatial import cKDTree\n"
            "def scaled_two_hop(df, microns_per_pixel):\n"
            "    x_um = df['pxl_col'] * microns_per_pixel\n"
            "    y_um = df['pxl_row'] * microns_per_pixel\n"
            "    xy = np.column_stack([x_um, y_um])\n"
            "    tree = cKDTree(xy)\n"
            "    return tree.query_ball_point(xy, r=50)  # 50 um\n"
            "def native_microns(df):\n"
            "    # COORDINATES_VERIFIED_MICRONS: native micron coordinates\n"
            "    xy = df[['x_centroid', 'y_centroid']].values\n"
            "    tree = cKDTree(xy)\n"
            "    return tree.query_ball_point(xy, r=25)  # r25\n"
            "def feature_space_knn(emb):\n"
            "    tree = cKDTree(emb)\n"
            "    return tree.query(emb, k=15)\n",
            encoding="utf-8",
        )
        res_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict")
        self.assertEqual(res_good.returncode, 0, res_good.stdout)
        self.assertEqual(json.loads(res_good.stdout)["critical_count"], 0)

    # -----------------------------------------------------------------------
    # Fix #3: Expanded Public Academic Jargon Firewall & .canvas.json Scan
    # -----------------------------------------------------------------------
    def test_p11_05_expanded_public_jargon_firewall_and_canvas_json(self) -> None:
        pub_bad = self.root / "pub_bad"
        pub_bad.mkdir()
        (pub_bad / "slide_01_notes.txt").write_text(
            "Pipeline architecture follows L0-L4 Raw Read-Only frozen foundations.\n"
            "We verify 128 Dynamic Claims and Null-Tagged Claims in CLAIMS_LEDGER.\n"
            "Cohort Clean60 Wave 4 achieved [BLOCKER RESOLVED] under SAP v2.0 (Ledger-Verified).\n",
            encoding="utf-8",
        )
        (pub_bad / "fig01.canvas.json").write_text(
            json.dumps(
                {
                    "schema_version": "danqing.canvas_manifest.v2.0",
                    "canvas_strings": [
                        "L0-L4 Frozen Foundations",
                        "Clean12 Wave 2 — SAP v1.0",
                    ],
                    "text_entries": [
                        {"text": "Ledger-Verified 42 Dynamic Claims [GATE RESOLVED]"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        r_bad = self._run_cli("audit-privacy", "--target-dir", str(pub_bad), "--check-public-jargon")
        self.assertEqual(r_bad.returncode, 1)
        rep_bad = json.loads(r_bad.stdout)
        tags_found = {f.get("token_tag") for f in rep_bad["findings"] if f.get("rule") == "PUBLIC_INTERNAL_JARGON_LEAK"}
        expected_new_tags = {
            "L0_L4_ARCH",
            "DYNAMIC_CLAIMS",
            "NULL_TAGGED_CLAIMS",
            "LEDGER_VERIFIED",
            "BRACKET_RESOLVED",
            "CLEAN_COHORT_INTERNAL",
            "WAVE_INTERNAL",
            "SAP_VERSION_INTERNAL",
        }
        self.assertEqual(expected_new_tags, tags_found & expected_new_tags)
        canvas_hits = [f for f in rep_bad["findings"] if f["file"] == "fig01.canvas.json"]
        self.assertGreaterEqual(len(canvas_hits), 6, canvas_hits)

        pub_clean = self.root / "pub_clean"
        pub_clean.mkdir()
        (pub_clean / "slide_01_notes.txt").write_text(
            "Pre-specified survival and spatial transcriptomic analyses across independent patient cohorts.\n",
            encoding="utf-8",
        )
        (pub_clean / "fig01.canvas.json").write_text(
            json.dumps(
                {
                    "schema_version": "danqing.canvas_manifest.v2.0",
                    "canvas_strings": ["Progression-free survival across cohorts", "Hazard ratio (95% CI)"],
                }
            ),
            encoding="utf-8",
        )
        r_clean = self._run_cli("audit-privacy", "--target-dir", str(pub_clean), "--check-public-jargon")
        self.assertEqual(r_clean.returncode, 0, r_clean.stdout)
        self.assertEqual(json.loads(r_clean.stdout)["status"], "PRIVACY-CLEAN")

    # -----------------------------------------------------------------------
    # Fix #4: Detect Unfrozen Active Pipeline Scripts in freeze --mode verify
    # -----------------------------------------------------------------------
    def test_p11_06_freeze_verify_unfrozen_active_pipeline_scripts(self) -> None:
        proj = self.root / "proj_freeze_p11"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "FreezeP11", "--unit-of-inference", "patient")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "pipeline").mkdir(parents=True, exist_ok=True)
        (proj / "cohort_ext" / "pipeline").mkdir(parents=True, exist_ok=True)
        (proj / "legacy_archive" / "pipeline").mkdir(parents=True, exist_ok=True)
        (proj / "superseded_run" / "pipeline").mkdir(parents=True, exist_ok=True)

        tbl = proj / "results" / "summary.tsv"
        tbl.write_text("id\tval\nP1\t1.2\n", encoding="utf-8")
        p1 = proj / "pipeline" / "01_extract.py"
        p1.write_text("# UNIT_OF_INFERENCE: patient\nx = 1\n", encoding="utf-8")
        p2 = proj / "cohort_ext" / "pipeline" / "02_meta.R"
        p2.write_text("# UNIT_OF_INFERENCE: patient\ny <- 2\n", encoding="utf-8")
        (proj / "legacy_archive" / "pipeline" / "old.py").write_text("old = 1\n", encoding="utf-8")
        (proj / "superseded_run" / ".SUPERSEDED_ARCHIVED").write_text("archived\n", encoding="utf-8")
        (proj / "superseded_run" / "pipeline" / "sup.py").write_text("sup = 1\n", encoding="utf-8")

        manifest = proj / "00_governance" / "FROZEN_MANIFEST.tsv"
        # Freeze only results/summary.tsv -> active pipeline scripts are unfrozen!
        r_cr = self._run_cli("freeze", "--mode", "create", "--manifest", str(manifest), "--root", str(proj), "--paths", str(tbl))
        self.assertEqual(r_cr.returncode, 0, r_cr.stderr)

        r_inc = self._run_cli("freeze", "--mode", "verify", "--manifest", str(manifest), "--root", str(proj))
        self.assertEqual(r_inc.returncode, 1)
        rep_inc = json.loads(r_inc.stdout)
        self.assertEqual(rep_inc["status"], "PROVENANCE-INCOMPLETE")
        self.assertEqual(
            rep_inc["unfrozen_active_scripts"],
            ["cohort_ext/pipeline/02_meta.R", "pipeline/01_extract.py"],
        )
        self.assertEqual(
            {f["rule"] for f in rep_inc["findings"]},
            {"UNFROZEN_ACTIVE_PIPELINE_SCRIPT"},
        )

        # Freeze results + active pipeline scripts -> PROVENANCE-INTACT
        r_cr2 = self._run_cli(
            "freeze", "--mode", "create",
            "--manifest", str(manifest),
            "--root", str(proj),
            "--paths", str(tbl), str(p1), str(p2),
        )
        self.assertEqual(r_cr2.returncode, 0, r_cr2.stderr)
        r_ok = self._run_cli("freeze", "--mode", "verify", "--manifest", str(manifest), "--root", str(proj))
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout)
        rep_ok = json.loads(r_ok.stdout)
        self.assertEqual(rep_ok["status"], "PROVENANCE-INTACT")
        self.assertEqual(rep_ok["unfrozen_active_scripts"], [])
        self.assertEqual(rep_ok["findings"], [])

    # -----------------------------------------------------------------------
    # Fix #5 & Structural Invariants (v2.1.0, 26 subcommands, AGENTS.md < 5120)
    # -----------------------------------------------------------------------
    def test_p11_07_prosecutor_anti_sloth_and_v210_invariants(self) -> None:
        pros_txt = (REPO_ROOT / "agents" / "gewu-prosecutor.md").read_text(encoding="utf-8")
        self.assertIn("STRICTLY FORBIDDEN", pros_txt)
        self.assertIn("PARTIAL-SCOPE-UNVERIFIED", pros_txt)
        self.assertIn("--require-fdr", pros_txt)
        self.assertIn("freeze --mode verify", pros_txt)
        self.assertIn("3 upstream primary analysis scripts", pros_txt)
        self.assertIn("3 raw result TSV tables", pros_txt)
        self.assertIn("scanned_dirs", pros_txt)
        self.assertIn("files_scanned", pros_txt)

        # Exact 26 subcommands, AGENTS.md < 5120 bytes, v2.1.0 across metadata files
        parser = gewu_cli.build_parser()
        sub_actions = [a for a in parser._actions if getattr(a, "choices", None) is not None]
        self.assertEqual(len(sub_actions[0].choices), 28)
        self.assertLess((REPO_ROOT / "rules" / "AGENTS.md").stat().st_size, 5120)
        self.assertEqual(json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"], "3.3.1")
        self.assertIn('version = "3.3.1"', (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn('__version__ = "3.3.1"', (REPO_ROOT / "src" / "gewu" / "__init__.py").read_text(encoding="utf-8"))
        self.assertIn("version: 3.3.1", (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8"))

        # Confirm ZERO_VARIANCE_METRIC remains Rule 1 in cmd_audit_tables
        src_cli = (SCRIPTS_DIR / "gewu_cli.py").read_text(encoding="utf-8")
        at_idx = src_cli.index("def cmd_audit_tables(")
        zv_idx = src_cli.index("ZERO_VARIANCE_METRIC", at_idx)
        r2_idx = src_cli.index("DUPLICATE_SENSITIVITY_COLUMN", at_idx)
        self.assertLess(zv_idx, r2_idx)


if __name__ == "__main__":
    unittest.main()
