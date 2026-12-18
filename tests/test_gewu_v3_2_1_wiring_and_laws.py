"""Bidirectional regression tests for Gewu v3.2.1 wiring fixes & Option B+ conservation laws."""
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
import evidence_pack  # noqa: E402
import r_forensics  # noqa: E402


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GEWU_CLI), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_governance_scripts_scanned_by_audit_code(tmp_path: Path) -> None:
    proj = tmp_path / "study"
    gov = proj / "00_governance"
    pipe = proj / "pipeline"
    gov.mkdir(parents=True)
    pipe.mkdir(parents=True)
    (gov / "build_clinical.py").write_text(
        "# UNIT_OF_INFERENCE: subject\nimport pandas as pd\ndf = pd.read_excel('clinical.xlsx')\n",
        encoding="utf-8",
    )
    (pipe / "step1.py").write_text("# UNIT_OF_INFERENCE: subject\nx = 1\n", encoding="utf-8")
    res = _run_cli("audit-code", "--target-dir", str(proj), "--strict")
    assert res.returncode == 1
    rep = json.loads(res.stdout)
    rules = {f["rule"] for f in rep["findings"]}
    assert "UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS" in rules
    assert "00_governance" in rep["scanned_dirs"]


def test_condemned_qc_var_indirection_and_downstream_table(tmp_path: Path) -> None:
    src = tmp_path / "src"
    res_dir = tmp_path / "results"
    src.mkdir()
    res_dir.mkdir()
    (src / "nk_atlas.R").write_text(
        '# UNIT_OF_INFERENCE: subject\n'
        'c6_label <- if (r < 0.65) "NK1_LowUMI_Quiescent" else "NK1_Rest"\n'
        'wc[, NK1_Mature_All := get(c6_label) + NK1B_Mature]\n',
        encoding="utf-8",
    )
    rep_code = bio_oracles.audit_bio_code(src)
    assert "CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM" in {d["rule"] for d in rep_code["defects"]}

    (res_dir / "nk_forensic_qc.tsv").write_text(
        "Modern_NK_State\tN_Cells\tQC_Audit_Verdict\n"
        "NK1_LowUMI_Quiescent\t3893\tEXCLUDE_FROM_MAIN_SURVIVAL_LOW_UMI_QC_ARTIFACT\n"
        "NK1B_Mature\t12000\tPASS\n",
        encoding="utf-8",
    )
    (res_dir / "nk_survival.tsv").write_text(
        "Feature\tEvaluable_Status\tHR_Firth\tP_Firth\tBH_FDR_Firth\n"
        "NK1_LowUMI_Quiescent\tEVALUABLE_PRIMARY\t3.48\t0.0004\t0.002\n",
        encoding="utf-8",
    )
    rep_tbl = bio_oracles.audit_bio_tables(res_dir)
    assert "CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM" in {d["rule"] for d in rep_tbl["defects"]}

    # Clean control: excluded in downstream table
    res_clean = tmp_path / "results_clean"
    res_clean.mkdir()
    (res_clean / "nk_forensic_qc.tsv").write_text(
        "Modern_NK_State\tN_Cells\tQC_Audit_Verdict\nNK1_LowUMI_Quiescent\t3893\tEXCLUDE_LOW_UMI_QC_ARTIFACT\n",
        encoding="utf-8",
    )
    (res_clean / "nk_survival.tsv").write_text(
        "Feature\tEvaluable_Status\tHR_Firth\tP_Firth\nNK1_LowUMI_Quiescent\tEXCLUDED\t3.48\t0.0004\n",
        encoding="utf-8",
    )
    rep_clean = bio_oracles.audit_bio_tables(res_clean)
    assert "CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM" not in {d["rule"] for d in rep_clean["defects"]}


def test_compartment_routing_ccc_group_and_isotype_var_tracking(tmp_path: Path) -> None:
    res_dir = tmp_path / "res"
    res_dir.mkdir()
    (res_dir / "harmonization_audit.tsv").write_text(
        "Eco_Compartment\tEco_Fine_State\tEco_CCC_Group\tN_Cells\n"
        "CD8_T\tCD8_Tem_GZMB\tCD8_Effector\t80000\n"
        "CD8_T\tCD8_NKT_KLRC1\tCD8_Effector\t7000\n"
        "CD8_T\tCD8_NKT_ZNF683\tCD8_Effector\t3500\n"
        "Monocyte_DC\tMye_Classical_CD14\tMono_Classical\t70000\n"
        "Monocyte_DC\tMye_cDC2\tMono_Classical\t5200\n"
        "Monocyte_DC\tMye_cDC1\tDC_All\t1200\n",
        encoding="utf-8",
    )
    rep = bio_oracles.audit_bio_tables(res_dir)
    rules = {d["rule"] for d in rep["defects"]}
    assert "COMPARTMENT_ROUTING_CONTAMINATION" in rules

    src = tmp_path / "src"
    src.mkdir()
    (src / "iso_gate.R").write_text(
        '# UNIT_OF_INFERENCE: subject\n'
        'mem[, ig_md := as.numeric(umi_IGHM) + as.numeric(umi_IGHD)]\n'
        'mem[, ig_sw := as.numeric(umi_IGHG1) + as.numeric(umi_IGHA1)]\n'
        'mem[, Ig_Sub := fifelse(ig_md >= ig_sw & ig_md >= 1, "B_IgMD_Unswitched", "Switched")]\n',
        encoding="utf-8",
    )
    rep_c = bio_oracles.audit_bio_code(src)
    assert "IMPURE_ISOTYPE_GATING" in {d["rule"] for d in rep_c["defects"]}


def test_eponymous_wide_long_and_family_stem_no_fp(tmp_path: Path) -> None:
    res = tmp_path / "res"
    res.mkdir()
    (res / "nanostring_probe_audit.tsv").write_text(
        "Signature\tEvaluable_Status\tPresent_Probes\tAbsent_Probes\n"
        "GPR183_IgMD_MemB\tEVALUABLE_GE50PCT\tCCR7,LTB,MS4A1\tGPR183,IGHD,IGHM\n"
        "Senescence_NR4A_Stress\tEVALUABLE_GE50PCT\tNR4A1,NR4A2,CDKN1A\tNONE\n",
        encoding="utf-8",
    )
    (res / "per_gene_probe_audit.tsv").write_text(
        "Signature_Name\tGene_Symbol_Original\tIn_Flex_v1_0_1\tDetection_Tier\n"
        "Study_Myeloid_MHCII_Stim\tHLA-DRA\tFALSE\tABSENT_ON_FLEX_V1\n"
        "Study_Myeloid_MHCII_Stim\tHLA-DRB1\tFALSE\tABSENT_ON_FLEX_V1\n"
        "Study_Myeloid_MHCII_Stim\tCD74\tTRUE\tROBUST_GE_10PCT\n",
        encoding="utf-8",
    )
    rep = bio_oracles.audit_bio_tables(res)
    ep_hits = [d for d in rep["defects"] if d["rule"] == "ASSAY_EPONYMOUS_GENE_ABSENT"]
    sigs = {d["signature"] for d in ep_hits}
    assert "GPR183_IgMD_MemB" in sigs
    assert "Study_Myeloid_MHCII_Stim" in sigs
    assert "Senescence_NR4A_Stress" not in sigs


def test_nested_assay_lock_parity_and_collapse(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    (proj / "00_governance").mkdir(parents=True)
    (proj / "pipeline").mkdir(parents=True)
    (proj / "results").mkdir(parents=True)
    (proj / "pipeline" / "disc.R").write_text(
        "score <- -((abs(zT - zB) + abs(zT - zM) + abs(zB - zM)) / 3.0)\nscale <- 'Pooled60'\n",
        encoding="utf-8",
    )
    (proj / "results" / "eici_standardization_sensitivity.tsv").write_text(
        "Scale\tEndpoint\tSubset\tP_Firth\nWithin_Timepoint\tEFS\tLandmark_3m_N14\t0.1848\n",
        encoding="utf-8",
    )
    lock_p = proj / "00_governance" / "ASSAY_LOCK_MODEL.json"
    lock_p.write_text(
        json.dumps(
            {
                "schema_version": "gewu.assay_lock_model.v1.0",
                "formula_components": {
                    "axis_1": {
                        "definition": "-|z(A) - z(B)| / 2 - |z(A) - z(C)| / 2",
                        "standardization": "Within-3m-cohort z-score",
                    },
                    "axis_2": {"definition": "z(CLR_or_WithinB_logit(MemB))"},
                },
            }
        ),
        encoding="utf-8",
    )
    defects = evidence_pack.audit_locked_formula_parity(
        proj, lock_p, target_dir=proj / "pipeline", results_dir=proj / "results"
    )
    assert len(defects) >= 3
    assert all(d["rule"] == "LOCKED_FORMULA_PARITY_OR_COLLAPSE" for d in defects)


def test_raw_p_copied_forged_global_fdr_and_r_datatable_bh(tmp_path: Path) -> None:
    # Python AST: RAW_P_COPIED_INTO_BH_FDR + FORGED_GLOBAL_FDR_ALIAS
    py_bad = tmp_path / "bad_fdr.py"
    py_bad.write_text(
        "# UNIT_OF_INFERENCE: subject\n"
        "def build(p_3m, df):\n"
        '    row = {"P_Value": float(p_3m), "BH_FDR": float(p_3m)}\n'
        '    df["BH_FDR_Global"] = df["BH_FDR"]\n'
        "    return row, df\n",
        encoding="utf-8",
    )
    res_c = _run_cli("audit-code", "--target-dir", str(py_bad), "--strict", "--allow-ephemeral-target")
    rep_c = json.loads(res_c.stdout)
    rules_c = {f["rule"] for f in rep_c["findings"]}
    assert "RAW_P_COPIED_INTO_BH_FDR" in rules_c
    assert "FORGED_GLOBAL_FDR_ALIAS" in rules_c

    # R data.table multi-key BH + SILENT_PENALIZED_TO_MLE_FALLBACK + SILENT_COMPOSITE_VALUE_TRUNCATION
    r_bad = tmp_path / "bad_r.R"
    r_bad.write_text(
        "# UNIT_OF_INFERENCE: subject\n"
        "dt[, BH_FDR := stats::p.adjust(P_Firth, method = 'BH'), by = .(Stratum, Phase, Endpoint, Model_Spec)]\n"
        "dt[, BH_FDR_Global := stats::p.adjust(P_Firth, method = 'BH')]\n"
        "fit0 <- coxphf::coxphf(Surv(t, e) ~ x, data = d)\n"
        "lopo <- sapply(1:10, function(k) { dd <- d[-k, ]; survival::coxph(Surv(t, e) ~ x, data = dd) })\n"
        "parse_sz <- function(s) { parts <- as.numeric(strsplit(s, '/')[[1]]); parts[1] }\n",
        encoding="utf-8",
    )
    r_hits, _ = r_forensics.scan_r_file(r_bad, r_bad.read_text(encoding="utf-8"), strict=True)
    r_rules = {h["rule"] for h in r_hits}
    assert "FRAGMENTED_SMALL_FAMILY_BH_FDR" in r_rules
    assert "SILENT_PENALIZED_TO_MLE_FALLBACK" in r_rules
    assert "SILENT_COMPOSITE_VALUE_TRUNCATION" in r_rules

    # Table check: RAW_P_COPIED_INTO_BH_FDR fires on singleton copied p, 0 FP on valid BH where only p_max==q_max
    tdir = tmp_path / "tbls"
    tdir.mkdir()
    (tdir / "bad_table.tsv").write_text(
        "Adjustment\tP_Value\tBH_FDR\n"
        "Main\t0.001\t0.004\n"
        "Main\t0.010\t0.020\n"
        "Main\t0.200\t0.267\n"
        "Main\t0.800\t0.800\n"
        "LM3m\t0.008\t0.008\n",
        encoding="utf-8",
    )
    res_t = _run_cli("audit-tables", "--results-dir", str(tdir), "--require-fdr")
    rep_t = json.loads(res_t.stdout)
    assert "RAW_P_COPIED_INTO_BH_FDR" in {f["rule"] for f in rep_t["findings"]}

    tdir_ok = tmp_path / "tbls_ok"
    tdir_ok.mkdir()
    (tdir_ok / "good_table.tsv").write_text(
        "Adjustment\tP_Value\tBH_FDR\n"
        "Main\t0.001\t0.004\n"
        "Main\t0.010\t0.020\n"
        "Main\t0.200\t0.267\n"
        "Main\t0.800\t0.800\n",
        encoding="utf-8",
    )
    res_ok = _run_cli("audit-tables", "--results-dir", str(tdir_ok), "--require-fdr")
    rep_ok = json.loads(res_ok.stdout)
    assert "RAW_P_COPIED_INTO_BH_FDR" not in {f["rule"] for f in rep_ok["findings"]}


def test_asymmetric_landmark_clinical_contradiction_universe_drift_and_bulk_vs_pure(tmp_path: Path) -> None:
    res = tmp_path / "res"
    res.mkdir()
    (res / "clinical_master.tsv").write_text(
        "Patient_ID\tBest_Response_Date\tPB2_Post_Date\tSchemeB_irRECIST\tE3a_Eligible\tEFS_from_PB2_Months\tOS_from_PB2_Months\tOut_of_Field_New_Lesion\n"
        "S1\t2021-03-10\t2021-03-22\tCR\tTrue\t10.0\t2.1\tYes\n"
        "S2\t2021-03-10\t2021-03-22\tPR\tTrue\t12.0\t20.0\tNo\n"
        "S3\t2021-01-15\t2021-01-26\tPD\tFalse\t\t5.0\tNo\n",
        encoding="utf-8",
    )
    (res / "modern_nk_audit.tsv").write_text(
        "Modern_NK_State\tN_Cells\nNK1\t15000\nNK2\t10500\n",
        encoding="utf-8",
    )
    (res / "unified_atlas_harmonization_audit.tsv").write_text(
        "Eco_Compartment\tEco_Fine_State\tN_Cells\nNK_Lineage\tNK_All\t37760\n",
        encoding="utf-8",
    )
    (res / "external_comparator.tsv").write_text(
        "Cohort\tStratum\tFeature\tHedges_g\tP_Value\tBH_FDR\n"
        "GSE206325\tTumor_CD45_All\tIgMD_MemB\t1.063\t0.026\t0.08\n"
        "GSE206325\tTumor_B_Lineage\tIgMD_MemB\t-1.472\t0.004\t0.022\n",
        encoding="utf-8",
    )
    rep = bio_oracles.audit_bio_tables(res)
    rules = {d["rule"] for d in rep["defects"]}
    assert "ASYMMETRIC_LANDMARK_EXCLUSION" in rules
    assert "CLINICAL_ENDPOINT_INTERNAL_CONTRADICTION" in rules
    assert "CROSS_TABLE_UNIVERSE_CONSERVATION_DRIFT" in rules
    assert "CONFOUNDED_BULK_HIDES_OPPOSITE_PURE_LINEAGE" in rules


def test_wave2_cloud_qa_r_multiline_datatable_no_crash_and_pandas_asymmetric(tmp_path: Path) -> None:
    # Regression for Wave 2 UnboundLocalError(rhs_low) on R scripts with zero '<-' assignments + multiline p.adjust()
    r_ml = tmp_path / "ml_bh.R"
    r_ml.write_text(
        "dt_cd8[, BH_FDR := stats::p.adjust(\n"
        "    P_Firth,\n"
        "    method = 'BH'\n"
        "), by = .(Stratum, Phase, Endpoint, Model_Spec)]\n",
        encoding="utf-8",
    )
    hits, _ = r_forensics.scan_r_file(r_ml, r_ml.read_text(encoding="utf-8"), strict=True)
    assert "FRAGMENTED_SMALL_FAMILY_BH_FDR" in {h["rule"] for h in hits}

    # Regression for pandas bracket syntax in ASYMMETRIC_LANDMARK_EXCLUSION
    py_asym = tmp_path / "py_asym.py"
    py_asym.write_text(
        "sub = df[~((df['EFS_Event'] == 1) & (df['EFS_Days'] <= df['Landmark_Days']))]\n",
        encoding="utf-8",
    )
    rep_b = bio_oracles.audit_bio_code(tmp_path)
    assert "ASYMMETRIC_LANDMARK_EXCLUSION" in {d["rule"] for d in rep_b["defects"]}
