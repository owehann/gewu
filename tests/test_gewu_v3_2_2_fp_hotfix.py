"""Bidirectional regression tests for Gewu v3.2.2 false-positive hotfixes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
GEWU_CLI = SCRIPTS_DIR / "gewu_cli.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bio_oracles  # noqa: E402
from gewu import __version__  # noqa: E402


def _run_cli(args: list[str]) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(GEWU_CLI), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, payload


def test_v3_2_2_version_sync() -> None:
    assert __version__ == "3.3.0"
    assert json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"] == "3.3.0"


def test_v3_2_2_skip_retired_archive_dirs_but_keep_active_dirs(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    (proj / "00_governance").mkdir(parents=True)
    (proj / "00_governance" / "DAY0_CONTRACT.md").write_text("# Contract\n", encoding="utf-8")

    # Retired archive code & tables that must be skipped
    arch_code = proj / "99_archive_superseded" / "old_pipeline"
    arch_code.mkdir(parents=True)
    (arch_code / "legacy_intake.py").write_text(
        "import pandas as pd\ndf = pd.read_excel('clinical_cohort.xlsx')\n",
        encoding="utf-8",
    )
    arch_sub = proj / "05_trackB_cns_pipeline" / "results" / "archive_B7_01a_exploratory"
    arch_sub.mkdir(parents=True)
    (arch_sub / "B7_01a_subcluster_profiles.tsv").write_text(
        "Population\tMedian_Cells_Per_Well\nSub_A\t1.0\nSub_B\t2.0\n",
        encoding="utf-8",
    )
    arch_claims = proj / "00_governance" / "archive_claims"
    arch_claims.mkdir(parents=True)
    (arch_claims / "old_table.tsv").write_text("Metric\tP_Value\nM1\t0.01\nM2\t0.02\n", encoding="utf-8")

    # Active pipeline & results that MUST still be scanned
    act_code = proj / "05_trackB_cns_pipeline" / "pipeline" / "v7_ecosystem"
    act_code.mkdir(parents=True)
    (act_code / "active_clean.py").write_text(
        "# UNIT_OF_INFERENCE: patient\nx = 1 + 1\n",
        encoding="utf-8",
    )
    act_res = proj / "05_trackB_cns_pipeline" / "results" / "v7_ecosystem"
    act_res.mkdir(parents=True)
    (act_res / "active_primary_sparse.tsv").write_text(
        "Eco_Fine_State\tMedian_Cells_Per_Well\tEvaluable_Status\n"
        "Rare_Primary_State\t1.5\tEVALUABLE_PRIMARY\n",
        encoding="utf-8",
    )

    # 1. audit-code --with-bio-oracles skips 99_archive_superseded/
    rc_code, rep_code = _run_cli(
        ["audit-code", "--target-dir", str(proj), "--strict", "--with-bio-oracles"]
    )
    assert rc_code == 0, rep_code
    assert not any("99_archive_superseded" in str(f.get("file", "")) for f in rep_code.get("findings", []))

    # 2. audit-tables --with-bio-oracles skips archive_B7_01a_exploratory/ but catches active v7_ecosystem/
    rc_tbl, rep_tbl = _run_cli(
        [
            "audit-tables",
            "--results-dir",
            str(proj / "05_trackB_cns_pipeline" / "results"),
            "--with-bio-oracles",
            "--project-dir",
            str(proj),
        ]
    )
    assert rc_tbl != 0
    tbl_findings = rep_tbl.get("findings", [])
    assert not any(
        "archive_B7_01a_exploratory" in str(f.get("table", "") or f.get("file", ""))
        for f in tbl_findings
    )
    assert any(
        f.get("rule") == "UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY"
        and "active_primary_sparse.tsv" in str(f.get("file", "") or f.get("table", ""))
        for f in tbl_findings
    )


def test_v3_2_2_uniform_sparsity_respects_declared_sparse_residual_filtered_status(tmp_path: Path) -> None:
    res_dir = tmp_path / "results"
    res_dir.mkdir()

    # Clean table: all sparse rows explicitly labeled SPARSE_NOT_EVALUABLE_PRIMARY / RESIDUAL* / FILTERED*
    (res_dir / "clean_harmonization_audit.tsv").write_text(
        "Eco_Fine_State\tN_Cells\tMedian_Cells_Per_Well\tEvaluable_Status\tQC_Status\n"
        "B_Naive_Resting\t12666\t121\tEVALUABLE_PRIMARY\tPASS\n"
        "B_Transitional_T2\t1140\t1.5\tSPARSE_NOT_EVALUABLE_PRIMARY\tPASS\n"
        "B_ISG_IFN\t516\t2.0\tSPARSE_NOT_EVALUABLE\tPASS\n"
        "Residual_Sub\t90\t1.0\tEVALUABLE_PRIMARY\tRESIDUAL_EXCLUDED\n"
        "Filtered_Sub\t45\t0.5\tEVALUABLE_PRIMARY\tFILTERED_LOW_UMI\n",
        encoding="utf-8",
    )
    rep_clean = bio_oracles.audit_bio_tables(res_dir)
    sp_clean = [d for d in rep_clean["defects"] if d["rule"] == "UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY"]
    assert sp_clean == [], sp_clean

    # Violation table: median < 5 with EVALUABLE_PRIMARY OR missing status MUST still fire CRITICAL
    (res_dir / "bad_unmarked_sparse.tsv").write_text(
        "Eco_Fine_State\tN_Cells\tMedian_Cells_Per_Well\tEvaluable_Status\n"
        "B_Rare_Unmarked\t120\t2.0\tEVALUABLE_PRIMARY\n",
        encoding="utf-8",
    )
    (res_dir / "bad_no_status_sparse.tsv").write_text(
        "Population\tMedian_Cells_Per_Well\n"
        "NK_Rare_NoStatus\t1.5\n",
        encoding="utf-8",
    )
    rep_bad = bio_oracles.audit_bio_tables(res_dir)
    sp_bad = [d for d in rep_bad["defects"] if d["rule"] == "UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY"]
    bad_pops = {d["population"] for d in sp_bad}
    assert "B_Rare_Unmarked" in bad_pops
    assert "NK_Rare_NoStatus" in bad_pops
    assert all(d["severity"] == "CRITICAL" for d in sp_bad)


def test_v3_2_2_low_stratum_cell_collapse_excludes_non_cell_counters_only(tmp_path: Path) -> None:
    res_dir = tmp_path / "results"
    res_dir.mkdir()

    # Non-cell-population counter tables MUST NOT trigger LOW_STRATUM_CELL_COLLAPSE or UNIFORM_SPARSITY
    (res_dir / "B6_07_physical_doublet_purge_audit.tsv").write_text(
        "sample\tn_cells_in_B6_06\tn_purged_phys_cross_doublet\tn_purged_poisson_scgate\tn_cells_retained\n"
        "S1\t9333\t94\t2\t9239\n"
        "S2\t11428\t121\t3\t11307\n"
        "S3\t8500\t88\t1\t8412\n"
        "S4\t7900\t75\t4\t7825\n"
        "S5\t10200\t105\t0\t10095\n",
        encoding="utf-8",
    )
    (res_dir / "EXT_spatial_patient_summary.tsv").write_text(
        "Patient_ID\tN_Spots\tN_Islands\tN_Slides\tN_Samples\tN_Patients\tN_Cohorts\n"
        "P1\t3006\t2\t1\t2\t1\t1\n"
        "P2\t2766\t1\t1\t2\t1\t1\n"
        "P3\t2410\t3\t1\t2\t1\t1\n"
        "P4\t2890\t2\t1\t2\t1\t1\n"
        "P5\t3120\t4\t1\t2\t1\t1\n",
        encoding="utf-8",
    )
    rep_clean = bio_oracles.audit_bio_tables(res_dir)
    bad_rules = {
        d["rule"]
        for d in rep_clean["defects"]
        if d["rule"] in {"LOW_STRATUM_CELL_COLLAPSE", "UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY"}
    }
    assert bad_rules == set(), rep_clean["defects"]

    # Genuine collapsed cell-population count column MUST still fire CRITICAL
    (res_dir / "cd8_partition_well_counts.tsv").write_text(
        "sample\tN_Effector_GZMB\tN_Tisg_Tex\n"
        "S1\t1520\t2\n"
        "S2\t1610\t1\n"
        "S3\t1480\t0\n"
        "S4\t1550\t3\n"
        "S5\t1590\t2\n",
        encoding="utf-8",
    )
    rep_hit = bio_oracles.audit_bio_tables(res_dir)
    hit_cols = {
        (d["rule"], d.get("column"))
        for d in rep_hit["defects"]
        if d["rule"] in {"LOW_STRATUM_CELL_COLLAPSE", "UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY"}
    }
    assert ("LOW_STRATUM_CELL_COLLAPSE", "N_Tisg_Tex") in hit_cols
    assert ("UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY", "N_Tisg_Tex") in hit_cols
