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

    # Visual intent hints auto-inference
    hints = bio_oracles.infer_visual_intent_hints(res_dir)
    assert any(h["recipe_id"] == "forest_plot" for h in hints)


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
