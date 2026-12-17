"""Tests for Gewu v3.0: Living Biology World Model, bio_oracles, lock-stage0, gate-project, Winner's Curse, and skill diet."""
from __future__ import annotations

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bio_oracles  # noqa: E402
import gewu_cli  # noqa: E402
import world_model  # noqa: E402


def test_v3_living_biology_world_model_and_winners_curse(tmp_path: Path) -> None:
    proj = tmp_path / "ephb4_proj"
    proj.mkdir()
    mol_p = tmp_path / "molecules.json"
    mol_p.write_text(
        json.dumps([{"symbol": "EFNB2", "signaling_mode": "juxtacrine_trans", "compartment": "plasma_membrane"}]),
        encoding="utf-8",
    )
    dag_p = tmp_path / "dag.json"
    dag_p.write_text(
        json.dumps(
            [
                {
                    "edge_id": "E1",
                    "source_node": "EPHB4",
                    "target_node": "survival",
                    "edge_type": "mediator",
                    "mediator_node": "Mitotic_Sig5",
                }
            ]
        ),
        encoding="utf-8",
    )
    collab_p = tmp_path / "collab.json"
    collab_p.write_text(
        json.dumps(
            [
                {
                    "note_id": "C1",
                    "collaborator_name": "Abdullah",
                    "recurring_question": "Does EPHB4 act via PAK4-CAD independently of proliferation?",
                    "anticipated_followup": "Check trans-cell EFNB2 niche and spatial proximity.",
                }
            ]
        ),
        encoding="utf-8",
    )
    out_lock = tmp_path / "lock_out.json"
    rc = gewu_cli.main(
        [
            "lock-stage0",
            "--project-dir",
            str(proj),
            "--molecule-json",
            str(mol_p),
            "--dag-json",
            str(dag_p),
            "--collaborator-json",
            str(collab_p),
            "--output",
            str(out_lock),
        ]
    )
    assert rc == 0
    payload = json.loads(out_lock.read_text(encoding="utf-8"))
    assert payload["status"] == "STAGE0-BIOLOGY-LOCKED"
    assert payload["totals"]["molecule_ontology"] == 1
    assert payload["totals"]["causal_dag"] == 1
    assert payload["totals"]["collaborator_profile"] == 1

    # Winner's Curse shrinkage warning when effect_g > 1.0
    dp_out = tmp_path / "power.json"
    rc_dp = gewu_cli.main(["design-power", "--effect-g", "1.40", "--ratios", "1.0", "--output", str(dp_out)])
    assert rc_dp == 0
    dp_data = json.loads(dp_out.read_text(encoding="utf-8"))
    assert "winners_curse_warning" in dp_data
    factors = {row["shrinkage_factor"] for row in dp_data["conservative_shrinkage_grid"]}
    assert factors == {0.6, 0.7}


def test_v3_bio_oracles_and_cross_round_anti_shrinkage(tmp_path: Path) -> None:
    # 1. Code oracles: trans-ligand same-cell bug + deterministic NMF + silent CoxPH + unchecked panel
    code_dir = tmp_path / "code"
    code_dir.mkdir()
    (code_dir / "bad_ligand.py").write_text(
        "# UNIT_OF_INFERENCE: donor\n"
        "def stratify(df):\n"
        "    df['group'] = 'ligand_free' if (df['EFNB2'] == 0).all() else 'ligand_pos'\n"
        "    return df\n",
        encoding="utf-8",
    )
    (code_dir / "bad_nmf.py").write_text(
        "from sklearn.decomposition import NMF\n"
        "for seed in range(10):\n"
        "    m = NMF(n_components=5, init='nndsvd', random_state=seed)\n",
        encoding="utf-8",
    )
    (code_dir / "bad_cox.py").write_text(
        "def fit_cox(df):\n"
        "    try:\n"
        "        CoxPHFitter().fit(df)\n"
        "    except Exception:\n"
        "        CoxPHFitter(penalizer=0.1).fit(df)\n",
        encoding="utf-8",
    )
    rep_code = bio_oracles.audit_bio_code(code_dir)
    rules_c = {d["rule"] for d in rep_code["defects"]}
    assert "TRANS_LIGAND_SAME_CELL_MISINTERPRETATION" in rules_c
    assert "PSEUDO_DETERMINISTIC_NMF_STABILITY" in rules_c
    assert "SILENT_COXPHF_FALLBACK" in rules_c

    # 2. Table oracles: low-stratum cell collapse, single-subject dominance, small denom, label contradiction, mediator overadjustment
    res_dir = tmp_path / "results"
    res_dir.mkdir()
    (res_dir / "donor_stage.tsv").write_text(
        "donor_id\tn_G1\tn_S\tn_G2M\n"
        "D1\t0\t120\t95\n"
        "D2\t1\t140\t110\n"
        "D3\t2\t130\t88\n"
        "D4\t0\t150\t102\n",
        encoding="utf-8",
    )
    (res_dir / "cluster_markers.tsv").write_text(
        "cluster\tMKI67\ttop_donor_frac\tratio\tn_total\n"
        "Prolif_T\t0.01\t0.72\t0.50\t4\n"
        "Resting_T\t1.50\t0.25\t0.20\t80\n",
        encoding="utf-8",
    )
    (res_dir / "cox_adjusted.tsv").write_text(
        "model\tcovariate\thr\tci_low\tci_high\tfdr\n"
        "multivariate_adjusted\tMitotic_Sig5\t1.25\t0.92\t1.65\t0.18\n",
        encoding="utf-8",
    )
    rep_tbl = bio_oracles.audit_bio_tables(
        res_dir,
        causal_dag=[{"edge_type": "mediator", "mediator_node": "Mitotic_Sig5"}],
    )
    rules_t = {d["rule"] for d in rep_tbl["defects"]}
    assert "LOW_STRATUM_CELL_COLLAPSE" in rules_t
    assert "SINGLE_SUBJECT_DOMINATED" in rules_t
    assert "SMALL_DENOMINATOR_RATIO" in rules_t
    assert "LABEL_MARKER_CONTRADICTION" in rules_t
    assert "MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK" in rules_t

    # QC zero-violation counters & long-format gene x donor tables must NOT trigger LOW_STRATUM_CELL_COLLAPSE
    qc_dir = tmp_path / "qc_clean"
    qc_dir.mkdir()
    (qc_dir / "velovi_qc.tsv").write_text(
        "donor_id\tgene\tn_cells\tn_cross_donor_edges\tn_dpt_disconnected\n"
        "D1\tEPHB4\t110\t0\t0\n"
        "D1\tPAK4\t110\t0\t0\n"
        "D1\tCAD\t110\t0\t0\n"
        "D2\tEPHB4\t95\t0\t0\n"
        "D2\tPAK4\t95\t0\t0\n"
        "D2\tCAD\t95\t0\t0\n"
        "D3\tEPHB4\t120\t0\t0\n"
        "D3\tPAK4\t120\t0\t0\n"
        "D3\tCAD\t120\t0\t0\n",
        encoding="utf-8",
    )
    qc_rep = bio_oracles.audit_bio_tables(qc_dir)
    assert "LOW_STRATUM_CELL_COLLAPSE" not in {d["rule"] for d in qc_rep["defects"]}

    # 3. Cross-round anti-shrinkage diff (N=26 -> n=23 & dropped null)
    prev_r = {"cohort_n": 26, "endpoints": ["OS", "PFS"], "null_claims": ["CLM_NULL_TREG"], "primary_method": "LMM"}
    curr_r = {"cohort_n": 23, "endpoints": ["OS"], "null_claims": [], "primary_method": "OLS"}
    reg = bio_oracles.audit_cross_round_regression(prev_r, curr_r, decisions_text="")
    reg_rules = {d["rule"] for d in reg["defects"]}
    assert "SILENT_COHORT_N_SHRINKAGE" in reg_rules
    assert "SILENT_ENDPOINT_SHRINKAGE" in reg_rules
    assert "SILENT_METHOD_SWITCH" in reg_rules

    # Visual intent hints auto-inference (strictly valid Danqing recipe IDs)
    hints = bio_oracles.infer_visual_intent_hints(res_dir)
    assert any(h["recipe_id"] in {"multivariate_forest_ablation", "dual_track_paired_forest"} for h in hints)


def test_v3_1_f2_dual_track_fix_and_three_new_killer_oracles(tmp_path: Path) -> None:
    # 1. F2 Fix: >250-row table with TrackA_NoMitotic + TrackB_WithMitotic and outcome=Mitotic_Sig5 -> 0 false positives!
    f2_dir = tmp_path / "f2_dual"
    f2_dir.mkdir()
    lines = ["tier\tcohort\toutcome\ttrack\tbeta_interaction\tp_value\tbh_fdr\tglobal_bh_fdr"]
    for i in range(160):
        out_name = "Mitotic_Sig5" if i % 5 == 0 else "CAD"
        lines.append(f"T1\tC{i}\t{out_name}\tTrackA_NoMitotic\t-0.02\t0.25\t0.32\t0.70")
    for i in range(145):
        lines.append(f"T1\tC{i}\tCAD\tTrackB_WithMitotic\t-0.01\t0.35\t0.42\t0.80")
    (f2_dir / "dual_track_models.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    rep_f2 = bio_oracles.audit_bio_tables(
        f2_dir, causal_dag=[{"edge_type": "mediator", "mediator_node": "Mitotic_Sig5"}]
    )
    assert "MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK" not in {d["rule"] for d in rep_f2["defects"]}

    # True single-track mediator adjustment (only TrackB_WithMitotic, no unadjusted track) -> CRITICAL
    f2_bad = tmp_path / "f2_single"
    f2_bad.mkdir()
    (f2_bad / "single_track.tsv").write_text(
        "outcome\ttrack\tbeta\tp_value\tbh_fdr\nCAD\tTrackB_WithMitotic\t-0.01\t0.40\t0.50\n",
        encoding="utf-8",
    )
    rep_f2_bad = bio_oracles.audit_bio_tables(
        f2_bad, causal_dag=[{"edge_type": "mediator", "mediator_node": "Mitotic_Sig5"}]
    )
    assert "MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK" in {d["rule"] for d in rep_f2_bad["defects"]}

    # 2. POSITIVE_CONTROL_SIGN_INVERSION + CALIBRATION_FAILED
    pc_dir = tmp_path / "pos_ctrl"
    pc_dir.mkdir()
    (pc_dir / "velocity_tests.tsv").write_text(
        "target_name\tn_donors\tdonor_mean_excess_velovi\tdonor_t_p_velovi\tfdr_bh_t_velovi\t"
        "donor_mean_excess_dpt\tdonor_t_p_dpt\tfdr_bh_t_dpt\n"
        "GCM1\t5\t-0.0218\t0.0021\t0.0257\t0.0322\t0.0040\t0.0324\n"
        "PosSync4_concordance\t2\t-1.6277\t0.0018\t0.0222\t2.721\t0.0005\t0.0035\n",
        encoding="utf-8",
    )
    rep_pc = bio_oracles.audit_bio_tables(pc_dir)
    assert rep_pc["status"] == "BIO-TABLES-REJECTED"
    assert "POSITIVE_CONTROL_SIGN_INVERSION" in {d["rule"] for d in rep_pc["defects"]}
    assert rep_pc["calibration_failed_engines"] == ["velovi"]

    # 3. UNADJUSTED_VS_ADJUSTED_CHERRY_PICK
    ch_dir = tmp_path / "cherry"
    ch_dir.mkdir()
    (ch_dir / "depmap_efnb2.tsv").write_text(
        "dependency_gene\ttrack\twelch_p\tadj_beta_low_vs_high\tp_value\tbh_fdr\tglobal_bh_fdr\n"
        "CAD\tTrackA_NoMitotic\t0.0107\t-0.063\t0.3385\t0.5985\t0.8797\n"
        "EPHB4\tTrackA_NoMitotic\t0.873\t0.003\t0.877\t0.877\t0.932\n",
        encoding="utf-8",
    )
    rep_ch = bio_oracles.audit_bio_tables(ch_dir)
    assert "UNADJUSTED_VS_ADJUSTED_CHERRY_PICK" in {d["rule"] for d in rep_ch["defects"]}
    assert any(h["entity"] == "CAD" and h["warning_tag"] == "FORBIDDEN_UNADJUSTED_HEADLINE" for h in rep_ch["forbidden_unadjusted_headlines"])

    # 4. LOCAL_VS_GLOBAL_FDR_DRIFT
    lg_dir = tmp_path / "fdr_drift"
    lg_dir.mkdir()
    (lg_dir / "g2m_scores.tsv").write_text(
        "contrast\tg2m_score\tmean_diff\tp_value\tbh_fdr\tglobal_bh_fdr\n"
        "Axis4_High_vs_Zero\tMitotic_Drive_5\t0.0596\t0.0085\t0.0331\t0.0973\n"
        "CAD_EPHB4_DualPos_vs_DualZero\tHallmark_G2M_Checkpoint\t0.0269\t0.0028\t0.0172\t0.0785\n",
        encoding="utf-8",
    )
    rep_lg = bio_oracles.audit_bio_tables(lg_dir)
    assert "LOCAL_VS_GLOBAL_FDR_DRIFT" in {d["rule"] for d in rep_lg["defects"]}
    assert {e["entity"] for e in rep_lg["local_global_fdr_drifts"]} == {
        "Axis4_High_vs_Zero",
        "CAD_EPHB4_DualPos_vs_DualZero",
    }


def test_v3_gate_project_verdict_hardening_and_skill_budget(tmp_path: Path) -> None:
    # Hardened audit-verdict blocks 0 CLAIM citations when --ledger is supplied
    src = tmp_path / "clean.py"
    src.write_text("# UNIT_OF_INFERENCE: donor\nx = 1\n", encoding="utf-8")
    ledger = tmp_path / "CLAIMS_LEDGER.tsv"
    ledger.write_text(
        "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
        "C1\tt.tsv\t*\tv\tvalue\t1.0\t0.01\tdonor\tok\n",
        encoding="utf-8",
    )
    vacuous_v = tmp_path / "vacuous.md"
    vacuous_v.write_text(
        "## Fatal Flaws\nNone in `clean.py`.\n\n## Verification Evidence\nChecked `clean.py`.\n\n## Verdict\n**STATIC-CLEAN**.\n",
        encoding="utf-8",
    )
    av_out = tmp_path / "av.json"
    rc_av = gewu_cli.main(
        ["audit-verdict", "--verdict", str(vacuous_v), "--roots", str(tmp_path), "--ledger", str(ledger), "--output", str(av_out)]
    )
    assert rc_av == 1
    assert "VACUOUS_VERDICT_NO_CLAIM_GROUNDING" in {d["rule"] for d in json.loads(av_out.read_text())["defects"]}

    # Skill & rule context-budget check
    for rel in (
        "rules/AGENTS.md",
        "skills/gewu-core/SKILL.md",
        "skills/gewu-ideate/SKILL.md",
        "skills/gewu-tribunal/SKILL.md",
    ):
        assert (REPO_ROOT / rel).stat().st_size <= 3500, f"{rel} exceeded 3500 B"
