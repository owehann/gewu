"""Bidirectional TDD regression tests for Gewu v3.3.0 gates and false-positive fixes."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
GEWU_CLI = SCRIPTS_DIR / "gewu_cli.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bio_oracles  # noqa: E402
import evidence_pack  # noqa: E402
import forensics_ext  # noqa: E402
import r_forensics  # noqa: E402


def _run_cli(*args: str, env_overrides: dict | None = None) -> tuple[int, dict]:
    env = dict(os.environ)
    if env_overrides:
        env.update(env_overrides)
    proc = subprocess.run(
        [sys.executable, str(GEWU_CLI), *args],
        capture_output=True,
        text=True,
        env=env,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"raw": proc.stdout, "stderr": proc.stderr}
    return proc.returncode, payload


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def test_v3_3_0_version_sync():
    from gewu import __version__

    assert __version__ == "3.3.0"
    assert json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"] == "3.3.0"
    assert (REPO_ROOT / "rules" / "AGENTS.md").stat().st_size < 5120


def test_map_fillna_mass_collapse_and_survival_event_na_zero(tmp_path: Path):
    bad_py = tmp_path / "bad_plot.py"
    bad_py.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "def plot(df, p26):\n"
        "    broad_map = {'Mono_Classical': 'Myeloid', 'Residual_Filtered': 'Purged'}\n"
        "    df['Broad'] = df['Eco_Compartment'].map(broad_map).fillna('Purged')\n"
        "    ev = p26['CSCF_Ev'].fillna(0).astype(int).values\n"
        "    ev2 = p26['NonC_Ev'].fillna(0).astype(int).values\n"
        "    return ev, ev2\n",
        encoding="utf-8",
    )
    hits = forensics_ext.scan_python_map_fillna_and_event_na(bad_py, bad_py.read_text(encoding="utf-8"))
    rules = {h["rule"] for h in hits}
    assert "MAP_FILLNA_MASS_COLLAPSE" in rules
    assert "SURVIVAL_EVENT_NA_FILLED_ZERO" in rules

    good_py = tmp_path / "good_plot.py"
    good_py.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "def plot(df, p26):\n"
        "    broad_map = {'Myeloid_Classical_Mono': 'Myeloid'}\n"
        "    mapped = df['Eco_Compartment'].map(broad_map)\n"
        "    assert mapped.isna().sum() == 0\n"
        "    df['Broad'] = mapped.fillna('Purged')\n"
        "    counts = df['gene_count'].fillna(0)\n"
        "    ev = p26['CSCF_Ev'].dropna().astype(int).values\n"
        "    return ev, counts\n",
        encoding="utf-8",
    )
    ok_hits = forensics_ext.scan_python_map_fillna_and_event_na(good_py, good_py.read_text(encoding="utf-8"))
    assert ok_hits == []


def test_small_n_asymptotic_zero_p_bidirectional(tmp_path: Path):
    bad_dir = tmp_path / "bad_res"
    bad_dir.mkdir()
    (bad_dir / "paired_corr.tsv").write_text(
        "Cohort\tFeature\tN_Paired_Patients\tSpearman_Rho\tP_Spearman\tBH_FDR_Spearman\n"
        "GSE140228\tISG9_9g\t3\t1.0\t0.0\t0.0\n",
        encoding="utf-8",
    )
    rc_b, rep_b = _run_cli("audit-tables", "--results-dir", str(bad_dir))
    assert rc_b != 0
    assert any(f["rule"] == "SMALL_N_ASYMPTOTIC_ZERO_P" for f in rep_b["findings"])

    good_dir = tmp_path / "good_res"
    good_dir.mkdir()
    (good_dir / "paired_corr_exact.tsv").write_text(
        "Cohort\tFeature\tN_Paired_Patients\tSpearman_Rho\tP_Spearman\tBH_FDR_Spearman\n"
        "GSE140228\tISG9_9g\t3\t1.0\t0.333333\t0.50\n"
        "GSE235863\tISG9_9g\t15\t0.72\t0.0024\t0.014\n",
        encoding="utf-8",
    )
    rc_g, rep_g = _run_cli("audit-tables", "--results-dir", str(good_dir))
    assert rc_g == 0
    assert not any(f["rule"] == "SMALL_N_ASYMPTOTIC_ZERO_P" for f in rep_g["findings"])


def test_competing_risk_ipcw_cif_oof_cox_and_uncensored_median_r(tmp_path: Path):
    bad_r = tmp_path / "bad_surv.R"
    bad_r.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "compute_ipcw_weights_cr <- function(t_v, cr_status, tau) { rep(1, length(t_v)) }\n"
        "calc_ipcw_auc <- function(t_v, e_v, lp, tau, cr_status = NULL) {\n"
        "  w <- compute_ipcw_weights(t_v, e_v, tau)\n"
        "  mean(w)\n"
        "}\n"
        "compute_loocv_cif <- function(S_all, dh1) {\n"
        "  cif1 <- 0.0\n"
        "  cif1 <- cif1 + S_all * dh1\n"
        "  cif1\n"
        "}\n"
        "run_oob <- function(tr, te) {\n"
        "  for (b in 1:10) {\n"
        "    fit <- survival::coxph(survival::Surv(OS_Mo, OS_Ev) ~ x1, data = tr)\n"
        "    X_te <- stats::model.matrix(~ x1, data = te)[, -1, drop = FALSE]\n"
        "    lp_te <- as.numeric(X_te %*% fit$coefficients[colnames(X_te)])\n"
        "  }\n"
        "  Med_OS <- stats::median(tr$OS_Mo)\n"
        "  Med_OS\n"
        "}\n",
        encoding="utf-8",
    )
    findings_b, _ = r_forensics.scan_r_file(bad_r, bad_r.read_text(encoding="utf-8"), r_parser="fallback")
    rules_b = {f["rule"] for f in findings_b}
    assert "COMPETING_RISK_IPCW_ASYMMETRY" in rules_b
    assert "UNBOUNDED_DISCRETE_CIF" in rules_b
    assert "UNCENTERED_OOF_COX_LP" in rules_b
    assert "UNCENSORED_SURVIVAL_MEDIAN" in rules_b

    good_r = tmp_path / "good_surv.R"
    good_r.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "compute_ipcw_weights_cr <- function(t_v, cr_status, tau) { rep(1, length(t_v)) }\n"
        "calc_ipcw_auc <- function(t_v, e_v, lp, tau, cr_status = NULL) {\n"
        "  w <- compute_ipcw_weights_cr(t_v, cr_status, tau)\n"
        "  mean(w)\n"
        "}\n"
        "compute_loocv_cif <- function(S_all, dh1, dh_tot) {\n"
        "  cif1 <- 0.0\n"
        "  inc1 <- S_all * (dh1 / dh_tot) * (1.0 - exp(-dh_tot))\n"
        "  cif1 <- cif1 + inc1\n"
        "  stopifnot(max(cif1) <= 1.0)\n"
        "  cif1\n"
        "}\n"
        "run_oob <- function(tr, te) {\n"
        "  for (b in 1:10) {\n"
        "    fit <- survival::coxph(survival::Surv(OS_Mo, OS_Ev) ~ x1, data = tr)\n"
        "    X_tr <- stats::model.matrix(~ x1, data = tr)[, -1, drop = FALSE]\n"
        "    X_te <- stats::model.matrix(~ x1, data = te)[, -1, drop = FALSE]\n"
        "    mu_tr <- colMeans(X_tr)\n"
        "    X_te_c <- sweep(X_te, 2L, mu_tr, '-')\n"
        "    lp_te <- as.numeric(X_te_c %*% fit$coefficients[colnames(X_te)])\n"
        "  }\n"
        "  km_fit <- survival::survfit(survival::Surv(OS_Mo, OS_Ev) ~ 1, data = tr)\n"
        "  km_fit\n"
        "}\n",
        encoding="utf-8",
    )
    findings_g, _ = r_forensics.scan_r_file(good_r, good_r.read_text(encoding="utf-8"), r_parser="fallback")
    rules_g = {f["rule"] for f in findings_g}
    for bad_rule in (
        "COMPETING_RISK_IPCW_ASYMMETRY",
        "UNBOUNDED_DISCRETE_CIF",
        "UNCENTERED_OOF_COX_LP",
        "UNCENSORED_SURVIVAL_MEDIAN",
    ):
        assert bad_rule not in rules_g


def test_ledger_supported_separation_p05_and_duplicate_predictor_invariants(tmp_path: Path):
    bad_dir = tmp_path / "bad_inv"
    bad_dir.mkdir()
    (bad_dir / "CLAIMS_LEDGER.tsv").write_text(
        "claim_id\tdomain\tmetric\tvalue\tci_lo95\tci_hi95\tp_value\tbh_fdr\tn_units\tstatus\tsource_table\tnote\n"
        "V15_FAIL_FDR\tclin\tHR\t2.1\t1.01\t4.5\t0.04\t0.063\t26\tSUPPORTED\tsurv.tsv\tok\n"
        "V15_WholePBMC_ISG9_Pooled_60_EFS\tclin\tHR\t2.89\t1.5\t5.6\t0.001\t0.004\t26\tSUPPORTED\tsurv.tsv\tok\n"
        "V15_WholePBMC_ISG9_Within_PB2_N26_EFS\tclin\tHR\t2.73\t1.4\t5.2\t0.002\t0.008\t26\tSUPPORTED\tsurv.tsv\tok\n"
        "V15_SPIKE_RHO\tphys\trho\t0.91\t0.85\t0.96\t0.001\t0.005\t26\tSUPPORTED\tsim.tsv\tEmpirical P05=0.85 P95=0.96 (90% interval)\n",
        encoding="utf-8",
    )
    (bad_dir / "master_surv.tsv").write_text(
        "Endpoint\tAdjustment\tPredictor\tN\tEvents\tHR_Firth\tCI_Lo95\tCI_Hi95\tP_Firth\tBH_FDR_Global\n"
        "CancerFail\t3m\tz_CD8\t11\t4\t13754.03\t2.1\tNA\t0.0005\t0.0015\n"
        "EFS\tPrimary\tLocked_Dual_Axis\t26\t17\t2.80\t1.4\t5.6\t0.0012\t0.0048\n"
        "EFS\tPrimary\tLocked_Dual_Axis_UnitSD\t26\t17\t3.90\t1.6\t9.5\t0.0012\t0.0048\n",
        encoding="utf-8",
    )
    rc_b, rep_b = _run_cli("audit-tables", "--results-dir", str(bad_dir))
    assert rc_b != 0
    rules_b = {f["rule"] for f in rep_b["findings"]}
    assert "SUPPORTED_CLAIM_FAILS_FDR" in rules_b
    assert "DUAL_SCALE_SUPPORTED_CONFLICT" in rules_b
    assert "P05_P95_MAPPED_TO_CI95" in rules_b
    assert "UNCONVERGED_SEPARATION_IN_BH_POOL" in rules_b
    assert "DUPLICATE_EQUIVALENT_PREDICTOR_IN_BH" in rules_b

    good_dir = tmp_path / "good_inv"
    good_dir.mkdir()
    (good_dir / "CLAIMS_LEDGER.tsv").write_text(
        "claim_id\tdomain\tmetric\tvalue\tci_lo95\tci_hi95\tp_value\tbh_fdr\tn_units\tstatus\tsource_table\tnote\n"
        "V15_PASS_FDR\tclin\tHR\t2.89\t1.5\t5.6\t0.001\t0.004\t26\tSUPPORTED\tsurv.tsv\tprimary\n"
        "V15_WholePBMC_ISG9_Within_PB2_N26_EFS\tclin\tHR\t2.73\t1.4\t5.2\t0.002\t0.008\t26\tSENSITIVITY_ONLY\tsurv.tsv\tsens\n"
        "V15_SPIKE_RHO\tphys\trho\t0.91\tNA\tNA\t0.001\t0.005\t26\tSUPPORTED\tsim.tsv\t[P05=0.85, P95=0.96]\n",
        encoding="utf-8",
    )
    (good_dir / "master_surv.tsv").write_text(
        "Endpoint\tAdjustment\tPredictor\tN\tEvents\tHR_Firth\tCI_Lo95\tCI_Hi95\tP_Firth\tIn_BH_Pool\tBH_FDR_Global\n"
        "CancerFail\t3m\tz_CD8\t11\t4\t13754.03\t2.1\tNA\t0.0005\tFALSE\tNA\n"
        "EFS\tPrimary\tLocked_Dual_Axis\t26\t17\t2.80\t1.4\t5.6\t0.0012\tFALSE\t0.0048\n"
        "EFS\tPrimary\tLocked_Dual_Axis_UnitSD\t26\t17\t3.90\t1.6\t9.5\t0.0012\tTRUE\t0.0048\n",
        encoding="utf-8",
    )
    rc_g, rep_g = _run_cli("audit-tables", "--results-dir", str(good_dir))
    assert rc_g == 0
    assert rep_g["critical_count"] == 0


def test_forbidden_legacy_input_guard_bidirectional(tmp_path: Path):
    proj = tmp_path / "proj"
    (proj / "00_governance").mkdir(parents=True)
    (proj / "scripts").mkdir(parents=True)
    (proj / "00_governance" / "FORBIDDEN_LEGACY_INPUTS.json").write_text(
        json.dumps(
            {
                "forbidden_inputs": [
                    {
                        "pattern": "B6_11_umap_coords_TrackA_CD8_15.tsv.gz",
                        "replacement": "B7_02_unified_452k_purified_cd8.tsv.gz",
                        "reason": "Unpurified TrackA CD8 UMAP",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    bad_s = proj / "scripts" / "plot_bad.py"
    bad_s.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "p = 'results/B6_11_umap_coords_TrackA_CD8_15.tsv.gz'\n",
        encoding="utf-8",
    )
    rc_b, rep_b = _run_cli("audit-code", "--target-dir", str(proj), "--strict")
    assert rc_b != 0
    forb_hits = [f for f in rep_b["findings"] if f["rule"] == "FORBIDDEN_LEGACY_INPUT"]
    assert len(forb_hits) == 1
    assert "B7_02_unified_452k_purified_cd8.tsv.gz" in forb_hits[0]["detail"]

    bad_s.write_text(
        "# UNIT_OF_INFERENCE: patient\n"
        "# Replaced B6_11_umap_coords_TrackA_CD8_15.tsv.gz\n"
        "p = 'results/B7_02_unified_452k_purified_cd8.tsv.gz'\n",
        encoding="utf-8",
    )
    rc_g, rep_g = _run_cli("audit-code", "--target-dir", str(proj), "--strict")
    assert rc_g == 0
    assert not any(f["rule"] == "FORBIDDEN_LEGACY_INPUT" for f in rep_g["findings"])


def test_eponymous_gene_fp_fix_isg9_and_real_missing_preserved(tmp_path: Path):
    res = tmp_path / "res"
    res.mkdir()
    (res / "dual_axis_cov.tsv").write_text(
        "Cohort\tFeature\tN_Genes_Present\tN_Genes_Target\tGene_Coverage\tPresent_Genes\tAbsent_Genes\tEvaluable_Status\n"
        "TCGA\tISG9_9g\t9\t9\t9/9\tISG15,MX1,IFI44L,IFIT1,IFIT3,OAS1,STAT1,IRF7,GBP1\tNONE\tEVALUABLE\n"
        "TCGA\tCD8_Burst_6g\t6\t6\t6/6\tGZMB,PRF1,NKG7,MKI67,TOP2A,TYMS\tNONE\tEVALUABLE\n"
        "GSE\tTLS_Chemokine\t8\t8\t8/8\tCCL19,CCL21,CXCL13,CCR7,SELL,LAMP3,CXCR4,CD86\tNONE\tEVALUABLE\n",
        encoding="utf-8",
    )
    rep_clean = bio_oracles.audit_bio_tables(res)
    assert not any(d["rule"] == "ASSAY_EPONYMOUS_GENE_ABSENT" for d in rep_clean["defects"])

    (res / "missing_epon.tsv").write_text(
        "Cohort\tFeature\tN_Genes_Present\tN_Genes_Target\tPresent_Genes\tAbsent_Genes\tEvaluable_Status\n"
        "GSE140901\tGPR183_IgMD_MemB\t4\t7\tCD79A,MS4A1,CD19,BANK1\tGPR183,IGHD,IGHM\tEVALUABLE_GE50PCT\n",
        encoding="utf-8",
    )
    rep_bad = bio_oracles.audit_bio_tables(res)
    epon_hits = [d for d in rep_bad["defects"] if d["rule"] == "ASSAY_EPONYMOUS_GENE_ABSENT"]
    assert len(epon_hits) == 1
    assert epon_hits[0]["signature"] == "GPR183_IgMD_MemB"


def test_monotonic_dag_parity_and_manifest_legacy_isolation(tmp_path: Path):
    proj = tmp_path / "proj_dag"
    gov = proj / "00_governance"
    res = proj / "results"
    gov.mkdir(parents=True)
    res.mkdir(parents=True)

    data_tsv = res / "metrics.tsv"
    data_tsv.write_text("group\tval\nA\t1.5\n", encoding="utf-8")
    data_sha = _sha256_bytes(data_tsv.read_bytes())

    # Versioned frozen manifest (NOT default FROZEN_MANIFEST.tsv!)
    v15_man = gov / "FROZEN_MANIFEST_V15.tsv"
    v15_man.write_text(
        f"rel_path\tbytes\tsha256\tfrozen_at\nresults/metrics.tsv\t{data_tsv.stat().st_size}\t{data_sha}\t2026-12-20T10:00:00Z\n",
        encoding="utf-8",
    )

    # Parity TSV claiming MATCH with a stale hash
    parity_tsv = gov / "R54_SHA256_PARITY.tsv"
    parity_tsv.write_text(
        "filename\tlocal_path\tlocal_sha256\tparity_status\n"
        f"metrics.tsv\tresults/metrics.tsv\t{'0' * 64}\tMATCH\n",
        encoding="utf-8",
    )
    p_defects = evidence_pack.audit_parity_tables(proj, manifest_path=v15_man)
    assert any(d["rule"] == "STALE_PARITY_ASSERTION" for d in p_defects)

    # Marking SUPERSEDED_BY_LOCAL_* clears parity assertion cleanly
    parity_tsv.write_text(
        "filename\tlocal_path\tlocal_sha256\tparity_status\n"
        f"metrics.tsv\tresults/metrics.tsv\t{'0' * 64}\tSUPERSEDED_BY_LOCAL_R7\n",
        encoding="utf-8",
    )
    assert evidence_pack.audit_parity_tables(proj, manifest_path=v15_man) == []

    # Claims ledger + legacy V14 assay lock isolated by active_scope
    ledger_p = gov / "CLAIMS_LEDGER_V15.tsv"
    ledger_p.write_text(
        "claim_id\tdescription\tsource_table\trow_filter\tmetric_col\taggregation\texpected_value\ttolerance\tunits\n"
        "C1\tMetric A\tresults/metrics.tsv\tgroup=='A'\tval\tvalue\t1.5\t1e-6\tunit\n",
        encoding="utf-8",
    )
    # Create an intentionally broken legacy V14 lock that must be isolated when active_scope excludes it
    (gov / "V14_ASSAY_LOCK_MODEL.json").write_text(
        json.dumps({"lock_id": "V14", "formula": "x + y", "landmark_p": 0.25}),
        encoding="utf-8",
    )
    scope_cfg = gov / "active_scope.json"
    scope_cfg.write_text(
        json.dumps(
            {
                "active_scope": {
                    "derived_tables_dir": "results",
                    "frozen_manifest": "00_governance/FROZEN_MANIFEST_V15.tsv",
                },
                "immutable_legacy_archives": ["00_governance/V14_ASSAY_LOCK_MODEL.json"],
            }
        ),
        encoding="utf-8",
    )

    bundle_p = gov / "evidence_bundle_v15.json"
    rc_exp, rep_exp = _run_cli(
        "export-evidence-pack",
        "--project-dir", str(proj),
        "--ledger", str(ledger_p),
        "--frozen-manifest", str(v15_man),
        "--unit-of-inference", "patient",
        "--allowed-claim-scope", "ASSOCIATIVE",
        "--output", str(bundle_p),
        env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "author-v33"},
    )
    assert rc_exp == 0, rep_exp
    b_obj = json.loads(bundle_p.read_text(encoding="utf-8"))
    assert b_obj["frozen_manifest_path"] == "00_governance/FROZEN_MANIFEST_V15.tsv"

    # Verify binding passes using versioned manifest (no default FROZEN_MANIFEST.tsv!) & legacy lock isolation
    rc_ver, rep_ver = _run_cli(
        "verify-evidence-binding",
        "--bundle", str(bundle_p),
        "--repo-root", str(proj),
        "--ledger", str(ledger_p),
        "--active-scope-config", str(scope_cfg),
        env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "reviewer-v33"},
    )
    assert rc_ver == 0, rep_ver
    assert rep_ver["status"] == "EVIDENCE-BOUND"

    # Monotonic DAG violation: touch derived_tables AFTER bundle timestamp
    future_t = time.time() + 120.0
    os.utime(data_tsv, (future_t, future_t))
    rc_stale, rep_stale = _run_cli(
        "verify-evidence-binding",
        "--bundle", str(bundle_p),
        "--repo-root", str(proj),
        "--ledger", str(ledger_p),
        "--active-scope-config", str(scope_cfg),
        env_overrides={"ANTIGRAVITY_CONVERSATION_ID": "reviewer-v33"},
    )
    assert rc_stale != 0
    assert any(d["rule"] == "STALE_AUDIT_BEFORE_ARTIFACT" for d in rep_stale["defects"])
