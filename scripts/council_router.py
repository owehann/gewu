#!/usr/bin/env python3
"""Zero-LLM deterministic 4-bucket council router & cross-file version drift detector.

Prevents synthesis collapse and majority-vote loss of critical/frontier singletons:
  1. CONSENSUS (`>=2` seats concur with aligned polarity) -> fast-track confirmed.
  2. CONFLICT (`>=2` seats clash on polarity/validity or Forensic vs Frontier) -> Round-2 pro Cross-Exam.
  3. SINGLETON_OUTLIER (`1` seat flags CRITICAL/HIGH or frontier insight) -> independent pro Verifier.
  4. UNCOVERED_SURFACE (any chunk missing tail-anchor proof) -> HARD BLOCK + sweep_queue.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from council_fsm import (
    _record_transition,
    connect_council_db,
    utc_now_iso,
    verify_exhaustive_coverage,
)

_LINE_NUM_RE = re.compile(r":L?(\d+)")
_VERSION_SCHEMA_OK_RE = re.compile(r"(?:^|[^A-Za-z0-9])(V\d+)_V(\d+)P(\d+)(?=$|[^A-Za-z0-9])", re.IGNORECASE)
_VERSION_INLINE_RE = re.compile(r"\b(V\d+)\s+v(\d+)\.(\d+)\b", re.IGNORECASE)


def _parse_file_line(file_line: str) -> Tuple[str, int]:
    raw = str(file_line or "").strip()
    m = _LINE_NUM_RE.search(raw)
    lnum = int(m.group(1)) if m else 0
    fpath = raw[: m.start()].strip() if m else raw
    fpath = fpath.lstrip("./")
    return fpath, lnum


def _canonical_cluster_key(finding: Dict[str, Any]) -> Tuple[str, str, int]:
    fpath, lnum = _parse_file_line(str(finding.get("file_line") or ""))
    line_bucket = (lnum // 50) * 50 if lnum > 0 else 0
    entity = re.sub(
        r"[^a-z0-9_]+",
        "_",
        str(finding.get("entity") or finding.get("claim_id") or finding.get("rule_code") or "general").strip().lower(),
    ).strip("_")
    return f"{fpath}#B{line_bucket}#{entity}", fpath, lnum


def _polarity_token(finding: Dict[str, Any]) -> str:
    pol = str(finding.get("polarity") or finding.get("verdict_tag") or "").strip().upper()
    if pol in {"CLEAN", "CONFIRMED_CLEAN", "FALSE_POSITIVE", "SUPPORT", "FRONTIER_UPGRADE", "PROMOTE"}:
        return "POSITIVE_OR_CLEAN"
    return "DEFECT_OR_CHALLENGE"


def route_council_round(
    db_path: Path | str,
    run_id: str,
    project_dir: Path | str,
) -> Dict[str, Any]:
    """Deterministically triage all validated Round-1 findings into 4 buckets."""
    cov = verify_exhaustive_coverage(db_path, run_id, advance_state=True)
    if not cov["passed"]:
        return {
            "run_id": run_id,
            "state": cov["state"],
            "blocked_by_uncovered": True,
            "coverage": cov,
            "buckets": {
                "CONSENSUS": [],
                "CONFLICT": [],
                "SINGLETON_OUTLIER": [],
                "UNCOVERED_SURFACE": cov["sweep_queue"],
            },
            "round2_cross_exam_queue": [],
            "singleton_verify_queue": [],
        }

    clusters: Dict[str, List[Dict[str, Any]]] = {}
    with connect_council_db(db_path) as conn:
        receipt_rows = conn.execute(
            "SELECT seat_id, chamber, model_tier, receipt_json FROM seat_receipts WHERE run_id = ? ORDER BY receipt_id",
            (run_id,),
        ).fetchall()
        for rr in receipt_rows:
            payload = json.loads(str(rr["receipt_json"]))
            seat_id = str(rr["seat_id"])
            chamber = str(rr["chamber"])
            for f in payload.get("validated_findings") or []:
                ckey, fpath, lnum = _canonical_cluster_key(f)
                enriched = dict(f)
                enriched["_seat_id"] = seat_id
                enriched["_chamber"] = chamber
                enriched["_rel_path"] = fpath
                enriched["_line_num"] = lnum
                enriched["_polarity"] = _polarity_token(f)
                clusters.setdefault(ckey, []).append(enriched)

        consensus: List[Dict[str, Any]] = []
        conflict: List[Dict[str, Any]] = []
        singleton: List[Dict[str, Any]] = []
        now = utc_now_iso()

        conn.execute("DELETE FROM routed_findings WHERE run_id = ?", (run_id,))

        for ckey in sorted(clusters.keys()):
            items = clusters[ckey]
            seat_ids = sorted({str(x["_seat_id"]) for x in items})
            chambers = {str(x["_chamber"]) for x in items}
            polarities = {str(x["_polarity"]) for x in items}
            severities = [str(x.get("severity") or "MEDIUM").upper() for x in items]
            top_sev = (
                "CRITICAL" if "CRITICAL" in severities
                else "HIGH" if "HIGH" in severities
                else "MEDIUM" if "MEDIUM" in severities
                else "LOW"
            )
            rel_path = str(items[0]["_rel_path"])
            line_anchor = str(items[0].get("file_line") or rel_path)
            summary = str(items[0].get("summary") or "")

            if len(seat_ids) >= 2 and (len(polarities) > 1 or len(chambers) > 1):
                bucket = "CONFLICT"
            elif len(seat_ids) >= 2:
                bucket = "CONSENSUS"
            else:
                if top_sev in {"CRITICAL", "HIGH"} or "frontier" in chambers:
                    bucket = "SINGLETON_OUTLIER"
                else:
                    # Low/medium singletons still kept in singleton bucket for transparent audit
                    bucket = "SINGLETON_OUTLIER"

            record = {
                "cluster_key": ckey,
                "bucket": bucket,
                "severity": top_sev,
                "rel_path": rel_path,
                "line_anchor": line_anchor,
                "seat_ids": seat_ids,
                "chambers": sorted(chambers),
                "polarities": sorted(polarities),
                "summary": summary,
                "items": items,
            }
            if bucket == "CONSENSUS":
                consensus.append(record)
            elif bucket == "CONFLICT":
                conflict.append(record)
            else:
                singleton.append(record)

            conn.execute(
                """
                INSERT INTO routed_findings (
                    run_id, bucket, cluster_key, severity, rel_path, line_anchor,
                    seat_ids_json, summary, payload_json, resolution_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    bucket,
                    ckey,
                    top_sev,
                    rel_path,
                    line_anchor,
                    json.dumps(seat_ids, ensure_ascii=False),
                    summary,
                    json.dumps(record, ensure_ascii=False),
                    "AUTO_CONFIRMED" if bucket == "CONSENSUS" else "NEEDS_ROUND2",
                    now,
                ),
            )

        rstate = str(conn.execute("SELECT state FROM council_runs WHERE run_id = ?", (run_id,)).fetchone()["state"])
        if rstate == "COVERAGE_VERIFIED":
            _record_transition(
                conn,
                run_id,
                "COVERAGE_VERIFIED",
                "ROUTED",
                f"Routed {len(consensus)} consensus, {len(conflict)} conflict, {len(singleton)} singleton",
            )
            rstate = "ROUTED"
        conn.commit()

    return {
        "run_id": run_id,
        "state": rstate,
        "blocked_by_uncovered": False,
        "coverage": cov,
        "buckets": {
            "CONSENSUS": consensus,
            "CONFLICT": conflict,
            "SINGLETON_OUTLIER": singleton,
            "UNCOVERED_SURFACE": [],
        },
        "round2_cross_exam_queue": conflict,
        "singleton_verify_queue": [
            s for s in singleton if s["severity"] in {"CRITICAL", "HIGH"} or "frontier" in s["chambers"]
        ],
    }


def detect_cross_file_version_drift(
    manifest: Dict[str, Any],
    project_dir: Path | str,
) -> List[Dict[str, Any]]:
    """Deterministically detect stale version citations in reports/blueprints vs locked manifests.

    Example: `V10_success.ok` locks `D22_V10_V3P2` (`V10 v3.2`) while active markdown
    blueprints or remediation reports still cite `V10 v3.1`.
    """
    root = Path(project_dir).expanduser().resolve()
    locked_versions: Dict[str, Tuple[int, int, str]] = {}

    files = manifest.get("files") or []
    # Pass 1: Extract authoritative highest locked version per family from .ok / lock / summary / script manifests
    for finfo in files:
        rel = str(finfo.get("rel_path") or "")
        low = Path(rel).name.lower()
        cat = str(finfo.get("category") or "")
        if not (low.endswith(".ok") or "assay_lock" in low or "summary" in low or cat == "scripts"):
            continue
        fp = (root / rel).resolve()
        if not fp.is_file():
            continue
        txt = fp.read_text(encoding="utf-8", errors="replace")
        for m in _VERSION_SCHEMA_OK_RE.finditer(txt):
            fam = m.group(1).upper()
            ver = (int(m.group(2)), int(m.group(3)))
            prev = locked_versions.get(fam)
            if prev is None or ver > (prev[0], prev[1]):
                locked_versions[fam] = (ver[0], ver[1], rel)
        # Also allow explicit header/docstring version lock in authoritative scripts (ignore historical comment lines)
        if cat == "scripts" or low.endswith(".ok"):
            for line in txt.splitlines():
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                for m in _VERSION_INLINE_RE.finditer(stripped):
                    fam = m.group(1).upper()
                    ver = (int(m.group(2)), int(m.group(3)))
                    prev = locked_versions.get(fam)
                    if prev is None or ver > (prev[0], prev[1]):
                        locked_versions[fam] = (ver[0], ver[1], rel)

    if not locked_versions:
        return []

    # Pass 2: Scan all active governance/notes/markdown docs for stale lower version mentions
    drifts: List[Dict[str, Any]] = []
    for finfo in files:
        rel = str(finfo.get("rel_path") or "")
        cat = str(finfo.get("category") or "")
        if cat not in {"governance", "notes"} and not rel.lower().endswith(".md"):
            continue
        fp = (root / rel).resolve()
        if not fp.is_file():
            continue
        for lnum, line in enumerate(fp.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for m in _VERSION_INLINE_RE.finditer(line):
                fam = m.group(1).upper()
                if fam not in locked_versions:
                    continue
                maj, minor = int(m.group(2)), int(m.group(3))
                lmaj, lmin, lsrc = locked_versions[fam]
                if (maj, minor) < (lmaj, lmin):
                    drifts.append(
                        {
                            "rule_code": "CROSS_FILE_VERSION_DRIFT",
                            "severity": "HIGH",
                            "file_line": f"{rel}:L{lnum}",
                            "rel_path": rel,
                            "line": lnum,
                            "family": fam,
                            "found_version": f"{fam} v{maj}.{minor}",
                            "locked_version": f"{fam} v{lmaj}.{lmin}",
                            "locked_source": lsrc,
                            "evidence_quote": line.strip()[:220],
                            "summary": f"Stale {fam} v{maj}.{minor} cited at {rel}:L{lnum} while {lsrc} locks {fam} v{lmaj}.{lmin}",
                        }
                    )
    return drifts
