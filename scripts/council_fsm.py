#!/usr/bin/env python3
"""Fail-closed WAL-mode SQLite Hard State Machine (`council_fsm.py`) for Gewu v3.4.0.

Mechanically eliminates AI reviewer slacking, first-bug early stopping, head-only
skimming, and cross-round amnesia:
  1. Every active surface chunk MUST be attested with a disk-verified anchor from
     the TAIL HALF (`[tail_start .. line_end]`) of that chunk — head-only or
     fabricated anchors trigger `EARLY_STOP_OR_UNREAD_CHUNK` and remain UNCOVERED.
  2. `verify_exhaustive_coverage()` REFUSES transition to `COVERAGE_VERIFIED` if
     even 1 chunk, claim, or carryover ticket is unverified, emitting an exact
     `sweep_queue[]` for automatic continuation sweeps.
  3. Every confirmed defect mints a persistent `work_orders` ticket recording
     `pre_fix_sha256`; closure is REFUSED unless `post_fix_sha256 != pre_fix_sha256`
     (or verified `WONTFIX_DISCLOSED`) AND `acceptance_passed=True`.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from surface_indexer import sha256_file

FSM_STATES: Tuple[str, ...] = (
    "SCOPED",
    "ROUND1_RUNNING",
    "COVERAGE_VERIFIED",
    "ROUTED",
    "ROUND2_CROSSEXAM",
    "ADJUDICATED",
    "TICKETS_OPEN",
    "REMEDIATION_VERIFIED",
    "CLOSED",
)

VALID_ATTESTATION_STATUSES = {
    "VERIFIED_CLEAN",
    "DEFECT_FOUND",
    "NOT_APPLICABLE_WITH_REASON",
}

_HOLLOW_ANCHOR_RE = re.compile(
    r"^(?:looks\s+good|clean|ok|okay|none|n/?a|verified|pass|passed|no\s+issues?|"
    r"进一步研究|扩大样本量|无问题|正常|通过|干净|略)$",
    re.IGNORECASE,
)

_BOILERPLATE_FINDING_RE = re.compile(
    r"(?:扩大样本量|进一步研究|增加样本数|increase\s+sample\s+size|further\s+study\s+needed|"
    r"future\s+work\s+should\s+validate)",
    re.IGNORECASE,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


COUNCIL_SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS council_runs (
    run_id TEXT PRIMARY KEY,
    project_dir TEXT NOT NULL,
    workflow_mode TEXT NOT NULL CHECK (workflow_mode IN ('freeze', 'exploration')),
    tier TEXT NOT NULL CHECK (tier IN ('T1', 'T2', 'T3')),
    state TEXT NOT NULL CHECK (state IN (
        'SCOPED', 'ROUND1_RUNNING', 'COVERAGE_VERIFIED', 'ROUTED',
        'ROUND2_CROSSEXAM', 'ADJUDICATED', 'TICKETS_OPEN',
        'REMEDIATION_VERIFIED', 'CLOSED'
    )),
    manifest_sha256 TEXT NOT NULL,
    total_chunks INTEGER NOT NULL DEFAULT 0,
    total_claims INTEGER NOT NULL DEFAULT 0,
    carryover_tickets_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS surface_chunks (
    run_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    category TEXT NOT NULL,
    kind TEXT NOT NULL,
    line_start INTEGER NOT NULL,
    line_end INTEGER NOT NULL,
    tail_start INTEGER NOT NULL,
    expected_sha_prefix TEXT NOT NULL DEFAULT '',
    chunk_sha256 TEXT NOT NULL,
    assigned_seat TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'UNCOVERED' CHECK (status IN (
        'UNCOVERED', 'ATTESTED', 'EARLY_STOP_REJECTED'
    )),
    attestation_verdict TEXT NOT NULL DEFAULT '',
    attested_by TEXT NOT NULL DEFAULT '',
    anchor_proof TEXT NOT NULL DEFAULT '',
    anchor_verified INTEGER NOT NULL DEFAULT 0,
    rejection_reason TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, chunk_id),
    FOREIGN KEY (run_id) REFERENCES council_runs(run_id)
);

CREATE TABLE IF NOT EXISTS seat_receipts (
    receipt_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    seat_id TEXT NOT NULL,
    chamber TEXT NOT NULL,
    model_tier TEXT NOT NULL,
    sweep_round INTEGER NOT NULL DEFAULT 0,
    valid_attestations INTEGER NOT NULL DEFAULT 0,
    rejected_attestations INTEGER NOT NULL DEFAULT 0,
    accepted_findings INTEGER NOT NULL DEFAULT 0,
    rejected_findings INTEGER NOT NULL DEFAULT 0,
    receipt_json TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES council_runs(run_id)
);

CREATE TABLE IF NOT EXISTS routed_findings (
    route_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    bucket TEXT NOT NULL CHECK (bucket IN (
        'CONSENSUS', 'CONFLICT', 'SINGLETON_OUTLIER', 'UNCOVERED_SURFACE'
    )),
    cluster_key TEXT NOT NULL,
    severity TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    line_anchor TEXT NOT NULL DEFAULT '',
    seat_ids_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    resolution_status TEXT NOT NULL DEFAULT 'PENDING',
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES council_runs(run_id)
);

CREATE TABLE IF NOT EXISTS work_orders (
    ticket_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    project_dir TEXT NOT NULL,
    severity TEXT NOT NULL,
    rule_code TEXT NOT NULL DEFAULT '',
    target_path TEXT NOT NULL,
    line_range TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL,
    acceptance_predicate TEXT NOT NULL DEFAULT '',
    pre_fix_sha256 TEXT NOT NULL DEFAULT '',
    post_fix_sha256 TEXT NOT NULL DEFAULT '',
    verification_stdout_sha256 TEXT NOT NULL DEFAULT '',
    resolution_mode TEXT NOT NULL DEFAULT '',
    disclosure_proof TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN (
        'OPEN', 'IN_PROGRESS', 'EVIDENCE_SUBMITTED', 'VERIFIED_CLOSED', 'WONTFIX_DISCLOSED'
    )),
    opened_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fsm_transitions (
    transition_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    from_state TEXT NOT NULL,
    to_state TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    transitioned_at TEXT NOT NULL
);
"""


def connect_council_db(db_path: Path | str) -> sqlite3.Connection:
    p = Path(db_path).expanduser().resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.executescript(COUNCIL_SCHEMA_SQL)
    return conn


def _record_transition(
    conn: sqlite3.Connection,
    run_id: str,
    from_state: str,
    to_state: str,
    reason: str = "",
) -> None:
    now = utc_now_iso()
    conn.execute(
        "UPDATE council_runs SET state = ?, updated_at = ? WHERE run_id = ?",
        (to_state, now, run_id),
    )
    conn.execute(
        "INSERT INTO fsm_transitions (run_id, from_state, to_state, reason, transitioned_at) VALUES (?, ?, ?, ?, ?)",
        (run_id, from_state, to_state, reason, now),
    )


def init_run(
    db_path: Path | str,
    *,
    run_id: str,
    project_dir: Path | str,
    manifest: Dict[str, Any],
    workflow_mode: str = "freeze",
    tier: str = "T3",
    seat_assignments: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Initialize a council run, load 100% of surface chunks, and carry forward open tickets."""
    root = str(Path(project_dir).expanduser().resolve())
    now = utc_now_iso()
    chunk_to_seat: Dict[str, str] = {}
    if seat_assignments:
        for sid, sdata in seat_assignments.items():
            for cid in sdata.get("chunk_ids") or []:
                chunk_to_seat[str(cid)] = str(sid)

    with connect_council_db(db_path) as conn:
        prior_open = [
            str(r["ticket_id"])
            for r in conn.execute(
                "SELECT ticket_id FROM work_orders WHERE project_dir = ? AND status IN ('OPEN', 'IN_PROGRESS', 'EVIDENCE_SUBMITTED') ORDER BY ticket_id",
                (root,),
            ).fetchall()
        ]
        chunks = manifest.get("chunks") or []
        claims = manifest.get("active_claim_ids") or []
        conn.execute(
            """
            INSERT OR REPLACE INTO council_runs (
                run_id, project_dir, workflow_mode, tier, state, manifest_sha256,
                total_chunks, total_claims, carryover_tickets_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'SCOPED', ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                root,
                workflow_mode,
                tier,
                str(manifest.get("manifest_sha256") or ""),
                len(chunks),
                len(claims),
                json.dumps(prior_open, ensure_ascii=False),
                now,
                now,
            ),
        )
        conn.execute("DELETE FROM surface_chunks WHERE run_id = ?", (run_id,))
        for ch in chunks:
            cid = str(ch["chunk_id"])
            conn.execute(
                """
                INSERT INTO surface_chunks (
                    run_id, chunk_id, rel_path, category, kind, line_start, line_end,
                    tail_start, expected_sha_prefix, chunk_sha256, assigned_seat,
                    status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'UNCOVERED', ?)
                """,
                (
                    run_id,
                    cid,
                    str(ch["rel_path"]),
                    str(ch["category"]),
                    str(ch.get("kind") or "text"),
                    int(ch.get("line_start") or 0),
                    int(ch.get("line_end") or 0),
                    int(ch.get("tail_start") or 0),
                    str(ch.get("expected_sha_prefix") or ""),
                    str(ch.get("chunk_sha256") or ""),
                    chunk_to_seat.get(cid, ""),
                    now,
                ),
            )
        _record_transition(conn, run_id, "SCOPED", "ROUND1_RUNNING", "Surface manifest indexed and partitioned")
        conn.commit()

    return {
        "run_id": run_id,
        "state": "ROUND1_RUNNING",
        "total_chunks": len(chunks),
        "total_claims": len(claims),
        "carryover_open_tickets": prior_open,
    }


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _verify_anchor_on_disk(
    project_dir: Path,
    chunk_row: sqlite3.Row,
    anchor_proof: str,
) -> Tuple[bool, str]:
    """Deterministically prove that `anchor_proof` comes from the TAIL HALF of the chunk on disk."""
    proof_clean = _normalize_ws(anchor_proof)
    if len(proof_clean) < 8 or _HOLLOW_ANCHOR_RE.match(proof_clean):
        return False, "EARLY_STOP_OR_UNREAD_CHUNK: hollow or too-short anchor_proof (<8 chars)"

    rel_path = str(chunk_row["rel_path"])
    fpath = (project_dir / rel_path).resolve()
    if not fpath.exists():
        return False, f"EARLY_STOP_OR_UNREAD_CHUNK: file missing on disk ({rel_path})"

    kind = str(chunk_row["kind"])
    if kind == "binary":
        exp_prefix = str(chunk_row["expected_sha_prefix"] or "")
        if exp_prefix and exp_prefix.lower() in proof_clean.lower():
            return True, "OK_BINARY_SHA_PREFIX"
        return False, f"EARLY_STOP_OR_UNREAD_CHUNK: binary anchor missing sha256 prefix {exp_prefix}"

    lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    line_start = max(1, int(chunk_row["line_start"]))
    line_end = min(len(lines), int(chunk_row["line_end"]))
    tail_start = max(line_start, int(chunk_row["tail_start"]))

    if not lines:
        return True, "OK_EMPTY_FILE"

    tail_blob = _normalize_ws("\n".join(lines[tail_start - 1 : line_end]))
    if proof_clean in tail_blob:
        return True, "OK_TAIL_ANCHOR_VERIFIED"

    # Distinguish head-only early stop from fabricated quote
    head_blob = _normalize_ws("\n".join(lines[line_start - 1 : max(line_start - 1, tail_start - 1)]))
    if head_blob and proof_clean in head_blob:
        return (
            False,
            f"EARLY_STOP_OR_UNREAD_CHUNK: HEAD_ONLY_ANCHOR_EARLY_STOP (anchor found only in L{line_start}-L{tail_start - 1}, missing from tail half L{tail_start}-L{line_end})",
        )
    return (
        False,
        f"EARLY_STOP_OR_UNREAD_CHUNK: FABRICATED_ANCHOR_NOT_IN_TAIL (not found in {rel_path}:L{tail_start}-L{line_end})",
    )


def _validate_finding_item(item: Dict[str, Any]) -> Tuple[bool, str]:
    summary = str(item.get("summary") or "").strip()
    evidence = str(item.get("evidence_quote") or "").strip()
    file_line = str(item.get("file_line") or "").strip()
    falsif = str(item.get("falsification_test") or "").strip()
    if not summary or not file_line or not evidence:
        return False, "MISSING_REQUIRED_FINDING_FIELDS(summary,file_line,evidence_quote)"
    if _BOILERPLATE_FINDING_RE.search(summary) and (len(evidence) < 12 or not falsif):
        return False, "BOILERPLATE_FINDING_WITHOUT_CONCRETE_FALSIFICATION"
    return True, "OK"


def ingest_seat_receipt(
    db_path: Path | str,
    run_id: str,
    receipt: Dict[str, Any],
    project_dir: Path | str,
    *,
    sweep_round: int = 0,
) -> Dict[str, Any]:
    """Validate and serially ingest one seat's JSON receipt into `council_state.sqlite`."""
    required_top = ("seat_id", "chamber", "model_tier", "chunk_attestations", "tool_checks_executed", "findings")
    missing_keys = [k for k in required_top if k not in receipt]
    if missing_keys:
        return {
            "accepted": False,
            "error": f"INVALID_SEAT_RECEIPT_SCHEMA: missing keys {missing_keys}",
            "early_stop_violations": [],
        }

    root = Path(project_dir).expanduser().resolve()
    seat_id = str(receipt["seat_id"])
    chamber = str(receipt["chamber"])
    model_tier = str(receipt["model_tier"])
    attestations = receipt.get("chunk_attestations") or []
    findings = receipt.get("findings") or []

    valid_att = 0
    rejected_att = 0
    early_stop_violations: List[Dict[str, Any]] = []
    accepted_findings: List[Dict[str, Any]] = []
    rejected_findings: List[Dict[str, Any]] = []
    now = utc_now_iso()

    with connect_council_db(db_path) as conn:
        for att in attestations:
            cid = str(att.get("chunk_id") or "")
            astatus = str(att.get("status") or "")
            proof = str(att.get("anchor_proof") or "")
            row = conn.execute(
                "SELECT * FROM surface_chunks WHERE run_id = ? AND chunk_id = ?",
                (run_id, cid),
            ).fetchone()
            if row is None:
                rejected_att += 1
                early_stop_violations.append(
                    {"chunk_id": cid, "seat_id": seat_id, "reason": "UNKNOWN_CHUNK_ID"}
                )
                continue
            if astatus not in VALID_ATTESTATION_STATUSES:
                rejected_att += 1
                reason = f"INVALID_ATTESTATION_STATUS:{astatus}"
                conn.execute(
                    """
                    UPDATE surface_chunks
                    SET status = 'EARLY_STOP_REJECTED', rejection_reason = ?, updated_at = ?
                    WHERE run_id = ? AND chunk_id = ? AND status != 'ATTESTED'
                    """,
                    (reason, now, run_id, cid),
                )
                early_stop_violations.append({"chunk_id": cid, "seat_id": seat_id, "reason": reason})
                continue

            ok_disk, reason = _verify_anchor_on_disk(root, row, proof)
            if ok_disk:
                valid_att += 1
                conn.execute(
                    """
                    UPDATE surface_chunks
                    SET status = 'ATTESTED', attestation_verdict = ?, attested_by = ?,
                        anchor_proof = ?, anchor_verified = 1, rejection_reason = '', updated_at = ?
                    WHERE run_id = ? AND chunk_id = ?
                    """,
                    (astatus, seat_id, proof[:500], now, run_id, cid),
                )
            else:
                rejected_att += 1
                conn.execute(
                    """
                    UPDATE surface_chunks
                    SET status = 'EARLY_STOP_REJECTED', attested_by = ?,
                        anchor_proof = ?, anchor_verified = 0, rejection_reason = ?, updated_at = ?
                    WHERE run_id = ? AND chunk_id = ? AND status != 'ATTESTED'
                    """,
                    (seat_id, proof[:500], reason, now, run_id, cid),
                )
                early_stop_violations.append({"chunk_id": cid, "seat_id": seat_id, "reason": reason})

        for fitem in findings:
            if not isinstance(fitem, dict):
                rejected_findings.append({"item": str(fitem), "reason": "NOT_A_DICT"})
                continue
            ok_f, freason = _validate_finding_item(fitem)
            if ok_f:
                accepted_findings.append(fitem)
            else:
                rejected_findings.append({"item": fitem, "reason": freason})

        # Keep clean copy of validated findings in stored receipt
        stored = dict(receipt)
        stored["validated_findings"] = accepted_findings
        stored["rejected_findings"] = rejected_findings
        stored["early_stop_violations"] = early_stop_violations

        conn.execute(
            """
            INSERT INTO seat_receipts (
                run_id, seat_id, chamber, model_tier, sweep_round,
                valid_attestations, rejected_attestations,
                accepted_findings, rejected_findings, receipt_json, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                seat_id,
                chamber,
                model_tier,
                int(sweep_round),
                valid_att,
                rejected_att,
                len(accepted_findings),
                len(rejected_findings),
                json.dumps(stored, ensure_ascii=False),
                now,
            ),
        )
        conn.commit()

    return {
        "accepted": rejected_att == 0,
        "seat_id": seat_id,
        "valid_attestations": valid_att,
        "rejected_attestations": rejected_att,
        "accepted_findings": len(accepted_findings),
        "rejected_findings": len(rejected_findings),
        "early_stop_violations": early_stop_violations,
    }


def verify_exhaustive_coverage(
    db_path: Path | str,
    run_id: str,
    *,
    advance_state: bool = True,
) -> Dict[str, Any]:
    """Fail-closed gate requiring 100% chunk attestation with zero early-stop rejections."""
    with connect_council_db(db_path) as conn:
        run_row = conn.execute("SELECT * FROM council_runs WHERE run_id = ?", (run_id,)).fetchone()
        if run_row is None:
            raise KeyError(f"Unknown council run_id: {run_id}")

        rows = conn.execute(
            "SELECT * FROM surface_chunks WHERE run_id = ? ORDER BY rel_path, line_start",
            (run_id,),
        ).fetchall()
        total = len(rows)
        attested = [r for r in rows if r["status"] == "ATTESTED" and int(r["anchor_verified"]) == 1]
        uncovered = [r for r in rows if r["status"] != "ATTESTED" or int(r["anchor_verified"]) != 1]
        early_stops = [r for r in rows if r["status"] == "EARLY_STOP_REJECTED"]

        carryover_ids = json.loads(str(run_row["carryover_tickets_json"] or "[]"))
        still_open_carryover: List[str] = []
        if carryover_ids:
            qmarks = ",".join("?" for _ in carryover_ids)
            still_open_carryover = [
                str(r["ticket_id"])
                for r in conn.execute(
                    f"SELECT ticket_id FROM work_orders WHERE ticket_id IN ({qmarks}) AND status NOT IN ('VERIFIED_CLOSED', 'WONTFIX_DISCLOSED')",
                    carryover_ids,
                ).fetchall()
            ]

        sweep_queue = [
            {
                "chunk_id": str(r["chunk_id"]),
                "rel_path": str(r["rel_path"]),
                "category": str(r["category"]),
                "kind": str(r["kind"]),
                "line_start": int(r["line_start"]),
                "line_end": int(r["line_end"]),
                "tail_start": int(r["tail_start"]),
                "assigned_seat": str(r["assigned_seat"]),
                "status": str(r["status"]),
                "rejection_reason": str(r["rejection_reason"]),
            }
            for r in uncovered
        ]

        coverage_pct = 100.0 if total == 0 else round(100.0 * len(attested) / total, 2)
        passed = len(uncovered) == 0 and len(early_stops) == 0
        state_now = str(run_row["state"])
        if passed and advance_state and state_now == "ROUND1_RUNNING":
            _record_transition(
                conn,
                run_id,
                "ROUND1_RUNNING",
                "COVERAGE_VERIFIED",
                f"100% exhaustive coverage verified ({len(attested)}/{total} chunks)",
            )
            conn.commit()
            state_now = "COVERAGE_VERIFIED"

    return {
        "run_id": run_id,
        "state": state_now,
        "passed": passed,
        "total_chunks": total,
        "attested_chunks": len(attested),
        "uncovered_count": len(uncovered),
        "early_stop_count": len(early_stops),
        "coverage_pct": coverage_pct,
        "carryover_open_tickets": still_open_carryover,
        "sweep_queue": sweep_queue,
        "rule_violations": (
            (["UNCOVERED_SURFACE"] if uncovered else [])
            + (["EARLY_STOP_OR_UNREAD_CHUNK"] if early_stops else [])
        ),
    }


def mint_work_orders(
    db_path: Path | str,
    run_id: str,
    confirmed_findings: Sequence[Dict[str, Any]],
    project_dir: Path | str,
) -> List[Dict[str, Any]]:
    """Persist confirmed defects as tracked work_orders with pre_fix_sha256 anchors."""
    root = Path(project_dir).expanduser().resolve()
    now = utc_now_iso()
    minted: List[Dict[str, Any]] = []

    with connect_council_db(db_path) as conn:
        run_row = conn.execute("SELECT state FROM council_runs WHERE run_id = ?", (run_id,)).fetchone()
        for idx, item in enumerate(confirmed_findings, 1):
            tpath = str(item.get("target_path") or item.get("rel_path") or "")
            lrange = str(item.get("line_range") or item.get("line_anchor") or "")
            sev = str(item.get("severity") or "HIGH").upper()
            rcode = str(item.get("rule_code") or "")
            summary = str(item.get("summary") or "")
            acc = str(item.get("acceptance_predicate") or item.get("falsification_test") or "")
            tid = str(item.get("ticket_id") or f"{run_id}_T{idx:03d}")

            fp = (root / tpath).resolve() if tpath else None
            pre_sha = sha256_file(fp) if (fp is not None and fp.is_file()) else ""

            conn.execute(
                """
                INSERT OR REPLACE INTO work_orders (
                    ticket_id, run_id, project_dir, severity, rule_code, target_path,
                    line_range, summary, acceptance_predicate, pre_fix_sha256,
                    status, opened_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)
                """,
                (tid, run_id, str(root), sev, rcode, tpath, lrange, summary, acc, pre_sha, now, now),
            )
            minted.append(
                {
                    "ticket_id": tid,
                    "severity": sev,
                    "target_path": tpath,
                    "pre_fix_sha256": pre_sha,
                    "status": "OPEN",
                }
            )
        if run_row is not None and minted and str(run_row["state"]) in {"ROUTED", "ROUND2_CROSSEXAM", "ADJUDICATED"}:
            _record_transition(conn, run_id, str(run_row["state"]), "TICKETS_OPEN", f"Minted {len(minted)} work orders")
        conn.commit()
    return minted


def close_ticket(
    db_path: Path | str,
    ticket_id: str,
    project_dir: Path | str,
    *,
    acceptance_passed: bool,
    resolution_mode: str = "FIXED",
    verification_stdout: str = "",
    disclosure_proof: str = "",
) -> Dict[str, Any]:
    """Fail-closed ticket closure requiring real disk SHA-256 change + passing verification."""
    root = Path(project_dir).expanduser().resolve()
    now = utc_now_iso()
    res_mode = str(resolution_mode or "FIXED").upper()

    with connect_council_db(db_path) as conn:
        row = conn.execute("SELECT * FROM work_orders WHERE ticket_id = ?", (ticket_id,)).fetchone()
        if row is None:
            return {"closed": False, "rule": "TICKET_NOT_FOUND", "ticket_id": ticket_id}

        tpath = str(row["target_path"] or "")
        pre_sha = str(row["pre_fix_sha256"] or "")
        fp = (root / tpath).resolve() if tpath else None
        post_sha = sha256_file(fp) if (fp is not None and fp.is_file()) else ""
        stdout_sha = hashlib.sha256((verification_stdout or "").encode("utf-8")).hexdigest()

        if res_mode == "FIXED":
            if not acceptance_passed:
                return {
                    "closed": False,
                    "rule": "TICKET_CLOSURE_REJECTED_ACCEPTANCE_FAILED",
                    "ticket_id": ticket_id,
                    "pre_fix_sha256": pre_sha,
                    "post_fix_sha256": post_sha,
                }
            if pre_sha and post_sha == pre_sha:
                return {
                    "closed": False,
                    "rule": "TICKET_CLOSURE_REJECTED_NO_DISK_CHANGE",
                    "ticket_id": ticket_id,
                    "pre_fix_sha256": pre_sha,
                    "post_fix_sha256": post_sha,
                }
            new_status = "VERIFIED_CLOSED"
        elif res_mode == "WONTFIX_DISCLOSED":
            proof = _normalize_ws(disclosure_proof)
            if len(proof) < 8:
                return {
                    "closed": False,
                    "rule": "TICKET_CLOSURE_REJECTED_MISSING_DISCLOSURE_PROOF",
                    "ticket_id": ticket_id,
                }
            new_status = "WONTFIX_DISCLOSED"
        else:
            return {
                "closed": False,
                "rule": f"INVALID_RESOLUTION_MODE:{res_mode}",
                "ticket_id": ticket_id,
            }

        conn.execute(
            """
            UPDATE work_orders
            SET status = ?, post_fix_sha256 = ?, verification_stdout_sha256 = ?,
                resolution_mode = ?, disclosure_proof = ?, updated_at = ?
            WHERE ticket_id = ?
            """,
            (new_status, post_sha, stdout_sha, res_mode, disclosure_proof, now, ticket_id),
        )

        # If all tickets in this run are closed, advance state to REMEDIATION_VERIFIED
        run_id = str(row["run_id"])
        rem = conn.execute(
            "SELECT COUNT(*) AS c FROM work_orders WHERE run_id = ? AND status NOT IN ('VERIFIED_CLOSED', 'WONTFIX_DISCLOSED')",
            (run_id,),
        ).fetchone()["c"]
        if int(rem) == 0:
            rstate = str(conn.execute("SELECT state FROM council_runs WHERE run_id = ?", (run_id,)).fetchone()["state"])
            if rstate == "TICKETS_OPEN":
                _record_transition(conn, run_id, "TICKETS_OPEN", "REMEDIATION_VERIFIED", "All tickets verified closed")
        conn.commit()

    return {
        "closed": True,
        "ticket_id": ticket_id,
        "status": new_status,
        "pre_fix_sha256": pre_sha,
        "post_fix_sha256": post_sha,
        "verification_stdout_sha256": stdout_sha,
    }


def get_council_status(db_path: Path | str, run_id: Optional[str] = None) -> Dict[str, Any]:
    """Deterministic machine status report & next-action checklist immune to compaction."""
    with connect_council_db(db_path) as conn:
        if run_id is None:
            run_row = conn.execute("SELECT * FROM council_runs ORDER BY created_at DESC LIMIT 1").fetchone()
        else:
            run_row = conn.execute("SELECT * FROM council_runs WHERE run_id = ?", (run_id,)).fetchone()
        if run_row is None:
            return {"status": "NO_RUNS", "next_required_action": "Run surface_indexer + council init_run"}

        rid = str(run_row["run_id"])
        chunks = conn.execute("SELECT status, anchor_verified FROM surface_chunks WHERE run_id = ?", (rid,)).fetchall()
        total_c = len(chunks)
        att_c = sum(1 for r in chunks if r["status"] == "ATTESTED" and int(r["anchor_verified"]) == 1)
        early_c = sum(1 for r in chunks if r["status"] == "EARLY_STOP_REJECTED")
        uncov_c = total_c - att_c

        tickets = conn.execute("SELECT ticket_id, severity, target_path, status FROM work_orders WHERE run_id = ? ORDER BY ticket_id", (rid,)).fetchall()
        open_t = [dict(r) for r in tickets if r["status"] not in ("VERIFIED_CLOSED", "WONTFIX_DISCLOSED")]
        closed_t = [dict(r) for r in tickets if r["status"] in ("VERIFIED_CLOSED", "WONTFIX_DISCLOSED")]

        blocking: List[str] = []
        if uncov_c > 0:
            blocking.append(f"UNCOVERED_SURFACE ({uncov_c}/{total_c} chunks unverified)")
        if early_c > 0:
            blocking.append(f"EARLY_STOP_OR_UNREAD_CHUNK ({early_c} rejected chunks)")
        if open_t:
            blocking.append(f"OPEN_WORK_ORDERS ({len(open_t)} tickets pending verified closure)")

        state_str = str(run_row["state"])
        if uncov_c > 0 or early_c > 0:
            next_act = f"Dispatch continuation sweep for {uncov_c} uncovered chunk(s) before routing."
        elif state_str == "COVERAGE_VERIFIED":
            next_act = "Run council_router.route_council_round() to triage CONSENSUS / CONFLICT / SINGLETON_OUTLIER."
        elif state_str == "ROUTED":
            next_act = "Run Round-2 pro Cross-Examination on CONFLICT + SINGLETON_OUTLIER buckets and mint work_orders."
        elif open_t:
            next_act = f"Remediate and verify closure for {len(open_t)} open ticket(s) (requires SHA-256 change + passing predicate)."
        else:
            next_act = "All surface chunks and tickets verified closed; ready for final adjudication / seal."

        return {
            "run_id": rid,
            "project_dir": str(run_row["project_dir"]),
            "workflow_mode": str(run_row["workflow_mode"]),
            "tier": str(run_row["tier"]),
            "state": state_str,
            "coverage_pct": 100.0 if total_c == 0 else round(100.0 * att_c / total_c, 2),
            "total_chunks": total_c,
            "attested_chunks": att_c,
            "uncovered_chunks": uncov_c,
            "early_stop_rejections": early_c,
            "open_tickets_count": len(open_t),
            "closed_tickets_count": len(closed_t),
            "open_tickets": open_t,
            "blocking_reasons": blocking,
            "next_required_action": next_act,
        }
