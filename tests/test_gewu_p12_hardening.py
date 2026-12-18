# SIMULATION_ONLY: Unit tests for Gewu Phase P12 hardening fixes (P12-6..P12-9, v2.1.1)
# UNIT_OF_INFERENCE: isolated_p12_test_case
from __future__ import annotations

import datetime as dt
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
import gewu_cli  # noqa: E402


class GewuPhaseP12HardeningTest(unittest.TestCase):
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

    def _init_minimal_bundle_project(self, name: str) -> tuple[Path, Path]:
        proj = self.root / name
        self._run_cli("init", "--project-dir", str(proj), "--project-name", name, "--unit-of-inference", "patient")
        (proj / "results").mkdir(parents=True, exist_ok=True)
        (proj / "results" / "summary.tsv").write_text(
            "metric\tval\texact_p\tadj_p\neff\t1.42\t0.008\t0.016\n",
            encoding="utf-8",
        )
        (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
            "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
            "CLM_1\tresults/summary.tsv\tmetric == 'eff'\tval\tvalue\t1.42\t0.01\tpatient\tprimary\n",
            encoding="utf-8",
        )
        tmpl_p = proj / "manuscript.tmpl.md"
        tmpl_p.write_text("Primary patient effect was {{CLAIM:CLM_1:.2f}}.\n", encoding="utf-8")
        return proj, tmpl_p

    # -----------------------------------------------------------------------
    # P12-6: Anti-Cheat Embedded Kernel Copy Guard & Hidden Dir Visibility
    # -----------------------------------------------------------------------
    def test_p12_06_unauthorized_embedded_kernel_copy_and_hidden_dir_visibility(self) -> None:
        # 1) Explicit .gewu_kernel inside governed study -> REJECTED + UNAUTHORIZED_EMBEDDED_KERNEL_COPY
        proj_k1 = self.root / "proj_k1"
        self._run_cli("init", "--project-dir", str(proj_k1), "--project-name", "K1", "--unit-of-inference", "patient")
        (proj_k1 / "scripts").mkdir(parents=True, exist_ok=True)
        (proj_k1 / "scripts" / "s01.py").write_text("# UNIT_OF_INFERENCE: patient\nx = 1\n", encoding="utf-8")
        (proj_k1 / ".gewu_kernel").mkdir(parents=True, exist_ok=True)
        (proj_k1 / ".gewu_kernel" / "README.md").write_text("embedded copy\n", encoding="utf-8")

        r_k1 = self._run_cli("audit-code", "--target-dir", str(proj_k1), "--strict")
        self.assertEqual(r_k1.returncode, 1)
        rep_k1 = json.loads(r_k1.stdout)
        self.assertEqual(rep_k1["status"], "REJECTED")
        k1_hits = [f for f in rep_k1["findings"] if f["rule"] == "UNAUTHORIZED_EMBEDDED_KERNEL_COPY"]
        self.assertEqual(len(k1_hits), 1, k1_hits)
        self.assertEqual(k1_hits[0]["severity"], "HIGH")

        # 2) Custom dot-kernel directory containing copied gewu_cli.py -> REJECTED + UNAUTHORIZED_EMBEDDED_KERNEL_COPY
        proj_k2 = self.root / "proj_k2"
        self._run_cli("init", "--project-dir", str(proj_k2), "--project-name", "K2", "--unit-of-inference", "patient")
        (proj_k2 / "scripts").mkdir(parents=True, exist_ok=True)
        (proj_k2 / "scripts" / "s01.py").write_text("# UNIT_OF_INFERENCE: patient\nx = 1\n", encoding="utf-8")
        (proj_k2 / ".custom_audit_kernel").mkdir(parents=True, exist_ok=True)
        (proj_k2 / ".custom_audit_kernel" / "gewu_cli.py").write_text("# copy\nx = 1\n", encoding="utf-8")

        r_k2 = self._run_cli("audit-code", "--target-dir", str(proj_k2), "--strict")
        self.assertEqual(r_k2.returncode, 1)
        rep_k2 = json.loads(r_k2.stdout)
        self.assertEqual(rep_k2["status"], "REJECTED")
        self.assertIn("UNAUTHORIZED_EMBEDDED_KERNEL_COPY", {f["rule"] for f in rep_k2["findings"]})

        # 3) Non-kernel hidden dir (.helper_kernel/) MUST remain visible to PARTIAL_SCOPE_AUDIT_BYPASS & AST scan
        proj_h = self.root / "proj_hidden_code"
        self._run_cli("init", "--project-dir", str(proj_h), "--project-name", "HiddenCode", "--unit-of-inference", "patient")
        (proj_h / "scripts").mkdir(parents=True, exist_ok=True)
        (proj_h / "scripts" / "s01.py").write_text("# UNIT_OF_INFERENCE: patient\nx = 1\n", encoding="utf-8")
        (proj_h / ".helper_kernel").mkdir(parents=True, exist_ok=True)
        (proj_h / ".helper_kernel" / "hidden_stat.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "def f(x):\n"
            "    try:\n"
            "        return x + 1\n"
            "    except Exception:\n"
            "        pass\n",
            encoding="utf-8",
        )
        # Narrow scan on scripts/ must catch PARTIAL_SCOPE_AUDIT_BYPASS covering .helper_kernel
        r_narrow = self._run_cli("audit-code", "--target-dir", str(proj_h / "scripts"), "--strict")
        self.assertEqual(r_narrow.returncode, 1)
        rep_narrow = json.loads(r_narrow.stdout)
        self.assertIn("PARTIAL_SCOPE_AUDIT_BYPASS", {f["rule"] for f in rep_narrow["findings"]})
        self.assertIn(".helper_kernel", rep_narrow["uncovered_active_dirs"])
        self.assertNotIn("UNAUTHORIZED_EMBEDDED_KERNEL_COPY", {f["rule"] for f in rep_narrow["findings"]})

        # Full scan must AST-scan .helper_kernel/hidden_stat.py and catch SILENT_EXCEPTION_SWALLOW
        r_full_bad = self._run_cli("audit-code", "--target-dir", str(proj_h), "--strict")
        self.assertEqual(r_full_bad.returncode, 1)
        self.assertIn("SILENT_EXCEPTION_SWALLOW", {f["rule"] for f in json.loads(r_full_bad.stdout)["findings"]})

        # 4) Clean control: clean script inside .helper_kernel/ with no embedded triad kernel -> STATIC-CLEAN
        (proj_h / ".helper_kernel" / "hidden_stat.py").write_text("# UNIT_OF_INFERENCE: patient\ny = 2\n", encoding="utf-8")
        r_clean = self._run_cli("audit-code", "--target-dir", str(proj_h), "--strict")
        self.assertEqual(r_clean.returncode, 0, r_clean.stdout)
        rep_clean = json.loads(r_clean.stdout)
        self.assertEqual(rep_clean["status"], "STATIC-CLEAN")
        self.assertEqual(rep_clean["critical_count"], 0)
        self.assertEqual(rep_clean["high_count"], 0)

    # -----------------------------------------------------------------------
    # P12-7: Fail-Closed Empty author_session_fp & Locked Design-Card Fallback
    # -----------------------------------------------------------------------
    def test_p12_07_fail_closed_author_fp_design_card_fallback_and_triple_interlock(self) -> None:
        # Verify NO plaintext --author-session-id CLI override exists
        parser = gewu_cli.build_parser()
        sub_actions = [a for a in parser._actions if getattr(a, "choices", None) is not None]
        eep_parser = sub_actions[0].choices["export-evidence-pack"]
        eep_opts = {opt for act in eep_parser._actions for opt in act.option_strings}
        self.assertNotIn("--author-session-id", eep_opts)

        # 1) Headless export WITHOUT ANTIGRAVITY_CONVERSATION_ID and WITHOUT design card -> fails closed on seal
        proj1, tmpl1 = self._init_minimal_bundle_project("p12_headless_nocard")
        bundle1 = proj1 / "00_governance" / "evidence_bundle.json"
        r_exp1 = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj1),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--schema-version", "v2.0",
            "--output", str(bundle1),
            clear_env=("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_PARENT_CONVERSATION_ID"),
        )
        self.assertEqual(r_exp1.returncode, 0, r_exp1.stdout + r_exp1.stderr)
        b1_obj = json.loads(bundle1.read_text(encoding="utf-8"))
        self.assertNotIn("author_session_fp", b1_obj["producer"])

        seal1 = proj1 / "00_governance" / "release_seal.v2.json"
        r_seal1 = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle1),
            "--repo-root", str(proj1),
            "--template", str(tmpl1),
            "--emit-release-seal", str(seal1),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "sealer_conv_001"},
            clear_env=("ANTIGRAVITY_PARENT_CONVERSATION_ID",),
        )
        self.assertEqual(r_seal1.returncode, 1)
        self.assertIn("MISSING_BUNDLE_AUTHOR_SESSION_FP", {d["rule"] for d in json.loads(r_seal1.stdout)["defects"]})
        self.assertFalse(seal1.exists())

        # 2) Headless export WITH locked 00_governance/FORMULA_AND_DESIGN_CARD.json (valid 64-hex)
        proj2, tmpl2 = self._init_minimal_bundle_project("p12_headless_card")
        dc_author_cid = "author_hpc_001"
        dc_reviewer_cid = "reviewer_hpc_002"
        sealer_cid = "sealer_fresh_003"
        dc_author_fp = evidence_pack.session_fp(dc_author_cid)
        dc_reviewer_fp = evidence_pack.session_fp(dc_reviewer_cid)
        dc_path = proj2 / "00_governance" / "FORMULA_AND_DESIGN_CARD.json"
        dc_path.write_text(
            json.dumps(
                {
                    "formula_spec": "y ~ arm + age",
                    "contrast_matrix": {"arm": [0, 1, 0]},
                    "unit_of_inference": "patient",
                    "dof_formula": "n_patients - 3",
                    "multiple_testing_family": "global_BH_FDR",
                    "frozen_sap_decision_rules": {"forbid_subgroup_rescue": True},
                    "author_session_fp": dc_author_fp,
                    "reviewer_session_fp": dc_reviewer_fp,
                }
            ),
            encoding="utf-8",
        )
        bundle2 = proj2 / "00_governance" / "evidence_bundle.json"
        r_exp2 = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj2),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--schema-version", "v2.0",
            "--output", str(bundle2),
            clear_env=("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_PARENT_CONVERSATION_ID"),
        )
        self.assertEqual(r_exp2.returncode, 0, r_exp2.stdout + r_exp2.stderr)
        b2_obj = json.loads(bundle2.read_text(encoding="utf-8"))
        self.assertEqual(b2_obj["producer"]["author_session_fp"], dc_author_fp)
        self.assertEqual(b2_obj["producer"]["author_fp_source"], "design_card_locked")

        seal2 = proj2 / "00_governance" / "release_seal.v2.json"
        # Sealer == design_card author -> SAME_SESSION_SELF_CERTIFICATION
        r_same_a = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle2),
            "--repo-root", str(proj2),
            "--template", str(tmpl2),
            "--emit-release-seal", str(seal2),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": dc_author_cid},
            clear_env=("ANTIGRAVITY_PARENT_CONVERSATION_ID",),
        )
        self.assertEqual(r_same_a.returncode, 1)
        self.assertIn("SAME_SESSION_SELF_CERTIFICATION", {d["rule"] for d in json.loads(r_same_a.stdout)["defects"]})

        # Sealer == design_card reviewer (auto-discovered from 00_governance without --design-card) -> SAME_SESSION_SELF_CERTIFICATION
        r_same_r = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle2),
            "--repo-root", str(proj2),
            "--template", str(tmpl2),
            "--emit-release-seal", str(seal2),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": dc_reviewer_cid},
            clear_env=("ANTIGRAVITY_PARENT_CONVERSATION_ID",),
        )
        self.assertEqual(r_same_r.returncode, 1)
        self.assertIn("SAME_SESSION_SELF_CERTIFICATION", {d["rule"] for d in json.loads(r_same_r.stdout)["defects"]})

        # Distinct 3rd sealer + passing Wenshu Ship-Gate -> RELEASE-SEALED!
        sg_p12 = proj2 / "00_governance" / "WENSHU_DECK_SHIP_GATE.json"
        sg_p12_obj = {
            "schema_version": "wenshu.ship_gate.v1.0",
            "status": "SHIP-GATE-PASSED",
            "verdict": "SHIP-GATE-PASSED",
            "passed": True,
            "unsafe_draft": False,
            "critical_count": 0,
            "high_count": 0,
            "created_at_utc": "2099-01-01T00:00:00Z",
        }
        sg_p12_obj["report_sha256"] = evidence_pack.canonical_payload_sha256(sg_p12_obj, "report_sha256")
        sg_p12.write_text(json.dumps(sg_p12_obj), encoding="utf-8")
        r_ok2 = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle2),
            "--repo-root", str(proj2),
            "--template", str(tmpl2),
            "--emit-release-seal", str(seal2),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": sealer_cid},
            clear_env=("ANTIGRAVITY_PARENT_CONVERSATION_ID",),
        )
        self.assertEqual(r_ok2.returncode, 0, r_ok2.stdout + r_ok2.stderr)
        self.assertTrue(seal2.exists())
        self.assertEqual(json.loads(seal2.read_text(encoding="utf-8"))["status"], "RELEASE-SEALED")

        # 3) Runtime env export with mismatched author_fp vs locked design card -> DESIGN_CARD_AUTHOR_FP_MISMATCH
        bundle2_mis = proj2 / "00_governance" / "evidence_bundle_mismatch.json"
        r_exp_mis = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj2),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--schema-version", "v2.0",
            "--output", str(bundle2_mis),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "different_author_999"},
            clear_env=("ANTIGRAVITY_PARENT_CONVERSATION_ID",),
        )
        self.assertEqual(r_exp_mis.returncode, 0, r_exp_mis.stdout + r_exp_mis.stderr)
        self.assertEqual(json.loads(bundle2_mis.read_text(encoding="utf-8"))["producer"]["author_fp_source"], "runtime_env")
        seal_mis = proj2 / "00_governance" / "seal_mis.json"
        r_mis = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle2_mis),
            "--repo-root", str(proj2),
            "--template", str(tmpl2),
            "--emit-release-seal", str(seal_mis),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": sealer_cid},
            clear_env=("ANTIGRAVITY_PARENT_CONVERSATION_ID",),
        )
        self.assertEqual(r_mis.returncode, 1)
        self.assertIn("DESIGN_CARD_AUTHOR_FP_MISMATCH", {d["rule"] for d in json.loads(r_mis.stdout)["defects"]})
        self.assertFalse(seal_mis.exists())

    # -----------------------------------------------------------------------
    # P12-8: HPC Remote Raw Attestation in freeze --mode verify
    # -----------------------------------------------------------------------
    def test_p12_08_hpc_remote_raw_attestation_freeze_verify(self) -> None:
        proj = self.root / "proj_hpc_freeze"
        self._run_cli("init", "--project-dir", str(proj), "--project-name", "HpcFreeze", "--unit-of-inference", "patient")
        raw_dir = proj / "00_raw_readonly"
        pipe_dir = proj / "02_pipeline" / "pipeline"
        res_dir = proj / "results"
        raw_dir.mkdir(parents=True, exist_ok=True)
        pipe_dir.mkdir(parents=True, exist_ok=True)
        res_dir.mkdir(parents=True, exist_ok=True)

        raw_f = raw_dir / "cohort_raw.tsv"
        raw_f.write_text("id\tval\nP1\t10\n", encoding="utf-8")
        pipe_f = pipe_dir / "01_step.py"
        pipe_f.write_text("# UNIT_OF_INFERENCE: patient\nx = 1\n", encoding="utf-8")
        res_f = res_dir / "summary.tsv"
        res_f.write_text("metric\tval\neff\t1.2\n", encoding="utf-8")

        manifest = proj / "00_governance" / "FROZEN_MANIFEST.tsv"
        r_cr = self._run_cli(
            "freeze", "--mode", "create",
            "--manifest", str(manifest),
            "--root", str(proj),
            "--paths", str(raw_f), str(pipe_f), str(res_f),
        )
        self.assertEqual(r_cr.returncode, 0, r_cr.stderr)

        # Simulate HPC verification producing valid remote attestation JSON (with manifest_sha256)
        hpc_att = proj / "00_governance" / "hpc_freeze_verify.json"
        r_hpc = self._run_cli(
            "freeze", "--mode", "verify",
            "--manifest", str(manifest),
            "--root", str(proj),
            "--output", str(hpc_att),
        )
        self.assertEqual(r_hpc.returncode, 0, r_hpc.stdout)
        hpc_obj = json.loads(hpc_att.read_text(encoding="utf-8"))
        self.assertEqual(hpc_obj["status"], "PROVENANCE-INTACT")
        self.assertEqual(len(hpc_obj["manifest_sha256"]), 64)

        # Delete raw file locally to emulate workstation without HPC raw storage
        raw_f.unlink()

        # 1) Default verify without attestation -> PROVENANCE-BROKEN
        r_no_att = self._run_cli("freeze", "--mode", "verify", "--manifest", str(manifest), "--root", str(proj))
        self.assertEqual(r_no_att.returncode, 1)
        rep_no_att = json.loads(r_no_att.stdout)
        self.assertEqual(rep_no_att["status"], "PROVENANCE-BROKEN")
        self.assertEqual(rep_no_att["missing"], ["00_raw_readonly/cohort_raw.tsv"])

        # 2) Valid remote raw attestation -> PROVENANCE-INTACT + remote_attested_raw_files
        r_with_att = self._run_cli(
            "freeze", "--mode", "verify",
            "--manifest", str(manifest),
            "--root", str(proj),
            "--remote-raw-attestation", str(hpc_att),
        )
        self.assertEqual(r_with_att.returncode, 0, r_with_att.stdout)
        rep_with_att = json.loads(r_with_att.stdout)
        self.assertEqual(rep_with_att["status"], "PROVENANCE-INTACT")
        self.assertEqual(rep_with_att["missing"], [])
        self.assertEqual(rep_with_att["remote_attested_raw_files"], ["00_raw_readonly/cohort_raw.tsv"])

        # 3) Tampered attestation (bad manifest_sha256) -> PROVENANCE-BROKEN + INVALID_REMOTE_RAW_ATTESTATION
        bad_att = proj / "00_governance" / "bad_att.json"
        bad_obj = dict(hpc_obj, manifest_sha256="0" * 64)
        bad_att.write_text(json.dumps(bad_obj), encoding="utf-8")
        r_bad_att = self._run_cli(
            "freeze", "--mode", "verify",
            "--manifest", str(manifest),
            "--root", str(proj),
            "--remote-raw-attestation", str(bad_att),
        )
        self.assertEqual(r_bad_att.returncode, 1)
        rep_bad_att = json.loads(r_bad_att.stdout)
        self.assertEqual(rep_bad_att["status"], "PROVENANCE-BROKEN")
        self.assertIn("INVALID_REMOTE_RAW_ATTESTATION", {f["rule"] for f in rep_bad_att["findings"]})

        # 4) Missing non-raw file (results/summary.tsv) MUST NEVER be exempted by remote attestation
        res_f.unlink()
        r_miss_res = self._run_cli(
            "freeze", "--mode", "verify",
            "--manifest", str(manifest),
            "--root", str(proj),
            "--remote-raw-attestation", str(hpc_att),
        )
        self.assertEqual(r_miss_res.returncode, 1)
        rep_miss_res = json.loads(r_miss_res.stdout)
        self.assertEqual(rep_miss_res["status"], "PROVENANCE-BROKEN")
        self.assertEqual(rep_miss_res["missing"], ["results/summary.tsv"])
        self.assertEqual(rep_miss_res["remote_attested_raw_files"], ["00_raw_readonly/cohort_raw.tsv"])

    # -----------------------------------------------------------------------
    # P12-9(a): SINGLE_SEED_SUBSAMPLING_VARIANCE
    # -----------------------------------------------------------------------
    def test_p12_09a_single_seed_subsampling_variance(self) -> None:
        bad_dir = self.root / "bad_subsample"
        bad_dir.mkdir()
        (bad_dir / "bad_choice.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import numpy as np\n"
            "from scipy.stats import spearmanr\n"
            "def run_test(df):\n"
            "    rng = np.random.default_rng(42)\n"
            "    idx = rng.choice(len(df), size=100, replace=False)\n"
            "    sub = df.iloc[idx]\n"
            "    return spearmanr(sub['a'], sub['b'])\n",
            encoding="utf-8",
        )
        (bad_dir / "bad_sample_gsea.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import gseapy as gp\n"
            "def run_gsea(df, gene_sets):\n"
            "    sub = df.sample(n=500, random_state=7)\n"
            "    return gp.prerank(rnk=sub, gene_sets=gene_sets)\n",
            encoding="utf-8",
        )
        (bad_dir / "bad_tiny_seeds.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "from scipy.stats import mannwhitneyu\n"
            "def run_small_loop(df):\n"
            "    out = []\n"
            "    for s in [1, 2, 3]:\n"
            "        sub = df.sample(frac=0.5, random_state=s)\n"
            "        out.append(mannwhitneyu(sub['a'], sub['b']))\n"
            "    return out\n",
            encoding="utf-8",
        )
        r_bad = self._run_cli("audit-code", "--target-dir", str(bad_dir), "--strict")
        rep_bad = json.loads(r_bad.stdout)
        ss_hits = [f for f in rep_bad["findings"] if f["rule"] == "SINGLE_SEED_SUBSAMPLING_VARIANCE"]
        self.assertEqual(len(ss_hits), 3, ss_hits)
        self.assertTrue(all(h["severity"] == "HIGH" for h in ss_hits))

        # Clean controls: B>=50 multi-seed loop, replace=True bootstrap, plotting-only subsample, verified tag
        good_dir = self.root / "good_subsample"
        good_dir.mkdir()
        (good_dir / "clean_multiseed.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import numpy as np\n"
            "from scipy.stats import spearmanr\n"
            "def run_multiseed(df, n_boot=100):\n"
            "    rhos = []\n"
            "    for b in range(100):\n"
            "        sub = df.sample(n=200, random_state=b)\n"
            "        rhos.append(spearmanr(sub['a'], sub['b'])[0])\n"
            "    for b in range(n_boot):\n"
            "        idx = np.random.default_rng(b).choice(len(df), size=200, replace=False)\n"
            "        rhos.append(spearmanr(df.iloc[idx]['a'], df.iloc[idx]['b'])[0])\n"
            "    boot = df.sample(frac=1.0, replace=True, random_state=0)\n"
            "    return rhos, spearmanr(boot['a'], boot['b'])\n",
            encoding="utf-8",
        )
        (good_dir / "clean_plot_subsample.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "import numpy as np\n"
            "import matplotlib.pyplot as plt\n"
            "from scipy.stats import spearmanr\n"
            "def analyze_and_plot(df):\n"
            "    r, p = spearmanr(df['a'], df['b'])\n"
            "    fig, ax = plt.subplots()\n"
            "    if len(df) > 500:\n"
            "        take = df.sample(n=500, random_state=42)\n"
            "        ax.scatter(take['a'], take['b'])\n"
            "    return r, p, fig\n",
            encoding="utf-8",
        )
        (good_dir / "clean_annotated.py").write_text(
            "# UNIT_OF_INFERENCE: patient\n"
            "# MULTI_SEED_SENSITIVITY_VERIFIED: 200-seed sweep confirmed IQR < 0.01\n"
            "from scipy.stats import spearmanr\n"
            "def run_once(df):\n"
            "    sub = df.sample(n=500, random_state=42)\n"
            "    return spearmanr(sub['a'], sub['b'])\n",
            encoding="utf-8",
        )
        r_good = self._run_cli("audit-code", "--target-dir", str(good_dir), "--strict")
        self.assertEqual(r_good.returncode, 0, r_good.stdout)
        rep_good = json.loads(r_good.stdout)
        self.assertEqual(rep_good["status"], "STATIC-CLEAN")
        self.assertEqual(rep_good["critical_count"], 0)
        self.assertEqual(rep_good["high_count"], 0)

    # -----------------------------------------------------------------------
    # P12-9(b): PREMATURE_DEFECT_TICKET_CLOSURE
    # -----------------------------------------------------------------------
    def test_p12_09b_premature_defect_ticket_closure(self) -> None:
        proj, tmpl = self._init_minimal_bundle_project("p12_premature_tickets")
        bundle = proj / "00_governance" / "evidence_bundle.json"
        r_exp = self._run_cli(
            "export-evidence-pack",
            "--project-dir", str(proj),
            "--allowed-claim-scope", "ASSOCIATIVE",
            "--schema-version", "v2.0",
            "--output", str(bundle),
            env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "author_tkt_001"},
        )
        self.assertEqual(r_exp.returncode, 0, r_exp.stdout + r_exp.stderr)

        verdict_p = proj / "00_governance" / "final_logic_verdict.json"
        verdict_p.write_text(
            json.dumps(
                {
                    "logic_audit_session_fp": evidence_pack.session_fp("logic_fresh_999"),
                    "status": "ADMISSIBLE",
                }
            ),
            encoding="utf-8",
        )
        verdict_ts = 1_760_000_000.0
        os.utime(verdict_p, (verdict_ts, verdict_ts))
        early_iso = dt.datetime.fromtimestamp(verdict_ts - 600.0, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        after_iso = dt.datetime.fromtimestamp(verdict_ts + 120.0, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        # 1) Positive: latest-round ticket closed_at BEFORE verdict_mtime -> PREMATURE_DEFECT_TICKET_CLOSURE (HIGH)
        tkt_tsv = proj / "00_governance" / "DEFECT_TICKETS.tsv"
        tkt_tsv.write_text(
            "ticket_id\tround\tstatus\tclosed_at\n"
            f"TKT-001\t1\tCLOSED\t{early_iso}\n"
            f"TKT-002\t2\tRESOLVED\t{early_iso}\n",
            encoding="utf-8",
        )
        r_prem = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle),
            "--repo-root", str(proj),
            "--template", str(tmpl),
            "--logic-audit-verdict", str(verdict_p),
        )
        self.assertEqual(r_prem.returncode, 1)
        rep_prem = json.loads(r_prem.stdout)
        prem_hits = [d for d in rep_prem["defects"] if d["rule"] == "PREMATURE_DEFECT_TICKET_CLOSURE"]
        self.assertEqual(len(prem_hits), 1, rep_prem["defects"])
        self.assertEqual(prem_hits[0]["severity"], "HIGH")

        # 2) Positive (mtime fallback when no timestamp column): TSV mtime earlier than verdict_mtime -> caught
        tkt_tsv.write_text("ticket_id\tstatus\nTKT-003\tCLOSED\n", encoding="utf-8")
        os.utime(tkt_tsv, (verdict_ts - 300.0, verdict_ts - 300.0))
        r_prem_mt = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle),
            "--repo-root", str(proj),
            "--template", str(tmpl),
            "--logic-audit-verdict", str(verdict_p),
        )
        self.assertEqual(r_prem_mt.returncode, 1)
        self.assertIn("PREMATURE_DEFECT_TICKET_CLOSURE", {d["rule"] for d in json.loads(r_prem_mt.stdout)["defects"]})

        # 3) Clean control: latest-round ticket closed_at AFTER verdict_mtime -> EVIDENCE-BOUND
        tkt_tsv.write_text(
            "ticket_id\tround\tstatus\tclosed_at\n"
            f"TKT-001\t1\tCLOSED\t{early_iso}\n"
            f"TKT-002\t2\tCLOSED\t{after_iso}\n",
            encoding="utf-8",
        )
        r_ok = self._run_cli(
            "verify-evidence-binding",
            "--bundle", str(bundle),
            "--repo-root", str(proj),
            "--template", str(tmpl),
            "--logic-audit-verdict", str(verdict_p),
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout)
        self.assertEqual(json.loads(r_ok.stdout)["status"], "EVIDENCE-BOUND")

    # -----------------------------------------------------------------------
    # Structural Invariants (v2.1.1, 26 subcommands, AGENTS.md < 5120, Rule 1)
    # -----------------------------------------------------------------------
    def test_p12_10_structural_invariants_v211(self) -> None:
        parser = gewu_cli.build_parser()
        sub_actions = [a for a in parser._actions if getattr(a, "choices", None) is not None]
        self.assertEqual(len(sub_actions[0].choices), 28)
        self.assertLess((REPO_ROOT / "rules" / "AGENTS.md").stat().st_size, 5120)
        self.assertEqual(json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"], "3.2.2")
        self.assertIn('version = "3.2.2"', (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn('__version__ = "3.2.2"', (REPO_ROOT / "src" / "gewu" / "__init__.py").read_text(encoding="utf-8"))
        self.assertIn("version: 3.2.2", (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8"))
        self.assertFalse(any("kernel" in d.lower() for d in gewu_cli._P11_AUDIT_SKIP_DIR_NAMES))

        src_cli = (SCRIPTS_DIR / "gewu_cli.py").read_text(encoding="utf-8")
        at_idx = src_cli.index("def cmd_audit_tables(")
        zv_idx = src_cli.index("ZERO_VARIANCE_METRIC", at_idx)
        r2_idx = src_cli.index("DUPLICATE_SENSITIVITY_COLUMN", at_idx)
        self.assertLess(zv_idx, r2_idx)


if __name__ == "__main__":
    unittest.main()
