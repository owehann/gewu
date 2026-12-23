#!/usr/bin/env python3
"""Antigravity `run_workflow` Bicameral Council Orchestrator (`bicameral_council.py`).

Runs strictly isolated, schema-enforced multi-seat audits & frontier discovery across:
  - Forensic Verification Chamber (`V1..V10`, convergence / verification floor)
  - Frontier Discovery Chamber (`F1..F10`, divergence / Platt Strong Inference)

Key Engineering Guarantees:
  1. Adaptive escalation tiers: `T1` (3+3), `T2` (10 single-chamber), `T3` (10+10 = 20).
  2. Waves of 5 (`parallel`) + `with_budget(max_tokens, max_agents, max_seconds)`.
  3. Fault-isolated `safe_seat`: catches `Exception` (with `except BudgetExceeded: raise`
     FIRST and strictly ZERO `except BaseException` / `except asyncio.CancelledError`),
     writing atomic per-seat JSON before serial post-wave SQLite ingestion.
  4. Automatic Anti-Early-Stop Continuation Sweep Loop (`max_sweeps=3`): verifies 100%
     surface chunk + tail-half anchor coverage via `council_fsm.py` before routing.
  5. Zero-LLM 4-bucket routing (`CONSENSUS` / `CONFLICT` / `SINGLETON_OUTLIER` /
     `UNCOVERED_SURFACE`) followed by targeted Round-2 `pro` Cross-Examination ONLY on
     `CONFLICT` + `SINGLETON_OUTLIER`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from council_fsm import (  # noqa: E402
    get_council_status,
    ingest_seat_receipt,
    init_run,
    mint_work_orders,
    verify_exhaustive_coverage,
)
from council_router import detect_cross_file_version_drift, route_council_round  # noqa: E402
from surface_indexer import build_surface_manifest, partition_slices  # noqa: E402


FORENSIC_SEATS: List[Dict[str, Any]] = [
    {"seat_id": "V1", "chamber": "forensic", "role": "Assay Physics & Probe Chemistry Verifier", "model": "flash", "exploration_active": True},
    {"seat_id": "V2", "chamber": "forensic", "role": "Biostatistics & Independent Recomputation Auditor", "model": "pro", "exploration_active": True},
    {"seat_id": "V3", "chamber": "forensic", "role": "Causal Inference & Confounding Auditor", "model": "pro", "exploration_active": True},
    {"seat_id": "V4", "chamber": "forensic", "role": "Upstream Single-Cell & Spatial QC Lineage Auditor", "model": "pro", "exploration_active": False},
    {"seat_id": "V5", "chamber": "forensic", "role": "Clinical SOC & Pathology Reality Verifier", "model": "pro", "exploration_active": False},
    {"seat_id": "V6", "chamber": "forensic", "role": "Wet-Lab SOP & Experimental Control Verifier", "model": "flash", "exploration_active": False},
    {"seat_id": "V7", "chamber": "forensic", "role": "External Cohort & Literature Attribution Auditor", "model": "flash", "exploration_active": False},
    {"seat_id": "V8", "chamber": "forensic", "role": "Cold-Read Editor & Visual Narrative Auditor", "model": "pro", "exploration_active": False},
    {"seat_id": "V9", "chamber": "forensic", "role": "Governance, Hash Provenance & Entailment Auditor", "model": "flash", "exploration_active": False},
    {"seat_id": "V10", "chamber": "forensic", "role": "Anti-False-Positive Cross-Examination Arbiter", "model": "pro", "exploration_active": True},
]

FRONTIER_SEATS: List[Dict[str, Any]] = [
    {"seat_id": "F1", "chamber": "frontier", "role": "Anomaly & Extreme Outlier Mechanist", "model": "pro"},
    {"seat_id": "F2", "chamber": "frontier", "role": "Statistical Physics & Optimal Transport Theorist", "model": "pro"},
    {"seat_id": "F3", "chamber": "frontier", "role": "Causal Identification & Quasi-Experiment Designer", "model": "pro"},
    {"seat_id": "F4", "chamber": "frontier", "role": "Assay Biophysics & Measurement Calibration Specialist", "model": "flash"},
    {"seat_id": "F5", "chamber": "frontier", "role": "Cross-Species & Clinical Translation Strategist", "model": "pro"},
    {"seat_id": "F6", "chamber": "frontier", "role": "Multi-Scale Spatial Systems Modeler", "model": "pro"},
    {"seat_id": "F7", "chamber": "frontier", "role": "Null-Result & Paradigm Inversion Strategist", "model": "pro"},
    {"seat_id": "F8", "chamber": "frontier", "role": "Minimal Wet-Lab Crucial-Experiment Architect", "model": "flash"},
    {"seat_id": "F9", "chamber": "frontier", "role": "Adversarial Baseline & Null-Model Architect", "model": "flash"},
    {"seat_id": "F10", "chamber": "frontier", "role": "CNS Paradigm & 3-Route Story Architect", "model": "pro"},
]

SEAT_RECEIPT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "required": [
        "seat_id",
        "chamber",
        "model_tier",
        "chunk_attestations",
        "tool_checks_executed",
        "findings",
    ],
    "properties": {
        "seat_id": {"type": "string"},
        "chamber": {"type": "string", "enum": ["forensic", "frontier"]},
        "model_tier": {"type": "string"},
        "chunk_attestations": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["chunk_id", "status", "anchor_proof"],
                "properties": {
                    "chunk_id": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["VERIFIED_CLEAN", "DEFECT_FOUND", "NOT_APPLICABLE_WITH_REASON"],
                    },
                    "anchor_proof": {"type": "string"},
                },
            },
        },
        "tool_checks_executed": {"type": "array", "items": {"type": "string"}},
        "recomputations": {"type": "array", "items": {"type": "object"}},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["severity", "file_line", "summary", "evidence_quote", "falsification_test"],
                "properties": {
                    "severity": {"type": "string", "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW"]},
                    "rule_code": {"type": "string"},
                    "entity": {"type": "string"},
                    "polarity": {"type": "string"},
                    "file_line": {"type": "string"},
                    "summary": {"type": "string"},
                    "evidence_quote": {"type": "string"},
                    "falsification_test": {"type": "string"},
                },
            },
        },
    },
}

CROSS_EXAM_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "required": ["cluster_key", "verdict", "rationale", "confirmed_severity", "acceptance_predicate"],
    "properties": {
        "cluster_key": {"type": "string"},
        "verdict": {
            "type": "string",
            "enum": ["CONFIRMED_DEFECT", "CONFIRMED_FRONTIER_INSIGHT", "KILLED_FALSE_POSITIVE"],
        },
        "rationale": {"type": "string"},
        "confirmed_severity": {"type": "string", "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW"]},
        "acceptance_predicate": {"type": "string"},
    },
}


def seat_json_schema() -> Dict[str, Any]:
    return json.loads(json.dumps(SEAT_RECEIPT_SCHEMA))


def select_active_seats(
    *,
    tier: str = "T3",
    workflow_mode: str = "freeze",
    chamber: str = "bicameral",
) -> List[Dict[str, Any]]:
    """Select active seats deterministically for T1 (6), T2 (10), or T3 (20)."""
    t = str(tier).upper()
    m = str(workflow_mode).lower()
    c = str(chamber).lower()

    if t == "T1":
        f_sub = [s for s in FORENSIC_SEATS if s["seat_id"] in {"V1", "V2", "V3"}]
        d_sub = [s for s in FRONTIER_SEATS if s["seat_id"] in {"F1", "F2", "F3"}]
        return f_sub + d_sub

    if t == "T2":
        if c == "frontier" or (c == "bicameral" and m == "exploration"):
            return list(FRONTIER_SEATS)
        return list(FORENSIC_SEATS)

    # T3: Full 20-seat Bicameral Council (in exploration mode, Forensic seats run Day-0 filters)
    if m == "exploration":
        return [s for s in FORENSIC_SEATS if s.get("exploration_active")] + list(FRONTIER_SEATS)
    return list(FORENSIC_SEATS) + list(FRONTIER_SEATS)


def build_seat_plan(
    manifest: Dict[str, Any],
    *,
    tier: str = "T3",
    workflow_mode: str = "freeze",
    chamber: str = "bicameral",
    wave_size: int = 5,
) -> Dict[str, Any]:
    """Build deterministic waves of isolated seat assignments covering 100% of chunks."""
    seats = select_active_seats(tier=tier, workflow_mode=workflow_mode, chamber=chamber)
    seat_ids = [s["seat_id"] for s in seats]
    slices = partition_slices(manifest, seat_ids=seat_ids, mode=workflow_mode)

    enriched_seats: List[Dict[str, Any]] = []
    for s in seats:
        sid = s["seat_id"]
        item = dict(s)
        item["slice"] = slices[sid]
        enriched_seats.append(item)

    ws = max(1, int(wave_size))
    waves = [enriched_seats[i : i + ws] for i in range(0, len(enriched_seats), ws)]
    return {
        "tier": tier,
        "workflow_mode": workflow_mode,
        "chamber": chamber,
        "seat_count": len(enriched_seats),
        "wave_size": ws,
        "wave_count": len(waves),
        "slices": slices,
        "waves": waves,
    }


def build_seat_prompt(
    seat: Dict[str, Any],
    *,
    project_dir: Path,
    workflow_mode: str,
    priors_summary: str = "",
) -> str:
    sid = seat["seat_id"]
    role = seat["role"]
    chamber = seat["chamber"]
    chunks = seat["slice"]["chunks"]
    chunk_lines = "\n".join(
        f"  - {c['chunk_id']} ({c['category']}, read L{c['line_start']}-L{c['line_end']}; MUST quote tail-half anchor from L{c['tail_start']}-L{c['line_end']})"
        if c.get("kind") != "binary"
        else f"  - {c['chunk_id']} (binary {c['category']}; MUST include sha256 prefix {c.get('expected_sha_prefix', '')})"
        for c in chunks
    )
    mode_rule = (
        "EXPLORATION MODE: Enforce ONLY the 3 Day-0 feasibility filters (physical/math conservation, "
        "anti-leakage/tautology, falsifiable null). Do NOT reject for small-N or missing wet-lab."
        if workflow_mode == "exploration" and chamber == "forensic"
        else "EXHAUSTIVE BLIND-BOX PROTOCOL: You MUST inspect 100% of every assigned chunk through to its final line."
    )
    extra = f"\nPositive 20K Exemplar Priors (read-only inspiration):\n{priors_summary}\n" if (priors_summary and chamber == "frontier") else ""
    return (
        f"Seat {sid} ({role}) | Chamber: {chamber} | Mode: {workflow_mode}\n"
        f"Project Root (STRICTLY READ-ONLY): {project_dir}\n"
        f"{mode_rule}\n"
        "ANTI-EARLY-STOPPING CONTRACT:\n"
        "1. You MUST return one `chunk_attestations` entry for EVERY chunk listed below.\n"
        "2. Each `anchor_proof` MUST be a verbatim >=8-char snippet from the TAIL HALF (`tail_start..line_end`) of that chunk on disk.\n"
        "3. Do NOT stop after finding 2-3 bugs; read through to the last line of every chunk.\n"
        "4. You may return `findings: []` cleanly when a chunk has zero genuine defects; never pad with boilerplate.\n"
        f"Assigned Chunks ({len(chunks)} total):\n{chunk_lines}\n"
        f"{extra}"
        "Call `finish` with valid JSON matching the exact schema."
    )


def build_sweep_prompt(
    seat_id: str,
    sweep_chunks: Sequence[Dict[str, Any]],
    *,
    project_dir: Path,
    sweep_round: int,
) -> str:
    chunk_lines = "\n".join(
        f"  - {c['chunk_id']} (L{c['line_start']}-L{c['line_end']}; tail anchor MUST come from L{c['tail_start']}-L{c['line_end']}; prior={c.get('rejection_reason') or 'UNCOVERED'})"
        for c in sweep_chunks
    )
    return (
        f"Exhaustive Continuation Sweep #{sweep_round} ({seat_id}) | Project Root (READ-ONLY): {project_dir}\n"
        "The FSM blocked adjudication because the chunks below lacked verified tail-half anchors.\n"
        "Inspect EVERY chunk listed below through its final line and return verbatim tail-half `anchor_proof` entries:\n"
        f"{chunk_lines}\n"
        "Call `finish` with valid JSON matching SEAT_RECEIPT_SCHEMA."
    )


async def run_council_workflow(
    *,
    project_dir: str,
    run_id: str,
    db_path: str,
    out_dir: str,
    tier: str = "T2",
    workflow_mode: str = "freeze",
    chamber: str = "bicameral",
    active_scope_config: Optional[str] = None,
    include_files: Optional[Sequence[str]] = None,
    chunk_lines: int = 250,
    wave_size: int = 5,
    max_sweeps: int = 3,
    max_tokens: int = 1_500_000,
    max_agents: int = 28,
    max_seconds: int = 1800,
) -> Dict[str, Any]:
    """Execute the full Bicameral Council inside Antigravity's `run_workflow` runtime."""
    # Antigravity workflow primitives (`agent`, `parallel`, `phase`, `log`, `with_budget`, `tokens_used`, `BudgetExceeded`)
    # are injected into globals by the `run_workflow` host process.
    _agent = globals()["agent"]
    _parallel = globals()["parallel"]
    _phase = globals()["phase"]
    _log = globals()["log"]
    _with_budget = globals()["with_budget"]
    _tokens_used = globals()["tokens_used"]
    _BudgetExceeded = globals()["BudgetExceeded"]

    proj = Path(project_dir).expanduser().resolve()
    out_root = Path(out_dir).expanduser().resolve()
    seats_dir = out_root / "seats"
    seats_dir.mkdir(parents=True, exist_ok=True)

    _phase("0. Surface Indexing & Hard FSM Init")
    manifest = build_surface_manifest(
        proj,
        active_scope_config=active_scope_config,
        chunk_lines=chunk_lines,
        include_files=include_files,
    )
    (out_root / "SURFACE_MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    plan = build_seat_plan(manifest, tier=tier, workflow_mode=workflow_mode, chamber=chamber, wave_size=wave_size)
    init_info = init_run(
        db_path,
        run_id=run_id,
        project_dir=proj,
        manifest=manifest,
        workflow_mode=workflow_mode,
        tier=tier,
        seat_assignments=plan["slices"],
    )
    drift_findings = detect_cross_file_version_drift(manifest, proj)
    _log(
        f"Indexed {manifest['total_files']} files / {manifest['total_chunks']} chunks; "
        f"cross-file drift hits={len(drift_findings)}; carryover_tickets={len(init_info['carryover_open_tickets'])}"
    )

    async def _execute_with_budget(scope: Any) -> Dict[str, Any]:
        async def safe_seat(seat: Dict[str, Any], prompt_text: str, sweep_round: int = 0) -> Dict[str, Any]:
            sid = seat["seat_id"]
            try:
                res = await _agent(
                    prompt_text,
                    schema=SEAT_RECEIPT_SCHEMA,
                    role=f"{sid}: {seat['role']}",
                    model=seat.get("model", "flash"),
                )
            except _BudgetExceeded:
                raise
            except Exception as exc:
                res = {
                    "seat_id": sid,
                    "chamber": seat.get("chamber", "forensic"),
                    "model_tier": seat.get("model", "flash"),
                    "chunk_attestations": [],
                    "tool_checks_executed": [],
                    "findings": [],
                    "runtime_error": str(exc),
                }
            # Atomic per-seat JSON write before serial SQLite ingestion
            out_file = seats_dir / f"{sid}_sweep{sweep_round}.json"
            tmp_file = seats_dir / f".{sid}_sweep{sweep_round}.json.tmp"
            tmp_file.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp_file.replace(out_file)
            return res

        _phase("1. Blind-Box Isolated Waves (Round 1)")
        for w_idx, wave in enumerate(plan["waves"], 1):
            _log(f"Launching Wave {w_idx}/{len(plan['waves'])}: {[s['seat_id'] for s in wave]}")
            wave_results = await _parallel(
                wave,
                lambda s: safe_seat(
                    s,
                    build_seat_prompt(s, project_dir=proj, workflow_mode=workflow_mode),
                    sweep_round=0,
                ),
            )
            # Post-wave serial SQLite ingestion (distill_archetype.py pattern)
            for res in wave_results:
                ingest_seat_receipt(db_path, run_id, res, proj, sweep_round=0)

        _phase("1b. Exhaustive Coverage Verification & Anti-Early-Stop Sweep Loop")
        cov = verify_exhaustive_coverage(db_path, run_id, advance_state=True)
        sweep_round = 0
        while not cov["passed"] and sweep_round < int(max_sweeps):
            sweep_round += 1
            sq = cov["sweep_queue"]
            _log(f"Coverage {cov['coverage_pct']}% ({cov['uncovered_count']} uncovered) -> launching Sweep #{sweep_round}")
            # Split uncovered chunks into waves of up to 5 sweep seats
            bucket_size = max(1, (len(sq) + 4) // 5)
            sweep_groups = [sq[i : i + bucket_size] for i in range(0, len(sq), bucket_size)]
            sweep_specs = [
                {"seat_id": f"SWEEP_{sweep_round}_{i+1}", "chamber": "forensic", "role": "Exhaustive Coverage Sweep Verifier", "model": "flash", "chunks": grp}
                for i, grp in enumerate(sweep_groups)
            ]
            sweep_results = await _parallel(
                sweep_specs,
                lambda sp: safe_seat(
                    sp,
                    build_sweep_prompt(sp["seat_id"], sp["chunks"], project_dir=proj, sweep_round=sweep_round),
                    sweep_round=sweep_round,
                ),
            )
            for res in sweep_results:
                ingest_seat_receipt(db_path, run_id, res, proj, sweep_round=sweep_round)
            cov = verify_exhaustive_coverage(db_path, run_id, advance_state=True)

        _phase("2. Zero-LLM 4-Bucket Deterministic Routing")
        routed = route_council_round(db_path, run_id, proj)

        _phase("3. Targeted Round-2 Cross-Examination (CONFLICT + SINGLETON_OUTLIER)")
        exam_targets = list(routed.get("round2_cross_exam_queue") or []) + list(routed.get("singleton_verify_queue") or [])
        exam_results: List[Dict[str, Any]] = []
        if exam_targets and not routed.get("blocked_by_uncovered"):
            async def _cross_exam(rec: Dict[str, Any]) -> Dict[str, Any]:
                prompt_ce = (
                    f"Round-2 Cross-Examination Arbiter | Cluster: {rec['cluster_key']}\n"
                    f"Bucket: {rec['bucket']} | Seats: {rec['seat_ids']} | Project Root (READ-ONLY): {proj}\n"
                    f"Raw Evidence:\n{json.dumps(rec['items'], ensure_ascii=False, indent=2)[:8000]}\n"
                    "Verify directly on disk and call `finish` with CONFIRMED_DEFECT, CONFIRMED_FRONTIER_INSIGHT, or KILLED_FALSE_POSITIVE."
                )
                try:
                    return await _agent(
                        prompt_ce,
                        schema=CROSS_EXAM_SCHEMA,
                        role=f"Cross-Exam {rec['cluster_key'][:28]}",
                        model="pro",
                    )
                except _BudgetExceeded:
                    raise
                except Exception as exc:
                    return {
                        "cluster_key": rec["cluster_key"],
                        "verdict": "CONFIRMED_DEFECT",
                        "rationale": f"Cross-exam error (fail-closed retain): {exc}",
                        "confirmed_severity": rec.get("severity", "HIGH"),
                        "acceptance_predicate": "Manual verification required",
                    }

            exam_results = await _parallel(exam_targets[:10], _cross_exam)

        confirmed_for_tickets: List[Dict[str, Any]] = list(drift_findings)
        for rec in routed["buckets"]["CONSENSUS"]:
            confirmed_for_tickets.append(
                {
                    "severity": rec["severity"],
                    "target_path": rec["rel_path"],
                    "line_range": rec["line_anchor"],
                    "summary": rec["summary"],
                    "acceptance_predicate": rec["items"][0].get("falsification_test", ""),
                }
            )
        for ex in exam_results:
            if ex.get("verdict") == "CONFIRMED_DEFECT":
                confirmed_for_tickets.append(
                    {
                        "severity": ex.get("confirmed_severity", "HIGH"),
                        "target_path": ex["cluster_key"].split("#")[0],
                        "line_range": ex["cluster_key"],
                        "summary": ex.get("rationale", ""),
                        "acceptance_predicate": ex.get("acceptance_predicate", ""),
                    }
                )

        minted = mint_work_orders(db_path, run_id, confirmed_for_tickets, proj)
        status = get_council_status(db_path, run_id)
        summary = {
            "run_id": run_id,
            "workflow_mode": workflow_mode,
            "tier": tier,
            "coverage": cov,
            "routed_counts": {k: len(v) for k, v in routed["buckets"].items()},
            "cross_exam_count": len(exam_results),
            "drift_findings_count": len(drift_findings),
            "minted_tickets_count": len(minted),
            "fsm_status": status,
            "tokens": _tokens_used(scope),
        }
        (out_root / f"{run_id}_COUNCIL_SUMMARY.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return summary

    return await _with_budget(
        _execute_with_budget,
        max_tokens=max_tokens,
        max_agents=max_agents,
        max_seconds=max_seconds,
    )

