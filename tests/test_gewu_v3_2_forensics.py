"""Bidirectional regression tests for Gewu v3.2.0 deterministic forensic gates."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
GEWU_CLI = SCRIPTS_DIR / "gewu_cli.py"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bio_oracles  # noqa: E402
import evidence_pack  # noqa: E402
import forensics_ext  # noqa: E402
import r_forensics  # noqa: E402
import recompute_oracle  # noqa: E402


def _make_xlsx_with_comment(path: Path, comment_text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        if comment_text:
            zf.writestr(
                "xl/threadedComments/threadedComment1.xml",
                f"<ThreadedComments><threadedComment><text>{comment_text}</text></threadedComment></ThreadedComments>",
            )


def _run_cli(*args: str, env_overrides: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        [sys.executable, str(GEWU_CLI), *args],
        capture_output=True,
        text=True,
        env=env,
    )


def test_v3_2_unparsed_excel_comments_trigger_and_pass(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    _make_xlsx_with_comment(proj / "clinical_cohort.xlsx", "Recurrence on 2023-08-15 // Salvage TACE")
    bad_script = proj / "scripts" / "ingest_clinical.py"
    bad_script.parent.mkdir(parents=True, exist_ok=True)
    bad_script.write_text("import pandas as pd\ndf = pd.read_excel('clinical_cohort.xlsx')\n", encoding="utf-8")

    hits = forensics_ext.scan_excel_comments_and_intake(proj)
    assert any(h["rule"] == "UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS" and h["severity"] == "CRITICAL" for h in hits)

    # Clean pass when script parses threadedComments XML
    bad_script.write_text(
        "import zipfile, pandas as pd\n"
        "# EXCEL_COMMENTS_PARSED: parsed xl/threadedComments/threadedComment1.xml\n"
        "df = pd.read_excel('clinical_cohort.xlsx')\n",
        encoding="utf-8",
    )
    hits_ok = forensics_ext.scan_excel_comments_and_intake(proj)
    assert hits_ok == []


def test_v3_2_chronological_tube_date_anomaly_trigger_and_pass(tmp_path: Path) -> None:
    bad_tsv = tmp_path / "tubes_bad.tsv"
    rows = []
    # 12 sequential tubes A001..A012 monotonically increasing EXCEPT A006 pasted with future CT date
    dates = [
        "2021-01-01", "2021-01-10", "2021-01-20", "2021-02-01", "2021-02-10",
        "2022-05-01",  # outlier
        "2021-02-25", "2021-03-05", "2021-03-15", "2021-03-25", "2021-04-05", "2021-04-15",
    ]
    for i, d in enumerate(dates, start=1):
        rows.append({"tube_id": f"A{i:03d}", "sample_date": d})
    hits = forensics_ext.audit_chronological_tube_dates(bad_tsv, ["tube_id", "sample_date"], rows)
    assert any(h["rule"] == "CHRONOLOGICAL_TUBE_DATE_ANOMALY" and h.get("tube_id") == "A006" for h in hits)

    # Randomized multi-center tube IDs (non-monotonic overall) must NOT false-positive
    rand_dates = [
        "2022-05-01", "2020-01-01", "2023-01-01", "2021-03-01", "2019-11-01",
        "2022-08-01", "2020-06-01", "2023-05-01", "2021-01-01", "2020-09-01",
    ]
    rand_rows = [{"tube_id": f"M{i:03d}", "sample_date": d} for i, d in enumerate(rand_dates, start=1)]
    hits_rand = forensics_ext.audit_chronological_tube_dates(bad_tsv, ["tube_id", "sample_date"], rand_rows)
    assert hits_rand == []


def test_v3_2_regex_boundary_timepoint_leak_trigger_and_pass(tmp_path: Path) -> None:
    bad_r = tmp_path / "parse_tp.R"
    bad_r.write_text('is_pre <- grepl("c1d1", sample_tp, ignore.case = TRUE)\n', encoding="utf-8")
    res_bad = r_forensics.scan_r_file(bad_r, bad_r.read_text(encoding="utf-8"), strict=True)
    hits = res_bad[0] if isinstance(res_bad, tuple) else res_bad
    assert any(h["rule"] == "REGEX_BOUNDARY_TIMEPOINT_LEAK" and h["severity"] == "HIGH" for h in hits)

    good_r = tmp_path / "parse_tp_ok.R"
    good_r.write_text('is_pre <- grepl("\\\\bc1d1\\\\b", sample_tp, ignore.case = TRUE)\n', encoding="utf-8")
    res_ok = r_forensics.scan_r_file(good_r, good_r.read_text(encoding="utf-8"), strict=True)
    hits_ok = res_ok[0] if isinstance(res_ok, tuple) else res_ok
    assert not any(h["rule"] == "REGEX_BOUNDARY_TIMEPOINT_LEAK" for h in hits_ok)


def test_v3_2_condemned_qc_smuggled_and_compartment_contamination(tmp_path: Path) -> None:
    res = tmp_path / "results"
    res.mkdir()
    (res / "qc_audit.tsv").write_text(
        "cluster\tqc_status\tn_cells\n"
        "NK1_LowUMI_Quiescent\tEXCLUDE_LOW_UMI\t3893\n"
        "NK1B_Mature\tPASS\t6000\n",
        encoding="utf-8",
    )
    (res / "downstream_survival.tsv").write_text(
        "feature\tp_value\tstatus\n"
        "NK1_LowUMI_Quiescent\t0.002\tACTIVE\n",
        encoding="utf-8",
    )
    (res / "harmonization_audit.tsv").write_text(
        "target_compartment\tsource_subtype\tn_cells\n"
        "Mono_Classical\tMono_CD14_Classic\t75000\n"
        "Mono_Classical\tcDC2_CD1C\t5241\n"
        "DC_All\tcDC2_CD1C\t62\n"
        "CD8_Effector\tCD8_AlphaBeta\t82000\n"
        "CD8_Effector\tNKT_GZMB\t10472\n",
        encoding="utf-8",
    )
    rep = bio_oracles.audit_bio_tables(res)
    rules = {d["rule"] for d in rep["defects"]}
    assert "CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM" in rules
    assert "COMPARTMENT_ROUTING_CONTAMINATION" in rules

    # Clean table passes
    res_ok = tmp_path / "results_ok"
    res_ok.mkdir()
    (res_ok / "harmonization_audit.tsv").write_text(
        "target_compartment\tsource_subtype\tn_cells\n"
        "Mono_Classical\tMono_CD14_Classic\t75000\n"
        "DC_All\tcDC2_CD1C\t5303\n"
        "CD8_Effector\tCD8_AlphaBeta\t82000\n",
        encoding="utf-8",
    )
    rep_ok = bio_oracles.audit_bio_tables(res_ok)
    assert rep_ok["critical_count"] == 0


def test_v3_2_uniform_sparsity_isotype_small_family_fdr_and_eponymous_gene(tmp_path: Path) -> None:
    res = tmp_path / "results"
    res.mkdir()
    (res / "bcell_summary.tsv").write_text(
        "population\tmedian_cells\tpct_lt5\tpct_zero\tpct_switched_ge2_umi\tstatus\n"
        "Unswitched_IgMD_MemB\t4.5\t50.0\t19.2\t55.7\tPRIMARY\n",
        encoding="utf-8",
    )
    (res / "tcell_stats.tsv").write_text(
        "feature\tstratum\tphase\tp_value\tbh_fdr\n"
        "NKT_1\tNKT\tPost\t0.020\t0.040\n"
        "NKT_2\tNKT\tPost\t0.400\t0.400\n"
        "CD8_1\tCD8\tPost\t0.300\t0.700\n"
        "CD8_2\tCD8\tPost\t0.500\t0.700\n"
        "CD8_3\tCD8\tPost\t0.600\t0.700\n"
        "CD8_4\tCD8\tPost\t0.700\t0.700\n"
        "CD8_5\tCD8\tPost\t0.800\t0.800\n",
        encoding="utf-8",
    )
    (res / "panel_coverage.tsv").write_text(
        "signature\tmissing_genes\tpresent_genes\tstatus\n"
        "GPR183_IgMD_MemB\tGPR183,IGHD,IGHM\tMS4A1,CD79A\tEvaluable\n",
        encoding="utf-8",
    )
    (res / "meta_reml.tsv").write_text(
        "feature\tk_cohorts\tmeta_method\tp_pooled\n"
        "CSF1R_Axis\t2\tREML_Wald_z\t0.004\n",
        encoding="utf-8",
    )
    rep = bio_oracles.audit_bio_tables(res)
    rules = {d["rule"] for d in rep["defects"]}
    assert "UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY" in rules
    assert "IMPURE_ISOTYPE_GATING" in rules
    assert "FRAGMENTED_SMALL_FAMILY_BH_FDR" in rules
    assert "ASSAY_EPONYMOUS_GENE_ABSENT" in rules
    assert "META_K_LE3_WALD_WITHOUT_KNHA" in rules

    # Clean table with proper exclusions & knha passes
    res_ok = tmp_path / "results_ok"
    res_ok.mkdir()
    (res_ok / "bcell_summary.tsv").write_text(
        "population\tmedian_cells\tpct_lt5\tpct_zero\tpct_switched_ge2_umi\tstatus\n"
        "Unswitched_IgMD_MemB\t42.0\t4.0\t0.0\t5.0\tPRIMARY\n",
        encoding="utf-8",
    )
    (res_ok / "panel_coverage.tsv").write_text(
        "signature\tmissing_genes\tpresent_genes\tstatus\n"
        "GPR183_IgMD_MemB\tGPR183,IGHD,IGHM\tMS4A1,CD79A\tNOT_EVALUABLE\n",
        encoding="utf-8",
    )
    (res_ok / "meta_reml.tsv").write_text(
        "feature\tk_cohorts\tmeta_method\tp_pooled\n"
        "CSF1R_Axis\t2\tREML_knha\t0.17\n",
        encoding="utf-8",
    )
    rep_ok = bio_oracles.audit_bio_tables(res_ok)
    assert rep_ok["critical_count"] == 0
    assert rep_ok["defect_count"] == 0


def test_v3_2_locked_formula_parity_and_meta_r_ast(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    gov = proj / "00_governance"
    gov.mkdir(parents=True)
    (gov / "FORMULA_AND_DESIGN_CARD.json").write_text(
        json.dumps({"terms": ["gap1", "gap2", "gap3"], "standardization": "pooled_60"}),
        encoding="utf-8",
    )
    bad_lock = gov / "ASSAY_LOCK_MODEL.json"
    bad_lock.write_text(
        json.dumps(
            {
                "terms": ["gap1", "gap2"],
                "standardization": "within_3m",
                "landmark_p": 0.188,
            }
        ),
        encoding="utf-8",
    )
    defects = evidence_pack.audit_locked_formula_parity(proj, bad_lock)
    assert len(defects) >= 3
    assert all(d["rule"] == "LOCKED_FORMULA_PARITY_OR_COLLAPSE" for d in defects)

    good_lock = gov / "ASSAY_LOCK_GOOD.json"
    good_lock.write_text(
        json.dumps(
            {
                "terms": ["gap1", "gap2", "gap3"],
                "standardization": "pooled_60",
                "landmark_p": 0.012,
            }
        ),
        encoding="utf-8",
    )
    assert evidence_pack.audit_locked_formula_parity(proj, good_lock) == []

    # R metafor K<=3 without test='knha'
    bad_meta_r = tmp_path / "meta_bad.R"
    bad_meta_r.write_text('res <- rma(yi = c(1.2, 2.1), vi = c(0.1, 0.2), method = "REML")\n', encoding="utf-8")
    res_r_bad = r_forensics.scan_r_file(bad_meta_r, bad_meta_r.read_text(encoding="utf-8"), strict=True)
    r_hits = res_r_bad[0] if isinstance(res_r_bad, tuple) else res_r_bad
    assert any(h["rule"] == "META_K_LE3_WALD_WITHOUT_KNHA" for h in r_hits)

    good_meta_r = tmp_path / "meta_ok.R"
    good_meta_r.write_text('res <- rma(yi = c(1.2, 2.1), vi = c(0.1, 0.2), method = "REML", test = "knha")\n', encoding="utf-8")
    res_r_ok = r_forensics.scan_r_file(good_meta_r, good_meta_r.read_text(encoding="utf-8"), strict=True)
    r_hits_ok = res_r_ok[0] if isinstance(res_r_ok, tuple) else res_r_ok
    assert not any(h["rule"] == "META_K_LE3_WALD_WITHOUT_KNHA" for h in r_hits_ok)


def test_v3_2_release_seal_requires_passing_ship_gate_and_version_sync(tmp_path: Path) -> None:
    # Verify version 3.2.0 sync (no stale 2.1.1 in gewu_cli / evidence_pack)
    assert 'version="3.2.0"' in GEWU_CLI.read_text(encoding="utf-8")
    assert 'version: str = "3.2.0"' in (SCRIPTS_DIR / "evidence_pack.py").read_text(encoding="utf-8")

    # Minimal valid project to test RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS
    proj = tmp_path / "proj_seal"
    gov = proj / "00_governance"
    res = proj / "results"
    gov.mkdir(parents=True)
    res.mkdir(parents=True)
    tbl = res / "metrics.tsv"
    tbl.write_text("cohort\tval\nC1\t0.85\n", encoding="utf-8")
    ledger = gov / "CLAIMS_LEDGER.tsv"
    ledger.write_text(
        "claim_id\tclaim_type\tsource_table\tfilter_expr\tmetric_col\taggregation\texpected_value\ttolerance\tunits\tnotes\n"
        "CL_1\tprimary\tresults/metrics.tsv\tcohort==C1\tval\tmean\t0.85\t0.01\tscore\tok\n",
        encoding="utf-8",
    )
    bundle = gov / "evidence_bundle.json"
    r_exp = _run_cli(
        "export-evidence-pack",
        "--project-dir", str(proj),
        "--ledger", str(ledger),
        "--output", str(bundle),
        env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "author_sess_v32"},
    )
    assert r_exp.returncode == 0, r_exp.stdout + r_exp.stderr
    assert json.loads(bundle.read_text(encoding="utf-8"))["producer"]["version"] == "3.2.0"

    tmpl = proj / "draft.tmpl.md"
    tmpl.write_text("Primary score is {{CLAIM:CL_1}}.\n", encoding="utf-8")
    seal = gov / "release_seal.json"

    # 1. Missing WENSHU_*_SHIP_GATE.json -> CRITICAL block
    r_miss = _run_cli(
        "verify-evidence-binding",
        "--bundle", str(bundle),
        "--repo-root", str(proj),
        "--template", str(tmpl),
        "--emit-release-seal", str(seal),
        env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "sealer_sess_v32"},
    )
    assert r_miss.returncode == 1
    assert "RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS" in {d["rule"] for d in json.loads(r_miss.stdout)["defects"]}
    assert not seal.exists()

    # 2. REJECTED WENSHU_V14_SHIP_GATE.json -> CRITICAL block
    sg_p = gov / "WENSHU_V14_SHIP_GATE.json"
    sg_p.write_text(json.dumps({"status": "REJECTED", "verdict": "SHIP-GATE-REJECTED", "passed": False, "critical_count": 3}), encoding="utf-8")
    r_rej = _run_cli(
        "verify-evidence-binding",
        "--bundle", str(bundle),
        "--repo-root", str(proj),
        "--template", str(tmpl),
        "--emit-release-seal", str(seal),
        env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "sealer_sess_v32"},
    )
    assert r_rej.returncode == 1
    assert "RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS" in {d["rule"] for d in json.loads(r_rej.stdout)["defects"]}
    assert not seal.exists()

    # 3. Valid signed SHIP-GATE-PASSED with monotonic timestamp -> RELEASE-SEALED!
    sg_ok = {
        "schema_version": "wenshu.ship_gate.v1.0",
        "status": "SHIP-GATE-PASSED",
        "verdict": "SHIP-GATE-PASSED",
        "passed": True,
        "unsafe_draft": False,
        "critical_count": 0,
        "high_count": 0,
        "created_at_utc": "2099-01-01T00:00:00Z",
    }
    sg_ok["report_sha256"] = evidence_pack.canonical_payload_sha256(sg_ok, "report_sha256")
    sg_p.write_text(json.dumps(sg_ok, indent=2), encoding="utf-8")

    r_ok = _run_cli(
        "verify-evidence-binding",
        "--bundle", str(bundle),
        "--repo-root", str(proj),
        "--template", str(tmpl),
        "--emit-release-seal", str(seal),
        env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "sealer_sess_v32"},
    )
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    assert seal.exists()
    seal_obj = json.loads(seal.read_text(encoding="utf-8"))
    assert seal_obj["status"] == "RELEASE-SEALED"
    assert seal_obj["ship_gate_status"] == "SHIP-GATE-PASSED"
