"""Bidirectional TDD regression tests for Gewu v3.3.1 active-scope fixes and scientific oracles."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
GEWU_CLI = SCRIPTS_DIR / "gewu_cli.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bio_oracles  # noqa: E402
import forensics_ext  # noqa: E402
import r_forensics  # noqa: E402


def _run_cli(*args: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(GEWU_CLI), *args],
        capture_output=True,
        text=True,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"raw": proc.stdout, "stderr": proc.stderr}
    return proc.returncode, payload


def _make_xlsx(path: Path, comments: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
        if comments:
            body = "".join(f"<comment><text><t>{c}</t></text></comment>" for c in comments)
            zf.writestr("xl/comments1.xml", f"<comments><commentList>{body}</commentList></comments>")


def test_v3_3_1_version_and_agents_budget():
    from gewu import __version__

    assert __version__ == "3.3.1"
    assert json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"] == "3.3.1"
    agents_size = (REPO_ROOT / "rules" / "AGENTS.md").stat().st_size
    assert agents_size <= 3500, f"gewu AGENTS.md is {agents_size} B (>3500 B)"


def test_bug1_audit_code_active_scope_skips_legacy_lock_and_audits_active_lock(tmp_path: Path):
    proj = tmp_path / "proj_lock"
    gov = proj / "00_governance"
    active_dir = proj / "pipeline_v15"
    gov.mkdir(parents=True)
    active_dir.mkdir(parents=True)

    # Clean active script
    (active_dir / "run_v15.py").write_text("# UNIT_OF_INFERENCE: patient\nx = 1 + 1\n", encoding="utf-8")

    # Archived broken V14 lock (landmark_p = 0.25 > 0.05)
    v14_lock = gov / "V14_ASSAY_LOCK_MODEL.json"
    v14_lock.write_text(json.dumps({"lock_id": "V14", "formula": "x + y", "landmark_p": 0.25}), encoding="utf-8")
    v14_sha = hashlib.sha256(v14_lock.read_bytes()).hexdigest()

    # Clean active V15 lock
    v15_lock = gov / "V15_ASSAY_LOCK_MODEL.json"
    v15_lock.write_text(
        json.dumps(
            {
                "lock_id": "V15",
                "formula": "ISG9_z - B_z",
                "landmark_p": 0.008,
                "housekeeping_genes": ["RPLP0", "HPRT1", "ACTB"],
            }
        ),
        encoding="utf-8",
    )

    scope_cfg = gov / "active_scope.json"
    scope_cfg.write_text(
        json.dumps(
            {
                "active_scope": {"code_dirs": ["pipeline_v15"], "assay_lock": "00_governance/V15_ASSAY_LOCK_MODEL.json"},
                "immutable_legacy_archives": [{"path": "00_governance/V14_ASSAY_LOCK_MODEL.json", "sha256": v14_sha}],
            }
        ),
        encoding="utf-8",
    )

    # Without --active-scope-config: V14 broken lock triggers CRITICAL
    rc_no, rep_no = _run_cli("audit-code", "--target-dir", str(active_dir), "--strict", "--with-bio-oracles", "--allow-partial-scope")
    assert rc_no != 0
    assert any(f["rule"] == "LOCKED_FORMULA_PARITY_OR_COLLAPSE" and "V14_ASSAY_LOCK_MODEL.json" in f.get("file", "") for f in rep_no["findings"])

    # With --active-scope-config: V14 legacy lock is skipped cleanly -> PASS
    rc_ok, rep_ok = _run_cli(
        "audit-code", "--target-dir", str(active_dir), "--strict", "--with-bio-oracles",
        "--allow-partial-scope", "--active-scope-config", str(scope_cfg),
    )
    assert rc_ok == 0, rep_ok
    assert rep_ok["critical_count"] == 0

    # Active V15 lock regression MUST still be caught fail-closed
    v15_lock.write_text(
        json.dumps({"lock_id": "V15", "formula": "ISG9_z", "landmark_p": 0.32}),
        encoding="utf-8",
    )
    rc_bad_v15, rep_bad_v15 = _run_cli(
        "audit-code", "--target-dir", str(active_dir), "--strict", "--with-bio-oracles",
        "--allow-partial-scope", "--active-scope-config", str(scope_cfg),
    )
    assert rc_bad_v15 != 0
    assert any(f["rule"] == "LOCKED_FORMULA_PARITY_OR_COLLAPSE" and "V15_ASSAY_LOCK_MODEL.json" in f.get("file", "") for f in rep_bad_v15["findings"])

    # Restore V15, tamper V14 SHA -> MUST trigger LEGACY_ARCHIVE_TAMPERED and NOT exempt V14
    v15_lock.write_text(json.dumps({"lock_id": "V15", "formula": "ISG9_z", "landmark_p": 0.008}), encoding="utf-8")
    v14_lock.write_text(json.dumps({"lock_id": "V14_TAMPERED", "formula": "x", "landmark_p": 0.25}), encoding="utf-8")
    rc_tamp, rep_tamp = _run_cli(
        "audit-code", "--target-dir", str(active_dir), "--strict", "--with-bio-oracles",
        "--allow-partial-scope", "--active-scope-config", str(scope_cfg),
    )
    assert rc_tamp != 0
    assert any(f["rule"] == "LEGACY_ARCHIVE_TAMPERED" for f in rep_tamp["findings"])


def test_bug2_audit_tables_active_scope_and_workbook_scoped_excel_comments(tmp_path: Path):
    proj = tmp_path / "proj_excel"
    gov = proj / "00_governance"
    raw_dir = proj / "raw"
    res_dir = proj / "results_v15"
    legacy_code = proj / "pipeline_v10"
    active_code = proj / "pipeline_v15"
    for d in (gov, raw_dir, res_dir, legacy_code, active_code):
        d.mkdir(parents=True)

    # Workbook A has clinical comments; Workbook B has 0 comments
    _make_xlsx(raw_dir / "clinical_master_A.xlsx", comments=["P22 relapsed 2025-03-01; salvaged"])
    _make_xlsx(raw_dir / "panel_annotation_B.xlsx", comments=None)

    # Legacy v10 script bare-reads Workbook A (archived)
    leg_script = legacy_code / "v10_old_intake.py"
    leg_script.write_text("import pandas as pd\ndf = pd.read_excel('raw/clinical_master_A.xlsx')\n", encoding="utf-8")
    leg_sha = hashlib.sha256(leg_script.read_bytes()).hexdigest()

    # Active v15 script cleanly parses XML comments on Workbook A; another active script reads 0-comment Workbook B
    (active_code / "v15_intake_A.py").write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "import zipfile, pandas as pd\n"
        "with zipfile.ZipFile('raw/clinical_master_A.xlsx') as zf:\n"
        "    _ = [m for m in zf.namelist() if 'comments' in m]\n"
        "df = pd.read_excel('raw/clinical_master_A.xlsx')\n",
        encoding="utf-8",
    )
    (active_code / "v15_read_B.py").write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "import pandas as pd\n"
        "df = pd.read_excel('raw/panel_annotation_B.xlsx')\n",
        encoding="utf-8",
    )
    (res_dir / "clean_stats.tsv").write_text("Feature\tP_Value\tBH_FDR\nISG9\t0.002\t0.006\nCD8\t0.04\t0.06\n", encoding="utf-8")

    scope_cfg = gov / "active_scope.json"
    scope_cfg.write_text(
        json.dumps(
            {
                "active_scope": {"code_dirs": ["pipeline_v15"], "results_dirs": ["results_v15"]},
                "immutable_legacy_archives": [{"path": "pipeline_v10/v10_old_intake.py", "sha256": leg_sha}],
            }
        ),
        encoding="utf-8",
    )

    # With --active-scope-config: legacy v10 script skipped & B-only script NOT blamed for A -> PASS
    rc_ok, rep_ok = _run_cli(
        "audit-tables", "--results-dir", str(res_dir), "--require-fdr", "--with-bio-oracles",
        "--project-dir", str(proj), "--active-scope-config", str(scope_cfg),
    )
    assert rc_ok == 0, rep_ok
    assert not any(f["rule"] == "UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS" for f in rep_ok["findings"])

    # Now add an active script that bare-reads Workbook A without XML comment parsing -> MUST block CRITICAL!
    (active_code / "v15_bad_reader_A.py").write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "import pandas as pd\n"
        "df = pd.read_excel('raw/clinical_master_A.xlsx')\n",
        encoding="utf-8",
    )
    rc_bad, rep_bad = _run_cli(
        "audit-tables", "--results-dir", str(res_dir), "--require-fdr", "--with-bio-oracles",
        "--project-dir", str(proj), "--active-scope-config", str(scope_cfg),
    )
    assert rc_bad != 0
    assert any(f["rule"] == "UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS" for f in rep_bad["findings"])


def test_power_mde_direction_contradiction_bidirectional(tmp_path: Path):
    bad_dir = tmp_path / "bad_pwr"
    bad_dir.mkdir()
    (bad_dir / "power_calc.tsv").write_text(
        "Arm\tN_Per_Arm\tTarget_g\tAchievable_Power\tMDE_At_80pct_Power\n"
        "PlanB_HighPwr_BadMDE\t24\t0.80\t0.85\t1.40\n"
        "PlanB_LowPwr_BadMDE\t10\t1.00\t0.45\t0.60\n",
        encoding="utf-8",
    )
    rc_b, rep_b = _run_cli("audit-tables", "--results-dir", str(bad_dir))
    assert rc_b != 0
    pwr_hits = [f for f in rep_b["findings"] if f["rule"] == "POWER_MDE_DIRECTION_CONTRADICTION"]
    assert len(pwr_hits) == 2

    good_dir = tmp_path / "good_pwr"
    good_dir.mkdir()
    (good_dir / "power_calc.tsv").write_text(
        "Arm\tN_Per_Arm\tTarget_g\tAchievable_Power\tMDE_At_80pct_Power\n"
        "PlanB_N26\t26\t0.85\t0.86\t0.79\n"
        "PlanB_N10\t10\t0.85\t0.44\t1.32\n"
        "PlanB_Border\t20\t0.90\t0.79\t0.91\n",
        encoding="utf-8",
    )
    rc_g, rep_g = _run_cli("audit-tables", "--results-dir", str(good_dir))
    assert rc_g == 0, rep_g
    assert not any(f["rule"] == "POWER_MDE_DIRECTION_CONTRADICTION" for f in rep_g["findings"])


def test_finegray_missing_cluster_id_bidirectional(tmp_path: Path):
    bad_r1 = tmp_path / "fg_no_cluster.R"
    bad_r1.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "fg <- survival::finegray(survival::Surv(EFS_Mo, CR_Stat) ~ ., data = df, etype = 'cancer', id = Patient_ID)\n"
        "fit <- survival::coxph(survival::Surv(fgstart, fgstop, fgstat) ~ ISG9_z, data = fg, weights = fgwt)\n",
        encoding="utf-8",
    )
    f1, _ = r_forensics.scan_r_file(bad_r1, bad_r1.read_text(encoding="utf-8"), r_parser="fallback")
    assert any(x["rule"] == "FINEGRAY_MISSING_CLUSTER_ID" and x["severity"] == "CRITICAL" for x in f1)

    bad_r2 = tmp_path / "fg_robust_only_no_cluster.R"
    bad_r2.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "fg <- survival::finegray(survival::Surv(EFS_Mo, CR_Stat) ~ ., data = df, etype = 'cancer')\n"
        "fit <- survival::coxph(survival::Surv(fgstart, fgstop, fgstat) ~ ISG9_z, data = fg, weight = fgwt, robust = TRUE)\n"
        "Robust_SE <- summary(fit)$coefficients[1, 'robust se']\n",
        encoding="utf-8",
    )
    f2, _ = r_forensics.scan_r_file(bad_r2, bad_r2.read_text(encoding="utf-8"), r_parser="fallback")
    assert any(x["rule"] == "FINEGRAY_MISSING_CLUSTER_ID" for x in f2)

    good_r1 = tmp_path / "fg_with_cluster.R"
    good_r1.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "fg <- survival::finegray(survival::Surv(EFS_Mo, CR_Stat) ~ ., data = df, etype = 'cancer', id = Patient_ID)\n"
        "fit <- survival::coxph(survival::Surv(fgstart, fgstop, fgstat) ~ ISG9_z, data = fg, weights = fgwt, cluster = Patient_ID)\n"
        "Robust_SE <- summary(fit)$coefficients[1, 'robust se']\n",
        encoding="utf-8",
    )
    g1, _ = r_forensics.scan_r_file(good_r1, good_r1.read_text(encoding="utf-8"), r_parser="fallback")
    assert not any(x["rule"] == "FINEGRAY_MISSING_CLUSTER_ID" for x in g1)

    good_r2 = tmp_path / "fg_with_formula_cluster.R"
    good_r2.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "fg <- survival::finegray(survival::Surv(EFS_Mo, CR_Stat) ~ ., data = df, etype = 'cancer', id = Patient_ID)\n"
        "fit <- survival::coxph(survival::Surv(fgstart, fgstop, fgstat) ~ ISG9_z + cluster(Patient_ID), data = fg, weights = fgwt)\n",
        encoding="utf-8",
    )
    g2, _ = r_forensics.scan_r_file(good_r2, good_r2.read_text(encoding="utf-8"), r_parser="fallback")
    assert not any(x["rule"] == "FINEGRAY_MISSING_CLUSTER_ID" for x in g2)


def test_ifn_inducible_hkg_on_isg_assay_bidirectional(tmp_path: Path):
    # 1. Bad JSON assay lock
    bad_json = tmp_path / "V15_ASSAY_LOCK_MODEL.json"
    bad_obj = {
        "target_genes": ["ISG15", "MX1", "IFIT1", "STAT1"],
        "housekeeping_genes": ["B2M", "ACTB", "GAPDH"],
    }
    hits_j = bio_oracles.audit_ifn_inducible_hkg_on_isg_assay(bad_json, bad_obj)
    assert any(h["rule"] == "IFN_INDUCIBLE_HKG_ON_ISG_ASSAY" and h["severity"] == "CRITICAL" for h in hits_j)

    # Good JSON assay lock (IFN-invariant HKGs; B2M only in excluded_hkg note)
    good_obj = {
        "target_genes": ["ISG15", "MX1", "IFIT1", "STAT1"],
        "housekeeping_genes": ["RPLP0", "HPRT1", "TBP"],
        "excluded_housekeeping_genes": ["B2M (IFN-inducible)"],
    }
    assert bio_oracles.audit_ifn_inducible_hkg_on_isg_assay(bad_json, good_obj) == []

    # Non-ISG assay using B2M is NOT flagged
    non_isg = {
        "target_genes": ["ALB", "AFP", "GPC3"],
        "housekeeping_genes": ["B2M", "ACTB"],
    }
    assert bio_oracles.audit_ifn_inducible_hkg_on_isg_assay(bad_json, non_isg) == []

    # 2. Bad Markdown RT-qPCR SAP vs clean SAP explicitly excluding B2M
    bad_md = tmp_path / "RT_qPCR_SAP.md"
    bad_md_txt = "Target panel: ISG9 (ISG15, MX1, IFIT1).\nHousekeeping normalization genes: B2M, ACTB, RPLP0.\n"
    hits_m = bio_oracles.audit_ifn_inducible_hkg_on_isg_assay(bad_md, bad_md_txt)
    assert any(h["rule"] == "IFN_INDUCIBLE_HKG_ON_ISG_ASSAY" for h in hits_m)

    good_md_txt = (
        "Target panel: ISG9 (ISG15, MX1, IFIT1).\n"
        "Housekeeping genes: RPLP0, HPRT1, TBP (B2M excluded due to IFN-gamma inducibility).\n"
    )
    assert bio_oracles.audit_ifn_inducible_hkg_on_isg_assay(bad_md, good_md_txt) == []

    # 3. Bad TSV assay panel table
    bad_tbl_dir = tmp_path / "bad_panel"
    bad_tbl_dir.mkdir()
    (bad_tbl_dir / "qpcr_panel.tsv").write_text(
        "Gene\tPanel_Role\nISG15\tTarget_ISG\nMX1\tTarget_ISG\nB2M\tHousekeeping\nRPLP0\tHousekeeping\n",
        encoding="utf-8",
    )
    rc_tb, rep_tb = _run_cli("audit-tables", "--results-dir", str(bad_tbl_dir))
    assert rc_tb != 0
    assert any(f["rule"] == "IFN_INDUCIBLE_HKG_ON_ISG_ASSAY" for f in rep_tb["findings"])
