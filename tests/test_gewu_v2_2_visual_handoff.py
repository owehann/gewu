"""Tests for Gewu v3.2.0 visual_intent_hints[] handoff to Danqing & Wenshu."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "gewu_cli.py"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import evidence_pack
from gewu import __version__


def test_gewu_version_2_2_0() -> None:
    assert __version__ == "3.3.1"


def test_validate_visual_intent_hints_infers_recipe_and_blocks_jargon() -> None:
    clean_raw = [
        {"claim_id": "C01", "stat_type": "continuous_survival", "unit_of_inference": "patient"},
        {"claim_id": "C02", "stat_type": "multivariate_clinical_cox", "visual_mode": "ppt"},
        {"claim_id": "C03", "stat_type": "two_arm_opposing"},
    ]
    norm, defects = evidence_pack._validate_visual_intent_hints(clean_raw)
    assert defects == []
    assert norm is not None
    assert norm[0]["recommended_recipe_id"] == "continuous_spline_hazard"
    assert norm[0]["cutpoint_policy"] == "cutpoint_free_continuous"
    assert norm[1]["recommended_recipe_id"] == "multivariate_forest_ablation"
    assert norm[2]["recommended_recipe_id"] == "butterfly_mirrored_bar"

    bad_raw = [
        {"claim_id": "C04", "stat_type": "group_distribution", "note": "Kill-Shot Prosecutor passed"}
    ]
    _, bad_defects = evidence_pack._validate_visual_intent_hints(bad_raw)
    assert any(d["rule"] == "PUBLIC_INTERNAL_JARGON_LEAK" for d in bad_defects)


def test_export_evidence_pack_with_visual_intent_hints(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    gov = proj / "00_governance"
    res = proj / "results"
    gov.mkdir(parents=True)
    res.mkdir(parents=True)

    tbl = res / "survival.tsv"
    tbl.write_text("metric\tvalue\tpval\nHR_cont\t0.31\t0.004\n", encoding="utf-8")
    ledger = gov / "CLAIMS_LEDGER.tsv"
    ledger.write_text(
        "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tdescription\n"
        "C01\tresults/survival.tsv\tmetric == 'HR_cont'\tvalue\tvalue\t0.31\t0.01\tpatient\tContinuous hazard ratio\n",
        encoding="utf-8",
    )
    hints_p = gov / "visual_hints.json"
    hints_p.write_text(
        json.dumps([{"claim_id": "C01", "stat_type": "continuous_survival", "visual_mode": "paper"}]),
        encoding="utf-8",
    )
    bundle_p = gov / "evidence_bundle.json"

    p = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "export-evidence-pack",
            "--project-dir",
            str(proj),
            "--ledger",
            str(ledger),
            "--allowed-claim-scope",
            "ASSOCIATIVE",
            "--visual-intent-json",
            str(hints_p),
            "--output",
            str(bundle_p),
        ],
        capture_output=True,
        text=True,
    )
    assert p.returncode == 0, p.stderr + p.stdout
    bundle = json.loads(bundle_p.read_text(encoding="utf-8"))
    assert bundle["visual_intent_hints"][0]["recommended_recipe_id"] == "continuous_spline_hazard"
    assert (
        evidence_pack.canonical_payload_sha256(bundle, "bundle_sha256")
        == bundle["bundle_sha256"]
    )


def test_gewu_r2_deterministic_gates_kill_leakage_pseudorep_cutpoint_and_soc(tmp_path: Path) -> None:
    import gewu_cli

    # 1. Pre-CV scaler leakage
    p_leak = tmp_path / "cv_leak.py"
    p_leak.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "from sklearn.preprocessing import StandardScaler\n"
        "from sklearn.model_selection import GroupKFold\n"
        "def run(X, y, g):\n"
        "    Xs = StandardScaler().fit_transform(X)\n"
        "    for tr, te in GroupKFold(5).split(Xs, y, g):\n"
        "        pass\n",
        encoding="utf-8",
    )
    f_leak = gewu_cli._scan_python_ast(p_leak, p_leak.read_text(encoding="utf-8"), strict=True)
    assert any(f["rule"] == "PRE_CV_TRANSFORMER_LEAKAGE" for f in f_leak)

    # 2. Unaggregated cell-level test under patient unit
    p_cell = tmp_path / "cell_rep.py"
    p_cell.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "from scipy.stats import mannwhitneyu\n"
        "def run(cell_df):\n"
        "    return mannwhitneyu(cell_df['a'], cell_df['b'])\n",
        encoding="utf-8",
    )
    f_cell = gewu_cli._scan_python_ast(p_cell, p_cell.read_text(encoding="utf-8"), strict=True)
    assert any(f["rule"] == "UNAGGREGATED_CELL_LEVEL_TEST_UNDER_PATIENT_UNIT" for f in f_cell)

    # 3. Multi-quantile cutpoint drift on same column
    p_cut = tmp_path / "cutpoint.py"
    p_cut.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "def run(df):\n"
        "    a = df['score'].quantile(0.75)\n"
        "    b = df['score'].quantile(0.667)\n"
        "    return a, b\n",
        encoding="utf-8",
    )
    f_cut = gewu_cli._scan_python_ast(p_cut, p_cut.read_text(encoding="utf-8"), strict=True)
    assert any(f["rule"] == "MULTI_QUANTILE_CUTPOINT_DRIFT" for f in f_cut)

    # 4. Missing SOC covariates
    p_soc = tmp_path / "soc.py"
    p_soc.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "# ALBI NOT_COLLECTED_IN_COHORT_METADATA\n"
        "def run_cox():\n"
        "    return {'hr': 0.31}\n",
        encoding="utf-8",
    )
    f_soc = gewu_cli._scan_python_ast(p_soc, p_soc.read_text(encoding="utf-8"), strict=True)
    assert any(f["rule"] == "MISSING_CLINICAL_SOC_COVARIATES" for f in f_soc)

