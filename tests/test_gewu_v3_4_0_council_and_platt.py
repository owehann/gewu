"""Bidirectional TDD regression suite for Gewu v3.4.0:
  - Exhaustive surface indexing & zero-orphan chunk partitioning
  - Anti-Early-Stop tail-half anchor verification & sweep queue blocking
  - Zero-LLM 4-bucket council router & cross-file version drift detector
  - Fail-closed work_order ticket closure (SHA-256 disk change + acceptance)
  - Full-table zero-truncation Anomaly-First paradox scanner (4 classes)
  - Platt (1964) Strong Inference fail-closed registration & 20K frontier priors
  - 4-point EXPLORATION_UNSEALED_CANNOT_SEAL seal barrier
  - Bicameral workflow seat plan, naming firewall & safe exception AST check
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(SCRIPTS_DIR / "workflows") not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR / "workflows"))

import anomaly_scanner  # noqa: E402
import bicameral_council  # noqa: E402
import council_fsm  # noqa: E402
import council_router  # noqa: E402
import domain_kb  # noqa: E402
import evidence_pack  # noqa: E402
import gewu  # noqa: E402
import gewu_cli  # noqa: E402
import surface_indexer  # noqa: E402


def _make_sample_project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    (proj / "00_governance").mkdir(parents=True)
    (proj / "results").mkdir(parents=True)
    (proj / "99_archive_superseded").mkdir(parents=True)

    # 320-line script -> 2 chunks at chunk_lines=200 (L1-200 tail=100..200, L201-320 tail=260..320)
    lines = [f"x_{i} = {i}  # marker_line_{i:04d}" for i in range(1, 321)]
    (proj / "src" / "analysis.py").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Locked V10 v3.2 manifest + report with stale V10 v3.1 reference
    (proj / "00_governance" / "V10_success.ok").write_text(
        "V10_SCHEMA_VERSION=D22_V10_V3P2_S07_COMMOT_CONTRACT_LOCKED\n", encoding="utf-8"
    )
    (proj / "00_governance" / "BLUEPRINT_REPORT.md").write_text(
        "# Blueprint\nAwaiting V10 v3.1 reference lock.\nAll checks documented.\n", encoding="utf-8"
    )
    (proj / "00_governance" / "CLAIMS_LEDGER.tsv").write_text(
        "claim_id\tsource_table\trow_filter\tmetric_col\tagg\texpected_value\ttolerance\tunit_of_inference\tnotes\n"
        "C01\tresults/res.tsv\tgene=='G1'\tHR\tmean\t1.85\t0.01\tmouse\ttest claim\n",
        encoding="utf-8",
    )
    (proj / "results" / "res.tsv").write_text("gene\tHR\tbh_fdr\nG1\t1.85\t0.01\n", encoding="utf-8")
    # Legacy archive that MUST be skipped
    (proj / "99_archive_superseded" / "old.py").write_text("legacy = True\n", encoding="utf-8")
    return proj


def test_version_3_4_0_lockstep_and_subcommand_count() -> None:
    assert gewu.__version__ == "3.4.0"
    assert json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"] == "3.4.0"
    assert 'version = "3.4.0"' in (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "version: 3.4.0" in (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
    parser = gewu_cli.build_parser()
    sub_actions = [a for a in parser._actions if getattr(a, "choices", None) and isinstance(a.choices, dict)]
    assert len(sub_actions[0].choices) == 28


def test_surface_indexer_and_anti_early_stop_tail_anchor_gate(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    manifest = surface_indexer.build_surface_manifest(proj, chunk_lines=200)
    rels = {f["rel_path"] for f in manifest["files"]}
    assert "src/analysis.py" in rels
    assert "99_archive_superseded/old.py" not in rels
    assert "C01" in manifest["active_claim_ids"]

    slices = surface_indexer.partition_slices(manifest, seat_ids=["V1", "V2", "V9"])
    union_ids = {cid for s in slices.values() for cid in s["chunk_ids"]}
    assert union_ids == {c["chunk_id"] for c in manifest["chunks"]}

    db_p = tmp_path / "council_state.sqlite"
    council_fsm.init_run(db_p, run_id="RUN1", project_dir=proj, manifest=manifest, seat_assignments=slices)

    # 1) Bad seat: pastes head-only line-5 anchor for chunk L1-200 (tail is L100-200) AND skips remaining chunks
    bad_receipt = {
        "seat_id": "V2",
        "chamber": "forensic",
        "model_tier": "pro",
        "chunk_attestations": [
            {
                "chunk_id": "src/analysis.py#L1-L200",
                "status": "VERIFIED_CLEAN",
                "anchor_proof": "x_5 = 5  # marker_line_0005",
            }
        ],
        "tool_checks_executed": ["grep"],
        "findings": [],
    }
    ing_bad = council_fsm.ingest_seat_receipt(db_p, "RUN1", bad_receipt, proj)
    assert ing_bad["accepted"] is False
    assert any("HEAD_ONLY_ANCHOR_EARLY_STOP" in v["reason"] for v in ing_bad["early_stop_violations"])

    cov_bad = council_fsm.verify_exhaustive_coverage(db_p, "RUN1")
    assert cov_bad["passed"] is False
    assert "EARLY_STOP_OR_UNREAD_CHUNK" in cov_bad["rule_violations"]
    assert "UNCOVERED_SURFACE" in cov_bad["rule_violations"]
    assert len(cov_bad["sweep_queue"]) == manifest["total_chunks"]

    # Router MUST hard-block when uncovered chunks remain
    blocked_route = council_router.route_council_round(db_p, "RUN1", proj)
    assert blocked_route["blocked_by_uncovered"] is True
    assert len(blocked_route["buckets"]["UNCOVERED_SURFACE"]) == manifest["total_chunks"]

    # 2) Valid exhaustive sweep attesting 100% of chunks using true tail-half anchors
    all_atts = []
    for ch in manifest["chunks"]:
        fp = proj / ch["rel_path"]
        lines = fp.read_text(encoding="utf-8").splitlines()
        tail_line = lines[ch["tail_start"] - 1]
        # Ensure >= 8 chars from tail half
        proof = tail_line if len(tail_line.strip()) >= 8 else "\n".join(lines[ch["tail_start"] - 1 : ch["line_end"]])
        all_atts.append({"chunk_id": ch["chunk_id"], "status": "VERIFIED_CLEAN", "anchor_proof": proof})

    good_receipt = {
        "seat_id": "V2",
        "chamber": "forensic",
        "model_tier": "pro",
        "chunk_attestations": all_atts,
        "tool_checks_executed": ["python_recompute"],
        "findings": [
            {
                "severity": "CRITICAL",
                "entity": "hr_model",
                "polarity": "DEFECT",
                "file_line": "src/analysis.py:L290",
                "summary": "Unadjusted interaction at line 290",
                "evidence_quote": "x_290 = 290",
                "falsification_test": "Refit with covariate",
            }
        ],
    }
    ing_ok = council_fsm.ingest_seat_receipt(db_p, "RUN1", good_receipt, proj, sweep_round=1)
    assert ing_ok["accepted"] is True
    cov_ok = council_fsm.verify_exhaustive_coverage(db_p, "RUN1")
    assert cov_ok["passed"] is True
    assert cov_ok["coverage_pct"] == 100.0
    assert cov_ok["state"] == "COVERAGE_VERIFIED"


def test_council_router_4_buckets_drift_and_ticket_closure_guard(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    manifest = surface_indexer.build_surface_manifest(proj, chunk_lines=400)
    drifts = council_router.detect_cross_file_version_drift(manifest, proj)
    assert len(drifts) == 1
    assert drifts[0]["rule_code"] == "CROSS_FILE_VERSION_DRIFT"
    assert drifts[0]["found_version"] == "V10 v3.1"
    assert drifts[0]["locked_version"] == "V10 v3.2"

    db_p = tmp_path / "council_route.sqlite"
    council_fsm.init_run(db_p, run_id="RUN2", project_dir=proj, manifest=manifest)

    # Attest all chunks cleanly across two seats with CONSENSUS, CONFLICT, and SINGLETON_OUTLIER
    atts = []
    for ch in manifest["chunks"]:
        lines = (proj / ch["rel_path"]).read_text(encoding="utf-8").splitlines()
        proof = "\n".join(lines[ch["tail_start"] - 1 : ch["line_end"]])
        atts.append({"chunk_id": ch["chunk_id"], "status": "VERIFIED_CLEAN", "anchor_proof": proof})

    r1 = {
        "seat_id": "V2",
        "chamber": "forensic",
        "model_tier": "pro",
        "chunk_attestations": atts,
        "tool_checks_executed": ["r_recompute"],
        "findings": [
            {"severity": "CRITICAL", "entity": "bug_a", "polarity": "DEFECT", "file_line": "src/analysis.py:L10", "summary": "Bug A", "evidence_quote": "x_10", "falsification_test": "test A"},
            {"severity": "HIGH", "entity": "dispute_b", "polarity": "DEFECT", "file_line": "src/analysis.py:L120", "summary": "Dispute B defect", "evidence_quote": "x_120", "falsification_test": "test B"},
            {"severity": "CRITICAL", "entity": "solo_c", "polarity": "DEFECT", "file_line": "src/analysis.py:L300", "summary": "Solo C deep defect", "evidence_quote": "x_300", "falsification_test": "test C"},
        ],
    }
    r2 = {
        "seat_id": "V3",
        "chamber": "forensic",
        "model_tier": "pro",
        "chunk_attestations": [],
        "tool_checks_executed": ["py_check"],
        "findings": [
            {"severity": "CRITICAL", "entity": "bug_a", "polarity": "DEFECT", "file_line": "src/analysis.py:L15", "summary": "Bug A corroborated", "evidence_quote": "x_15", "falsification_test": "test A2"},
            {"severity": "HIGH", "entity": "dispute_b", "polarity": "CLEAN", "file_line": "src/analysis.py:L125", "summary": "Dispute B clean", "evidence_quote": "x_125", "falsification_test": "test B2"},
        ],
    }
    council_fsm.ingest_seat_receipt(db_p, "RUN2", r1, proj)
    council_fsm.ingest_seat_receipt(db_p, "RUN2", r2, proj)

    routed = council_router.route_council_round(db_p, "RUN2", proj)
    assert routed["blocked_by_uncovered"] is False
    assert len(routed["buckets"]["CONSENSUS"]) == 1
    assert len(routed["buckets"]["CONFLICT"]) == 1
    assert len(routed["buckets"]["SINGLETON_OUTLIER"]) == 1
    assert len(routed["round2_cross_exam_queue"]) == 1
    assert len(routed["singleton_verify_queue"]) == 1

    # Mint ticket & test fail-closed closure guard
    minted = council_fsm.mint_work_orders(
        db_p,
        "RUN2",
        [{"ticket_id": "T001", "severity": "CRITICAL", "target_path": "src/analysis.py", "summary": "Fix Bug A"}],
        proj,
    )
    assert minted[0]["status"] == "OPEN"

    # Must REJECT closure if file on disk did NOT change
    rej1 = council_fsm.close_ticket(db_p, "T001", proj, acceptance_passed=True, resolution_mode="FIXED")
    assert rej1["closed"] is False
    assert rej1["rule"] == "TICKET_CLOSURE_REJECTED_NO_DISK_CHANGE"

    # Modify file on disk, still REJECT if acceptance_passed=False
    (proj / "src" / "analysis.py").write_text("fixed = True\n", encoding="utf-8")
    rej2 = council_fsm.close_ticket(db_p, "T001", proj, acceptance_passed=False, resolution_mode="FIXED")
    assert rej2["closed"] is False
    assert rej2["rule"] == "TICKET_CLOSURE_REJECTED_ACCEPTANCE_FAILED"

    # Succeeds only when disk SHA changed AND acceptance_passed=True
    ok_close = council_fsm.close_ticket(db_p, "T001", proj, acceptance_passed=True, resolution_mode="FIXED", verification_stdout="pytest 100% pass")
    assert ok_close["closed"] is True
    assert ok_close["status"] == "VERIFIED_CLOSED"
    assert ok_close["post_fix_sha256"] != ok_close["pre_fix_sha256"]


def test_anomaly_scanner_zero_truncation_and_4_classes(tmp_path: Path) -> None:
    res_dir = tmp_path / "results"
    res_dir.mkdir()
    # 1) Universal null table with 250 rows (tests >200 zero-truncation) + extreme outlier at row 245
    rows_null = ["gene\tfdr_bh\tfold_vs_igg"]
    for i in range(1, 249):
        rows_null.append(f"G{i}\t0.45\t1.10")
    rows_null.append("Lcn2_TR7\t0.50\t70.62")
    rows_null.append("Fgf21_TR7\t0.50\t0.24")
    (res_dir / "t1_null_outlier.tsv").write_text("\n".join(rows_null) + "\n", encoding="utf-8")

    # 2) Cross-stratum rank reversal table
    rev_rows = [
        "ld_class,mouse_id,lipolysis_to_coat_ratio",
        "Micro_LD_4_15um,T-R-4,1.2873",
        "Micro_LD_4_15um,Res-2,1.1948",
        "Micro_LD_4_15um,Res-1,1.0235",
        "Micro_LD_4_15um,IgG-1,0.9834",
        "Macro_LD_ge15um,Res-1,1.1746",
        "Macro_LD_ge15um,IgG-1,0.9739",
        "Macro_LD_ge15um,Res-2,0.8821",
        "Macro_LD_ge15um,T-R-4,0.8489",
    ]
    (res_dir / "t2_reversal.csv").write_text("\n".join(rev_rows) + "\n", encoding="utf-8")

    # 3) Sub-additive interaction + spatial uniformity
    int_rows = [
        "pair,delta_w2,beta_int,p_int",
        "Cd274-Pdcd1,-128.208,326.340,0.0147",
    ]
    (res_dir / "t3_interaction.csv").write_text("\n".join(int_rows) + "\n", encoding="utf-8")

    uni_rows = [
        "gene,zone,combo_vs_igg",
        "redox_gsh_shield,Corona_0to6um,0.6458",
        "redox_gsh_shield,LipidFree_gt20um,0.6538",
    ]
    (res_dir / "t4_uniformity.csv").write_text("\n".join(uni_rows) + "\n", encoding="utf-8")

    scan = anomaly_scanner.scan_project_anomalies([res_dir])
    classes = set(scan["class_counts"].keys())
    assert "UNIVERSAL_NULL_OR_BASELINE_WIN" in classes
    assert "EXTREME_SUBJECT_OUTLIER_WITH_CONTRAST" in classes
    assert "CROSS_STRATUM_RANK_OR_POLARITY_REVERSAL" in classes
    assert "SPATIAL_UNIFORMITY_OR_SUBADDITIVE_INTERACTION" in classes

    # Negative control: clean table with significant FDR and no anomalies -> 0 hits
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    (clean_dir / "clean.tsv").write_text(
        "gene\tfdr_bh\tfold_vs_igg\nG1\t0.001\t1.8\nG2\t0.002\t1.5\n", encoding="utf-8"
    )
    clean_scan = anomaly_scanner.scan_project_anomalies([clean_dir])
    assert clean_scan["total_anomalies"] == 0


def test_platt_strong_inference_and_frontier_priors_cli(tmp_path: Path) -> None:
    db_p = tmp_path / "world.sqlite"
    # Verify default frontier_exemplar_priors.json passes SHA + zero-jargon gate
    out_priors = tmp_path / "priors_out.json"
    rc_p = domain_kb.main(["load-frontier-priors", "--output", str(out_priors)])
    assert rc_p == 0
    pr = json.loads(out_priors.read_text(encoding="utf-8"))
    assert pr["status"] == "PRIORS-VERIFIED"
    assert pr["priors_tag"] == "UNVERIFIED_EXTERNAL_PRIOR"

    # Bad Platt tree (missing CONSERVATIVE_NULL & Route C) MUST be rejected
    bad_tree = tmp_path / "bad_tree.json"
    bad_tree.write_text(
        json.dumps(
            {
                "tree_id": "TREE_BAD",
                "domain": "masld",
                "problem_statement": "Test",
                "hypotheses": [{"id": "H1", "category": "MECHANISTIC_OR_METHOD"}],
                "kill_tests": [],
                "routes": [{"route_type": "SAFE_FLOOR", "archetype": "ARCH1_MECHANISTIC", "title": "A"}],
            }
        ),
        encoding="utf-8",
    )
    rc_bad = domain_kb.main(["register-platt-tree", "--db", str(db_p), "--tree-json", str(bad_tree)])
    assert rc_bad == 1

    # Complete Platt tree MUST pass
    good_tree = tmp_path / "good_tree.json"
    good_tree.write_text(
        json.dumps(
            {
                "tree_id": "TREE_LBSOT",
                "domain": "masld_hcc",
                "problem_statement": "Test LB-SOT lipid-boundary transport vs UMI/batch confounders",
                "workflow_mode": "exploration",
                "hypotheses": [
                    {"id": "H1", "category": "MECHANISTIC_OR_METHOD", "summary": "Microvesicular FAO remodeling"},
                    {"id": "H3", "category": "ARTIFACT_CONFOUNDER", "summary": "UMI support cardinality"},
                    {"id": "H0", "category": "CONSERVATIVE_NULL", "summary": "Mouse-level FDR null"},
                ],
                "kill_tests": [
                    {
                        "test_id": "KT01",
                        "hypothesis_a": "H1",
                        "hypothesis_b": "H3",
                        "discriminating_observable": "Binomial UMI-thinned W2 delta",
                        "pred_under_a": "<50% attenuation",
                        "pred_under_b": ">50% attenuation",
                        "pred_under_null": "delta ~ 0",
                        "execution_tier": "DRYLAB_48H_KILL_TEST",
                        "kill_threshold": "attenuation > 50%",
                    }
                ],
                "routes": [
                    {"route_type": "SAFE_FLOOR", "archetype": "ARCH2_METHOD", "title": "LB-SOT method"},
                    {"route_type": "FRONTIER_LEAP", "archetype": "ARCH1_MECHANISTIC", "title": "Host gating mechanism"},
                    {"route_type": "PARADIGM_INVERSION", "archetype": "ARCH6_TECHNICAL_BRIEF", "title": "Negative benchmark"},
                ],
            }
        ),
        encoding="utf-8",
    )
    rc_ok = domain_kb.main(["register-platt-tree", "--db", str(db_p), "--tree-json", str(good_tree)])
    assert rc_ok == 0


def test_four_point_exploration_unsealed_cannot_seal_wall(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    frz_man = proj / "00_governance" / "FROZEN_MANIFEST.tsv"

    # Point 1: gewu freeze --workflow-mode exploration MUST fail-closed
    out_frz = tmp_path / "frz.json"
    rc_f = gewu_cli.main([
        "freeze", "--mode", "create", "--manifest", str(frz_man),
        "--root", str(proj), "--paths", "results/res.tsv",
        "--workflow-mode", "exploration", "--output", str(out_frz),
    ])
    assert rc_f == 1
    assert json.loads(out_frz.read_text(encoding="utf-8"))["rule"] == "EXPLORATION_UNSEALED_CANNOT_SEAL"

    # Point 2: export-evidence-pack --workflow-mode exploration --strict-frozen MUST fail
    bundle_p = tmp_path / "exp_bundle.json"
    rc_exp_strict = gewu_cli.main([
        "export-evidence-pack", "--project-dir", str(proj),
        "--workflow-mode", "exploration", "--strict-frozen", "--output", str(bundle_p),
    ])
    assert rc_exp_strict == 1

    # Export without --strict-frozen stamps workflow_mode=EXPLORATION_UNSEALED, seal_eligible=False
    rc_exp = gewu_cli.main([
        "export-evidence-pack", "--project-dir", str(proj),
        "--workflow-mode", "exploration", "--output", str(bundle_p),
    ])
    assert rc_exp == 0
    b_obj = json.loads(bundle_p.read_text(encoding="utf-8"))
    assert b_obj["workflow_mode"] == "EXPLORATION_UNSEALED"
    assert b_obj["seal_eligible"] is False

    # Point 3: verify-evidence-binding MUST reject EXPLORATION_UNSEALED bundle
    out_veb = tmp_path / "veb.json"
    rc_veb = gewu_cli.main([
        "verify-evidence-binding", "--bundle", str(bundle_p),
        "--repo-root", str(proj), "--output", str(out_veb),
    ])
    assert rc_veb == 1
    veb_rep = json.loads(out_veb.read_text(encoding="utf-8"))
    assert any(d.get("rule") == "EXPLORATION_UNSEALED_CANNOT_SEAL" for d in veb_rep.get("defects", []))

    # Point 4: gate-project --workflow-mode exploration never emits PROJECT-GATES-CLEAN / seal_eligible=True
    out_gp = tmp_path / "gp.json"
    gewu_cli.main([
        "gate-project", "--project-dir", str(proj),
        "--results-dir", str(proj / "results"),
        "--workflow-mode", "exploration", "--serial", "--output", str(out_gp),
    ])
    gp_rep = json.loads(out_gp.read_text(encoding="utf-8"))
    assert gp_rep["workflow_mode"] == "EXPLORATION_UNSEALED"
    assert gp_rep["seal_eligible"] is False
    assert gp_rep["status"] != "PROJECT-GATES-CLEAN"


def test_bicameral_workflow_plan_naming_and_safe_exceptions(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    manifest = surface_indexer.build_surface_manifest(proj, chunk_lines=200)

    p1 = bicameral_council.build_seat_plan(manifest, tier="T1", workflow_mode="freeze")
    p2 = bicameral_council.build_seat_plan(manifest, tier="T2", workflow_mode="freeze")
    p3 = bicameral_council.build_seat_plan(manifest, tier="T3", workflow_mode="freeze")
    assert p1["seat_count"] == 6
    assert p2["seat_count"] == 10
    assert p3["seat_count"] == 20
    assert p3["wave_count"] == 4

    # Section-17 naming firewall: ZERO "red-team" / "redteam" strings in bicameral_council.py
    src = (SCRIPTS_DIR / "workflows" / "bicameral_council.py").read_text(encoding="utf-8")
    assert "red-team" not in src.lower()
    assert "redteam" not in src.lower()

    # AST check: NEVER catch BaseException or CancelledError in bicameral_council.py
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            t_src = ast.unparse(node.type)
            assert "BaseException" not in t_src
            assert "CancelledError" not in t_src
