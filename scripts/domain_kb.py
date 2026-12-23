#!/usr/bin/env python3
"""
domain_kb.py — L0.5 Empirical Knowledge Condensation Engine and Optional Read-Only
InsightPro Adapter for Gewu (格物) Empirical Research OS (100% Python 3.9+ stdlib).
"""
# UNIT_OF_INFERENCE: domain_knowledge_card
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib import parse as urllib_parse

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import evidence_pack  # noqa: E402
import world_model  # noqa: E402

PROBLEM_ORIGINS: Tuple[str, ...] = (
    "biomedical_curated",
    "zotero_local",
    "literature_api",
    "insightpro_external",
)
PROBLEM_STATUSES: Tuple[str, ...] = (
    "OPEN",
    "PARTIALLY_ADDRESSED",
    "RESOLVED",
    "SUPERSEDED",
)
EVIDENCE_TIERS: Tuple[str, ...] = (
    "DESCRIPTIVE_OBSERVATIONAL",
    "ASSOCIATIVE_COHORT",
    "PREDICTIVE_VALIDATED",
    "CAUSAL_PERTURBED",
    "CLINICAL_PROSPECTIVE",
    "UNVERIFIED_EXTERNAL_PRIOR",
)
REPLICATION_STATUSES: Tuple[str, ...] = (
    "PENDING",
    "REPLICATED",
    "PARTIAL",
    "FALSIFIED",
    "NOT_EVALUABLE",
)
HYPOTHESIS_CATEGORIES: Tuple[str, ...] = (
    "MECHANISTIC_OR_METHOD",
    "ARTIFACT_CONFOUNDER",
    "CONSERVATIVE_NULL",
)
REFLECTION_STATUSES: Tuple[str, ...] = (
    "ELIGIBLE",
    "VETOED_SUB_ASSUMPTION",
    "VETOED_FALSIFIED_PRIOR",
    "REDUNDANT_CLUSTER_MERGED",
)
EVOLUTION_OPERATORS: Tuple[str, ...] = (
    "INITIAL",
    "GROUNDING",
    "COMBINATION",
    "SIMPLIFICATION",
    "OUT_OF_BOX",
)
DEBATE_OUTCOMES: Tuple[str, ...] = ("A_WIN", "B_WIN", "DRAW")

_SHORT_STOPWORDS: Set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "both", "but",
    "by", "can", "could", "did", "do", "does", "for", "from", "had", "has",
    "have", "how", "in", "into", "is", "it", "its", "may", "might", "more",
    "most", "no", "nor", "not", "of", "on", "or", "our", "out", "over", "per",
    "should", "so", "such", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "this", "those", "through", "to", "under", "up",
    "use", "used", "using", "via", "was", "we", "were", "what", "when",
    "where", "which", "who", "will", "with", "within", "without", "would",
}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json_out(data: Any, output_path: Optional[str]) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)


def _tokenize_fts(text: str) -> List[str]:
    """Tokenize ASCII words/numbers and Chinese character bigrams for SQLite FTS5."""
    return world_model.tokenize_fts(text)


def _parse_str_list(raw: Optional[str]) -> List[str]:
    txt = str(raw or "").strip()
    if not txt:
        return []
    if txt.startswith("["):
        parsed = json.loads(txt)
        if not isinstance(parsed, list):
            raise ValueError("JSON list expected for multi-value field")
        return [str(x).strip() for x in parsed if str(x).strip()]
    seen = set()
    items: List[str] = []
    for part in txt.split(","):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            items.append(cleaned)
    return items


def _ensure_kb_schema(conn: sqlite3.Connection) -> None:
    world_model.ensure_schema(conn)


def _refresh_fts(
    conn: sqlite3.Connection, entry_id: str, entry_kind: str, domain: str, content: str
) -> None:
    world_model.refresh_domain_kb_fts(conn, entry_id, entry_kind, domain, content)


def _resolve_insightpro_path(explicit_path: Optional[str]) -> Optional[Path]:
    candidate = (
        str(explicit_path or "").strip()
        or str(os.environ.get("GEWU_INSIGHTPRO_DB") or "").strip()
        or str(os.environ.get("INSIGHTPRO_LIBRARY_DB") or "").strip()
    )
    if not candidate:
        return None
    return Path(candidate).expanduser().resolve()


def _open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    """Open SQLite strictly in immutable read-only URI mode (zero WAL/SHM writes)."""
    quoted = urllib_parse.quote(str(db_path.resolve()))
    uri = f"file:{quoted}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _stringify_field(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, (list, tuple)):
        return "; ".join(str(x).strip() for x in val if str(x).strip())
    if isinstance(val, dict):
        return json.dumps(val, ensure_ascii=False, sort_keys=True)
    return str(val).strip()


# ---------------------------------------------------------------------------
# Subcommand: add-problem
# ---------------------------------------------------------------------------
def cmd_add_problem(args: argparse.Namespace) -> int:
    pid = str(args.problem_id or "").strip()
    domain = str(args.domain or "").strip()
    statement = str(args.statement or "").strip()
    if not pid or not domain or not statement:
        _write_json_out(
            {"status": "REJECTED", "error": "problem_id, domain, and statement must be non-empty"},
            args.output,
        )
        return 1

    dois = _parse_str_list(args.source_dois)
    dois_json = json.dumps(dois, ensure_ascii=False)
    now = _utc_now_iso()
    db_path = Path(args.db).resolve()
    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        conn.execute(
            """
            INSERT INTO domain_problems (
                problem_id, domain, statement, scope, source_origin,
                external_ref_id, source_dois_json, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(problem_id) DO UPDATE SET
                domain=excluded.domain,
                statement=excluded.statement,
                scope=excluded.scope,
                source_origin=excluded.source_origin,
                external_ref_id=excluded.external_ref_id,
                source_dois_json=excluded.source_dois_json,
                status=excluded.status
            """,
            (
                pid,
                domain,
                statement,
                str(args.scope or "").strip(),
                args.source_origin,
                str(args.external_ref_id or "").strip(),
                dois_json,
                args.status,
                now,
            ),
        )
        _refresh_fts(
            conn,
            pid,
            "problem",
            domain,
            " ".join([statement, str(args.scope or ""), " ".join(dois)]),
        )
        conn.commit()
    finally:
        conn.close()

    _write_json_out(
        {
            "status": "PROBLEM_RECORDED",
            "problem_id": pid,
            "domain": domain,
            "problem_status": args.status,
            "source_origin": args.source_origin,
            "source_dois": dois,
            "db": str(db_path),
        },
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: add-insight
# ---------------------------------------------------------------------------
def cmd_add_insight(args: argparse.Namespace) -> int:
    iid = str(args.insight_id or "").strip()
    domain = str(args.domain or "").strip()
    claim_text = str(args.claim_text or "").strip()
    boundary = str(args.applicability_boundary or "").strip()
    if not iid or not domain or not claim_text:
        _write_json_out(
            {"status": "REJECTED", "error": "insight_id, domain, and claim_text must be non-empty"},
            args.output,
        )
        return 1
    if not boundary:
        _write_json_out(
            {"status": "REJECTED", "error": "applicability_boundary must be non-empty"},
            args.output,
        )
        return 1

    problem_id = str(args.problem_id).strip() if args.problem_id else None
    dois = _parse_str_list(args.source_dois)
    dois_json = json.dumps(dois, ensure_ascii=False)
    now = _utc_now_iso()
    db_path = Path(args.db).resolve()
    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        if problem_id:
            prob_exists = conn.execute(
                "SELECT 1 FROM domain_problems WHERE problem_id = ?", (problem_id,)
            ).fetchone()
            if prob_exists is None:
                _write_json_out(
                    {"status": "REJECTED", "error": f"Referenced problem_id '{problem_id}' not found"},
                    args.output,
                )
                return 1
        conn.execute(
            """
            INSERT INTO domain_insights (
                insight_id, domain, problem_id, claim_text, mechanism,
                applicability_boundary, evidence_tier, confounder_risks,
                source_dois_json, cite_check_verified, source_origin,
                external_ref_id, local_replication_status, linked_blind_id,
                linked_claim_id, replication_notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?, '', ?, ?)
            ON CONFLICT(insight_id) DO UPDATE SET
                domain=excluded.domain,
                problem_id=excluded.problem_id,
                claim_text=excluded.claim_text,
                mechanism=excluded.mechanism,
                applicability_boundary=excluded.applicability_boundary,
                evidence_tier=excluded.evidence_tier,
                confounder_risks=excluded.confounder_risks,
                source_dois_json=excluded.source_dois_json,
                cite_check_verified=excluded.cite_check_verified,
                source_origin=excluded.source_origin,
                external_ref_id=excluded.external_ref_id,
                linked_blind_id=excluded.linked_blind_id,
                linked_claim_id=excluded.linked_claim_id,
                updated_at=excluded.updated_at
            """,
            (
                iid,
                domain,
                problem_id,
                claim_text,
                str(args.mechanism or "").strip(),
                boundary,
                args.evidence_tier,
                str(args.confounder_risks or "").strip(),
                dois_json,
                1 if args.cite_check_verified else 0,
                args.source_origin,
                str(args.external_ref_id or "").strip(),
                str(args.linked_blind_id or "").strip(),
                str(args.linked_claim_id or "").strip(),
                now,
                now,
            ),
        )
        _refresh_fts(
            conn,
            iid,
            "insight",
            domain,
            " ".join(
                [
                    claim_text,
                    str(args.mechanism or ""),
                    boundary,
                    str(args.confounder_risks or ""),
                    " ".join(dois),
                ]
            ),
        )
        conn.commit()
    finally:
        conn.close()

    _write_json_out(
        {
            "status": "INSIGHT_RECORDED",
            "insight_id": iid,
            "domain": domain,
            "problem_id": problem_id,
            "evidence_tier": args.evidence_tier,
            "cite_check_verified": bool(args.cite_check_verified),
            "source_origin": args.source_origin,
            "db": str(db_path),
        },
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: query
# ---------------------------------------------------------------------------
def _problem_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "entry_kind": "problem",
        "problem_id": row["problem_id"],
        "domain": row["domain"],
        "statement": row["statement"],
        "scope": row["scope"],
        "source_origin": row["source_origin"],
        "external_ref_id": row["external_ref_id"],
        "source_dois": json.loads(row["source_dois_json"] or "[]"),
        "status": row["status"],
        "created_at": row["created_at"],
    }


def _insight_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "entry_kind": "insight",
        "insight_id": row["insight_id"],
        "domain": row["domain"],
        "problem_id": row["problem_id"],
        "claim_text": row["claim_text"],
        "mechanism": row["mechanism"],
        "applicability_boundary": row["applicability_boundary"],
        "evidence_tier": row["evidence_tier"],
        "confounder_risks": row["confounder_risks"],
        "source_dois": json.loads(row["source_dois_json"] or "[]"),
        "cite_check_verified": bool(int(row["cite_check_verified"])),
        "source_origin": row["source_origin"],
        "external_ref_id": row["external_ref_id"],
        "local_replication_status": row["local_replication_status"],
        "linked_blind_id": row["linked_blind_id"],
        "linked_claim_id": row["linked_claim_id"],
        "replication_notes": row["replication_notes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def cmd_query(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.exists():
        _write_json_out({"status": "DB_MISSING", "db": str(db_path), "results": []}, args.output)
        return 1

    terms = _tokenize_fts(str(args.q or ""))
    kind = args.kind
    limit = max(1, int(args.limit))
    results: List[Dict[str, Any]] = []

    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        if terms:
            match_expr = " OR ".join(f'"{t}"' for t in terms)
            fts_rows = conn.execute(
                "SELECT entry_id, entry_kind, bm25(domain_kb_fts) AS rank "
                "FROM domain_kb_fts WHERE domain_kb_fts MATCH ? ORDER BY rank LIMIT ?",
                (match_expr, limit * 5),
            ).fetchall()
            for fr in fts_rows:
                ek = fr["entry_kind"]
                eid = fr["entry_id"]
                if kind != "all" and ek != kind:
                    continue
                if ek == "problem":
                    if args.evidence_tier or args.replication_status:
                        continue
                    sql = "SELECT * FROM domain_problems WHERE problem_id = ?"
                    params: List[Any] = [eid]
                    if args.domain:
                        sql += " AND domain = ?"
                        params.append(args.domain)
                    row = conn.execute(sql, params).fetchone()
                    if row is not None:
                        rec = _problem_row_to_dict(row)
                        rec["bm25_score"] = round(float(fr["rank"]), 6)
                        results.append(rec)
                elif ek == "insight":
                    sql = "SELECT * FROM domain_insights WHERE insight_id = ?"
                    params = [eid]
                    if args.domain:
                        sql += " AND domain = ?"
                        params.append(args.domain)
                    if args.evidence_tier:
                        sql += " AND evidence_tier = ?"
                        params.append(args.evidence_tier)
                    if args.replication_status:
                        sql += " AND local_replication_status = ?"
                        params.append(args.replication_status)
                    row = conn.execute(sql, params).fetchone()
                    if row is not None:
                        rec = _insight_row_to_dict(row)
                        rec["bm25_score"] = round(float(fr["rank"]), 6)
                        results.append(rec)
                if len(results) >= limit:
                    break
        else:
            if kind in {"all", "problem"} and not args.evidence_tier and not args.replication_status:
                sql = "SELECT * FROM domain_problems WHERE 1=1"
                params = []
                if args.domain:
                    sql += " AND domain = ?"
                    params.append(args.domain)
                sql += " ORDER BY domain, problem_id LIMIT ?"
                params.append(limit)
                for row in conn.execute(sql, params).fetchall():
                    results.append(_problem_row_to_dict(row))
            if kind in {"all", "insight"} and len(results) < limit:
                rem = limit - len(results)
                sql = "SELECT * FROM domain_insights WHERE 1=1"
                params = []
                if args.domain:
                    sql += " AND domain = ?"
                    params.append(args.domain)
                if args.evidence_tier:
                    sql += " AND evidence_tier = ?"
                    params.append(args.evidence_tier)
                if args.replication_status:
                    sql += " AND local_replication_status = ?"
                    params.append(args.replication_status)
                sql += " ORDER BY domain, insight_id LIMIT ?"
                params.append(rem)
                for row in conn.execute(sql, params).fetchall():
                    results.append(_insight_row_to_dict(row))
    finally:
        conn.close()

    _write_json_out(
        {"status": "QUERY_OK", "count": len(results), "results": results},
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: record-replication
# ---------------------------------------------------------------------------
def cmd_record_replication(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.exists():
        _write_json_out({"status": "DB_MISSING", "db": str(db_path)}, args.output)
        return 1

    iid = str(args.insight_id or "").strip()
    now = _utc_now_iso()
    notes = str(args.notes or "").strip()
    linked_claim = str(args.linked_claim_id).strip() if args.linked_claim_id else None
    wiki_updated = False

    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        row = conn.execute("SELECT * FROM domain_insights WHERE insight_id = ?", (iid,)).fetchone()
        if row is None:
            _write_json_out({"status": "NOT_FOUND", "error": f"Insight '{iid}' not found"}, args.output)
            return 1
        final_claim = linked_claim if linked_claim is not None else str(row["linked_claim_id"] or "")
        conn.execute(
            """
            UPDATE domain_insights
            SET local_replication_status = ?, linked_claim_id = ?, replication_notes = ?, updated_at = ?
            WHERE insight_id = ?
            """,
            (args.status, final_claim, notes, now, iid),
        )
        _refresh_fts(
            conn,
            iid,
            "insight",
            row["domain"],
            " ".join(
                [
                    row["claim_text"],
                    row["mechanism"],
                    row["applicability_boundary"],
                    row["confounder_risks"],
                    args.status,
                    notes,
                ]
            ),
        )
        conn.commit()
        domain_val = str(row["domain"])
        claim_txt = str(row["claim_text"])
    finally:
        conn.close()

    if args.wiki_md and args.status == "FALSIFIED":
        wiki_p = Path(args.wiki_md).resolve()
        wiki_p.parent.mkdir(parents=True, exist_ok=True)
        existing = wiki_p.read_text(encoding="utf-8") if wiki_p.exists() else "# Research Dead-Ends & Replication Wiki\n"
        line = (
            f"- [{now}] **FALSIFIED PRIOR `{iid}`** (`{domain_val}`): {claim_txt} "
            f"| linked_claim=`{final_claim or 'UNSPECIFIED'}` | {notes or 'Failed local falsification gate'}\n"
        )
        if not existing.endswith("\n"):
            existing += "\n"
        wiki_p.write_text(existing + line, encoding="utf-8")
        wiki_updated = True

    _write_json_out(
        {
            "status": "REPLICATION_RECORDED",
            "insight_id": iid,
            "local_replication_status": args.status,
            "linked_claim_id": final_claim,
            "wiki_updated": wiki_updated,
        },
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Internal payload builder shared by condense & export-context
# ---------------------------------------------------------------------------
def _load_kb_rows(db_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        probs = [
            _problem_row_to_dict(r)
            for r in conn.execute("SELECT * FROM domain_problems ORDER BY domain, problem_id").fetchall()
        ]
        ins = [
            _insight_row_to_dict(r)
            for r in conn.execute("SELECT * FROM domain_insights ORDER BY domain, insight_id").fetchall()
        ]
        return probs, ins
    finally:
        conn.close()


def _load_tournament_summary(db_path: Path) -> Optional[Dict[str, Any]]:
    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        cands = conn.execute(
            "SELECT * FROM hypothesis_candidates ORDER BY domain, elo_rating DESC, wins DESC, hypothesis_id ASC"
        ).fetchall()
        if not cands:
            return None
        debates_count = int(conn.execute("SELECT COUNT(*) FROM hypothesis_debates").fetchone()[0])
        meta_rows = conn.execute(
            "SELECT * FROM hypothesis_meta_reviews ORDER BY domain, round_index DESC, created_at DESC, rowid DESC"
        ).fetchall()
    finally:
        conn.close()

    latest_meta_by_domain: Dict[str, Dict[str, Any]] = {}
    for mr in meta_rows:
        dom = str(mr["domain"])
        if dom not in latest_meta_by_domain:
            latest_meta_by_domain[dom] = {
                "meta_id": str(mr["meta_id"]),
                "round_index": int(mr["round_index"]),
                "orthogonal_clusters_count": int(mr["orthogonal_clusters_count"]),
                "selected_primary_id": str(mr["selected_primary_id"]),
                "selected_control_id": str(mr["selected_control_id"]),
                "recurring_failure_modes": json.loads(mr["recurring_failure_modes_json"] or "[]"),
                "next_round_constraints": json.loads(mr["next_round_constraints_json"] or "[]"),
            }

    domain_buckets: Dict[str, List[Dict[str, Any]]] = {}
    eligible_total = 0
    vetoed_total = 0
    merged_total = 0
    for r in cands:
        dom = str(r["domain"])
        rstatus = str(r["reflection_status"])
        if rstatus == "ELIGIBLE":
            eligible_total += 1
        elif rstatus == "REDUNDANT_CLUSTER_MERGED":
            merged_total += 1
        else:
            vetoed_total += 1
        if dom not in domain_buckets:
            domain_buckets[dom] = []
        domain_buckets[dom].append(
            {
                "hypothesis_id": str(r["hypothesis_id"]),
                "category": str(r["category"]),
                "title": str(r["title"]),
                "reflection_status": rstatus,
                "cluster_id": str(r["cluster_id"]),
                "elo_rating": round(float(r["elo_rating"]), 2),
                "matches_played": int(r["matches_played"]),
                "wins": int(r["wins"]),
                "losses": int(r["losses"]),
                "draws": int(r["draws"]),
                "evolution_operator": str(r["evolution_operator"]),
            }
        )

    domains_summary: Dict[str, Any] = {}
    for dom in sorted(domain_buckets.keys()):
        items = domain_buckets[dom]
        elig_items = [x for x in items if x["reflection_status"] == "ELIGIBLE"]
        domains_summary[dom] = {
            "total_candidates": len(items),
            "eligible_count": len(elig_items),
            "top_candidates": elig_items[:5],
            "latest_meta_review": latest_meta_by_domain.get(dom),
        }

    return {
        "total_candidates": len(cands),
        "eligible_count": eligible_total,
        "vetoed_count": vetoed_total,
        "merged_count": merged_total,
        "debates_count": debates_count,
        "meta_reviews_count": len(meta_rows),
        "domains": domains_summary,
    }


# ---------------------------------------------------------------------------
# Subcommand: condense
# ---------------------------------------------------------------------------
def cmd_condense(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.exists():
        _write_json_out({"status": "DB_MISSING", "db": str(db_path)}, None)
        return 1

    probs, ins = _load_kb_rows(db_path)
    domain_map: Dict[str, Dict[str, Any]] = {}
    verified_dois_set = set()
    all_insight_dois_set = set()
    falsified_priors: List[Dict[str, Any]] = []
    replicated_count = 0
    unverified_external_count = 0

    for p in probs:
        d = p["domain"]
        if d not in domain_map:
            domain_map[d] = {"domain": d, "problems": [], "insights": []}
        domain_map[d]["problems"].append(p)
        for doi in p["source_dois"]:
            all_insight_dois_set.add(doi)

    for item in ins:
        d = item["domain"]
        if d not in domain_map:
            domain_map[d] = {"domain": d, "problems": [], "insights": []}
        domain_map[d]["insights"].append(item)
        for doi in item["source_dois"]:
            all_insight_dois_set.add(doi)
            if item["cite_check_verified"]:
                verified_dois_set.add(doi)
        if item["local_replication_status"] == "FALSIFIED":
            falsified_priors.append(
                {
                    "insight_id": item["insight_id"],
                    "domain": d,
                    "claim_text": item["claim_text"],
                    "linked_claim_id": item["linked_claim_id"],
                    "replication_notes": item["replication_notes"],
                    "source_dois": item["source_dois"],
                }
            )
        elif item["local_replication_status"] == "REPLICATED":
            replicated_count += 1
        if item["evidence_tier"] == "UNVERIFIED_EXTERNAL_PRIOR":
            unverified_external_count += 1

    domains_list = [domain_map[k] for k in sorted(domain_map.keys())]
    verified_dois = sorted(verified_dois_set)
    unverified_dois = sorted(all_insight_dois_set - verified_dois_set)

    payload: Dict[str, Any] = {
        "schema_version": "gewu.condensed_domain_kb.v1.0",
        "created_at_utc": _utc_now_iso(),
        "domains": domains_list,
        "falsified_priors": falsified_priors,
        "verified_dois": verified_dois,
        "unverified_dois": unverified_dois,
        "stats": {
            "domains_count": len(domains_list),
            "problems_count": len(probs),
            "insights_count": len(ins),
            "falsified_count": len(falsified_priors),
            "replicated_count": replicated_count,
            "unverified_external_count": unverified_external_count,
            "verified_doi_count": len(verified_dois),
        },
    }
    tournament_summary = _load_tournament_summary(db_path)
    if tournament_summary is not None:
        payload["hypothesis_tournament_summary"] = tournament_summary
    payload["kb_sha256"] = evidence_pack.canonical_payload_sha256(payload, "kb_sha256")

    out_p = Path(args.output).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.md_out:
        md_lines = [
            "# Condensed Domain Knowledge Base",
            "",
            f"- Domains: {len(domains_list)} | Problems: {len(probs)} | Insights: {len(ins)} | Falsified: {len(falsified_priors)}",
            f"- Verified DOIs: {len(verified_dois)} | KB SHA-256: `{payload['kb_sha256']}`",
            "",
        ]
        for dom in domains_list:
            md_lines.append(f"## Domain: {dom['domain']}")
            if dom["problems"]:
                md_lines.append("### Open & Tracked Problems")
                for pr in dom["problems"]:
                    md_lines.append(f"- `{pr['problem_id']}` [{pr['status']}]: {pr['statement']}")
            if dom["insights"]:
                md_lines.append("### Empirical Insights")
                for ins_item in dom["insights"]:
                    md_lines.append(
                        f"- `{ins_item['insight_id']}` [{ins_item['evidence_tier']} | {ins_item['local_replication_status']}]: "
                        f"{ins_item['claim_text']} (Boundary: {ins_item['applicability_boundary']})"
                    )
            md_lines.append("")
        md_p = Path(args.md_out).resolve()
        md_p.parent.mkdir(parents=True, exist_ok=True)
        md_p.write_text("\n".join(md_lines), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "KB_CONDENSED",
                "output": str(out_p),
                "stats": payload["stats"],
                "kb_sha256": payload["kb_sha256"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: export-context
# ---------------------------------------------------------------------------
def cmd_export_context(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.exists():
        _write_json_out({"status": "DB_MISSING", "db": str(db_path)}, None)
        return 1

    probs, ins = _load_kb_rows(db_path)
    domains_set = sorted({p["domain"] for p in probs} | {i["domain"] for i in ins})
    open_problems = [
        {
            "problem_id": p["problem_id"],
            "domain": p["domain"],
            "statement": p["statement"],
            "scope": p["scope"],
            "status": p["status"],
            "source_origin": p["source_origin"],
            "source_dois": p["source_dois"],
        }
        for p in probs
        if p["status"] in {"OPEN", "PARTIALLY_ADDRESSED"}
    ]
    prior_insights = [
        {
            "insight_id": i["insight_id"],
            "domain": i["domain"],
            "problem_id": i["problem_id"],
            "claim_text": i["claim_text"],
            "applicability_boundary": i["applicability_boundary"],
            "evidence_tier": i["evidence_tier"],
            "confounder_risks": i["confounder_risks"],
            "source_dois": i["source_dois"],
            "cite_check_verified": i["cite_check_verified"],
            "source_origin": i["source_origin"],
            "local_replication_status": i["local_replication_status"],
            "linked_claim_id": i["linked_claim_id"],
        }
        for i in ins
    ]
    falsified_priors = [
        {
            "insight_id": i["insight_id"],
            "domain": i["domain"],
            "claim_text": i["claim_text"],
            "replication_notes": i["replication_notes"],
            "linked_claim_id": i["linked_claim_id"],
            "source_dois": i["source_dois"],
        }
        for i in ins
        if i["local_replication_status"] == "FALSIFIED"
    ]
    verified_dois = sorted(
        {
            doi
            for i in ins
            if i["cite_check_verified"]
            for doi in i["source_dois"]
        }
    )
    adapters_used = sorted({p["source_origin"] for p in probs} | {i["source_origin"] for i in ins})

    ctx: Dict[str, Any] = {
        "schema_version": "gewu.domain_knowledge_context.v1.0",
        "created_at_utc": _utc_now_iso(),
        "domains_covered": domains_set,
        "open_problems": open_problems,
        "prior_insights": prior_insights,
        "falsified_priors": falsified_priors,
        "verified_dois": verified_dois,
        "external_adapters_used": adapters_used,
    }
    tournament_summary = _load_tournament_summary(db_path)
    if tournament_summary is not None:
        ctx["hypothesis_tournament_summary"] = tournament_summary
    ctx["kb_sha256"] = evidence_pack.canonical_payload_sha256(ctx, "kb_sha256")

    serialized = json.dumps(ctx, indent=2, ensure_ascii=False) + "\n"
    jargon_hits = evidence_pack.scan_public_jargon_lines(serialized.splitlines(), "domain_knowledge_context.json")
    if jargon_hits:
        _write_json_out(
            {
                "status": "REJECTED",
                "error": "PUBLIC_INTERNAL_JARGON_LEAK",
                "hits": jargon_hits,
            },
            None,
        )
        return 1

    out_p = Path(args.output).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(serialized, encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "CONTEXT_EXPORTED",
                "output": str(out_p),
                "domains_count": len(domains_set),
                "open_problems_count": len(open_problems),
                "prior_insights_count": len(prior_insights),
                "falsified_priors_count": len(falsified_priors),
                "kb_sha256": ctx["kb_sha256"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


# ---------------------------------------------------------------------------
# Optional External Read-Only Adapter: query-insightpro & import-insightpro
# ---------------------------------------------------------------------------
def _summarize_insightpro_entry(d: Dict[str, Any]) -> Dict[str, Any]:
    keys = (
        "id",
        "kind",
        "unit",
        "unit_name",
        "statement",
        "mechanism",
        "scope",
        "techniques",
        "conditions",
        "counter_evidence",
        "supporting_papers",
    )
    return {k: d.get(k) for k in keys if k in d or k in {"id", "kind", "unit", "statement"}}


def cmd_query_insightpro(args: argparse.Namespace) -> int:
    db_path = _resolve_insightpro_path(args.insightpro_db)
    if db_path is None or not db_path.exists():
        _write_json_out(
            {
                "status": "ADAPTER_MISSING",
                "detail": "Set --insightpro-db or GEWU_INSIGHTPRO_DB to a local InsightPro library.db snapshot",
            },
            args.output,
        )
        return 0

    con = _open_readonly_sqlite(db_path)
    try:
        if args.list_domains:
            domains_json = db_path.parent / "domains.json"
            if domains_json.exists():
                raw_dom = json.loads(domains_json.read_text(encoding="utf-8"))
                dom_items = raw_dom.get("domains") if isinstance(raw_dom, dict) else raw_dom
                out_doms = list(dom_items or [])
            else:
                rows = con.execute("SELECT DISTINCT unit FROM entries ORDER BY unit").fetchall()
                out_doms = [{"id": r["unit"], "name": r["unit"]} for r in rows]
            _write_json_out(
                {
                    "status": "INSIGHTPRO_DOMAINS",
                    "count": len(out_doms),
                    "domains": out_doms[: max(1, int(args.limit))],
                },
                args.output,
            )
            return 0

        if args.show:
            row = con.execute("SELECT data FROM entries WHERE id = ?", (args.show,)).fetchone()
            if row is None:
                _write_json_out({"status": "NOT_FOUND", "entry_id": args.show}, args.output)
                return 1
            _write_json_out(
                {"status": "INSIGHTPRO_ENTRY", "entry": json.loads(row["data"])},
                args.output,
            )
            return 0

        if args.paper:
            row = con.execute("SELECT data FROM papers WHERE id = ?", (args.paper,)).fetchone()
            if row is None:
                _write_json_out({"status": "NOT_FOUND", "paper_id": args.paper}, args.output)
                return 1
            _write_json_out(
                {"status": "INSIGHTPRO_PAPER", "paper": json.loads(row["data"])},
                args.output,
            )
            return 0

        query_txt = str(args.q or "").strip()
        if not query_txt:
            _write_json_out(
                {
                    "status": "REJECTED",
                    "error": "Provide --q, --show, --paper, or --list-domains",
                },
                args.output,
            )
            return 1

        terms = _tokenize_fts(query_txt)
        if not terms:
            _write_json_out({"status": "REJECTED", "error": "Query produced no searchable tokens"}, args.output)
            return 1

        sql = "SELECT e.data FROM search JOIN entries e ON e.id = search.id WHERE search MATCH ?"
        params: List[Any] = [" OR ".join(f'"{t}"' for t in terms)]
        if args.kind:
            sql += " AND e.kind = ?"
            params.append(args.kind)
        if args.unit:
            sql += " AND e.unit = ?"
            params.append(args.unit)
        sql += " ORDER BY bm25(search) LIMIT ?"
        params.append(max(1, int(args.limit)))

        hits = [_summarize_insightpro_entry(json.loads(r["data"])) for r in con.execute(sql, params).fetchall()]
        _write_json_out(
            {
                "status": "INSIGHTPRO_QUERY_OK",
                "count": len(hits),
                "results": hits,
            },
            args.output,
        )
        return 0
    finally:
        con.close()


def _extract_paper_dois(con_ro: sqlite3.Connection, entry_obj: Dict[str, Any]) -> List[str]:
    pids: List[str] = []
    for block in [entry_obj] + list(entry_obj.get("members") or []):
        if isinstance(block, dict):
            for p in block.get("supporting_papers") or []:
                sp = str(p).strip()
                if sp and sp not in pids:
                    pids.append(sp)
    dois: List[str] = []
    for pid in pids:
        prow = con_ro.execute("SELECT data FROM papers WHERE id = ?", (pid,)).fetchone()
        if prow is None:
            continue
        card = json.loads(prow["data"])
        raw_doi = str(card.get("doi") or "").strip()
        if not raw_doi and isinstance(card.get("metadata"), dict):
            raw_doi = str(card["metadata"].get("doi") or "").strip()
        if raw_doi and raw_doi not in dois:
            dois.append(raw_doi)
    return dois


def cmd_import_insightpro(args: argparse.Namespace) -> int:
    src_db = _resolve_insightpro_path(args.insightpro_db)
    if src_db is None or not src_db.exists():
        _write_json_out(
            {
                "status": "ADAPTER_MISSING",
                "detail": "Set --insightpro-db or GEWU_INSIGHTPRO_DB to a local InsightPro library.db snapshot",
            },
            args.output,
        )
        return 1

    entry_ids = _parse_str_list(args.entry_ids)
    if not entry_ids:
        _write_json_out({"status": "REJECTED", "error": "--entry-ids must contain at least one ID"}, args.output)
        return 1

    target_db = Path(args.db).resolve()
    con_ro = _open_readonly_sqlite(src_db)
    con_rw = world_model._connect(target_db)
    imported: List[Dict[str, Any]] = []
    missing_ids: List[str] = []
    now = _utc_now_iso()

    try:
        _ensure_kb_schema(con_rw)
        for eid in entry_ids:
            row = con_ro.execute("SELECT kind, unit, data FROM entries WHERE id = ?", (eid,)).fetchone()
            if row is None:
                missing_ids.append(eid)
                continue
            entry = json.loads(row["data"])
            ekind = str(entry.get("kind") or row["kind"] or "").strip().lower()
            domain = str(args.domain_override or "").strip() or str(entry.get("unit_name") or entry.get("unit") or row["unit"] or "external_ai").strip()
            statement = _stringify_field(entry.get("statement")) or eid
            mechanism = _stringify_field(entry.get("mechanism"))
            scope_txt = _stringify_field(entry.get("scope"))
            cond_txt = _stringify_field(entry.get("conditions"))
            counter_txt = _stringify_field(entry.get("counter_evidence"))
            dois = _extract_paper_dois(con_ro, entry)
            dois_json = json.dumps(dois, ensure_ascii=False)
            local_id = eid if eid.startswith("IP_") else f"IP_{eid}"

            if ekind == "problem":
                con_rw.execute(
                    """
                    INSERT INTO domain_problems (
                        problem_id, domain, statement, scope, source_origin,
                        external_ref_id, source_dois_json, status, created_at
                    ) VALUES (?, ?, ?, ?, 'insightpro_external', ?, ?, 'OPEN', ?)
                    ON CONFLICT(problem_id) DO UPDATE SET
                        domain=excluded.domain,
                        statement=excluded.statement,
                        scope=excluded.scope,
                        source_dois_json=excluded.source_dois_json
                    """,
                    (local_id, domain, statement, scope_txt, eid, dois_json, now),
                )
                _refresh_fts(con_rw, local_id, "problem", domain, " ".join([statement, scope_txt, " ".join(dois)]))
                imported.append({"kind": "problem", "local_id": local_id, "external_ref_id": eid, "domain": domain})
            else:
                boundary_parts = [p for p in (scope_txt, cond_txt) if p]
                boundary = "; ".join(boundary_parts) if boundary_parts else "external_ai_literature_boundary_unverified"
                con_rw.execute(
                    """
                    INSERT INTO domain_insights (
                        insight_id, domain, problem_id, claim_text, mechanism,
                        applicability_boundary, evidence_tier, confounder_risks,
                        source_dois_json, cite_check_verified, source_origin,
                        external_ref_id, local_replication_status, linked_blind_id,
                        linked_claim_id, replication_notes, created_at, updated_at
                    ) VALUES (?, ?, NULL, ?, ?, ?, 'UNVERIFIED_EXTERNAL_PRIOR', ?, ?, 0, 'insightpro_external', ?, 'PENDING', '', '', '', ?, ?)
                    ON CONFLICT(insight_id) DO UPDATE SET
                        domain=excluded.domain,
                        claim_text=excluded.claim_text,
                        mechanism=excluded.mechanism,
                        applicability_boundary=excluded.applicability_boundary,
                        confounder_risks=excluded.confounder_risks,
                        source_dois_json=excluded.source_dois_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        local_id,
                        domain,
                        statement,
                        mechanism,
                        boundary,
                        counter_txt or "External InsightPro prior; requires cite-check and physical feasibility verification",
                        dois_json,
                        eid,
                        now,
                        now,
                    ),
                )
                _refresh_fts(
                    con_rw,
                    local_id,
                    "insight",
                    domain,
                    " ".join([statement, mechanism, boundary, counter_txt, " ".join(dois)]),
                )
                imported.append(
                    {
                        "kind": "insight",
                        "local_id": local_id,
                        "external_ref_id": eid,
                        "domain": domain,
                        "evidence_tier": "UNVERIFIED_EXTERNAL_PRIOR",
                    }
                )
        con_rw.commit()
    finally:
        con_ro.close()
        con_rw.close()

    if missing_ids and not imported:
        _write_json_out(
            {"status": "NOT_FOUND", "missing_ids": missing_ids, "imported_count": 0},
            args.output,
        )
        return 1

    _write_json_out(
        {
            "status": "INSIGHTPRO_IMPORTED",
            "imported_count": len(imported),
            "imported": imported,
            "missing_ids": missing_ids,
            "db": str(target_db),
        },
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Phase P8: 6-Role AI Co-Scientist Hypothesis Tournament Engine
# ---------------------------------------------------------------------------
def _parse_any_str_list(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        seen: Set[str] = set()
        items: List[str] = []
        for x in raw:
            cleaned = str(x).strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                items.append(cleaned)
        return items
    return _parse_str_list(str(raw))


def _load_json_payload(raw_arg: str) -> Any:
    txt = str(raw_arg or "").strip()
    if not txt:
        return None
    if txt.startswith("[") or txt.startswith("{"):
        return json.loads(txt)
    p = Path(txt).expanduser().resolve()
    return json.loads(p.read_text(encoding="utf-8"))


def _parse_sub_assumptions(raw_val: Any) -> List[Dict[str, str]]:
    if raw_val is None:
        return []
    if isinstance(raw_val, str):
        txt = raw_val.strip()
        if not txt:
            return []
        parsed = _load_json_payload(txt)
    else:
        parsed = raw_val
    if not isinstance(parsed, list):
        raise ValueError("sub_assumptions must be a JSON list of objects")
    allowed = {"VERIFIED", "UNTESTED", "FALSIFIED"}
    cleaned: List[Dict[str, str]] = []
    for idx, item in enumerate(parsed, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"sub_assumptions[{idx}] must be an object")
        premise = str(item.get("premise") or "").strip()
        status = str(item.get("status") or "UNTESTED").strip().upper()
        if status not in allowed:
            raise ValueError(f"sub_assumptions[{idx}] has invalid status '{status}'")
        cleaned.append({"premise": premise, "status": status})
    return cleaned


def _content_word_tokens(text: str) -> Set[str]:
    parts = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", str(text or "").lower())
    out: Set[str] = set()
    for p in parts:
        if re.search(r"[\u4e00-\u9fff]", p):
            if len(p) == 1:
                out.add(p)
            else:
                for i in range(len(p) - 1):
                    out.add(p[i : i + 2])
        else:
            if len(p) <= 2 or p in _SHORT_STOPWORDS:
                continue
            out.add(p)
    return out


def _hypothesis_proximity_tokens(
    title: str, statement: str, mechanism_tags: Sequence[str]
) -> Set[str]:
    toks = _content_word_tokens(f"{title} {statement}")
    for tag in mechanism_tags:
        t = str(tag or "").strip().lower()
        if t:
            toks.add(f"tag:{t}")
    return toks


def _jaccard_similarity(toks_a: Set[str], toks_b: Set[str]) -> float:
    if not toks_a or not toks_b:
        return 0.0
    union = toks_a | toks_b
    if not union:
        return 0.0
    return float(len(toks_a & toks_b)) / float(len(union))


def _evaluate_reflection_3knife(
    conn: sqlite3.Connection,
    domain: str,
    category: str,
    title: str,
    statement: str,
    mechanism_tags: Sequence[str],
    sub_assumptions: Sequence[Dict[str, str]],
    falsification_simulation: str,
    differentiation_note: str,
    allow_incomplete: bool,
) -> Tuple[bool, str, str, float, str]:
    # Knife 3: Observation & Simulation Completeness
    if category == "MECHANISTIC_OR_METHOD" and not falsification_simulation.strip() and not allow_incomplete:
        return (
            False,
            "REJECTED",
            "",
            0.0,
            "MECHANISTIC_OR_METHOD hypothesis requires non-empty falsification_simulation unless --allow-incomplete",
        )

    reflection_status = "ELIGIBLE"
    # Knife 1: Deep Verification
    if any(sa.get("status") == "FALSIFIED" for sa in sub_assumptions):
        reflection_status = "VETOED_SUB_ASSUMPTION"

    # Knife 2: Falsified-Prior Guard
    cand_toks = _content_word_tokens(" ".join([title, statement] + list(mechanism_tags)))
    falsified_rows = conn.execute(
        "SELECT insight_id, claim_text, mechanism FROM domain_insights "
        "WHERE domain = ? AND local_replication_status = 'FALSIFIED' ORDER BY insight_id ASC",
        (domain,),
    ).fetchall()
    best_overlap = 0.0
    best_insight_id = ""
    for row in falsified_rows:
        claim_txt = str(row["claim_text"] or "")
        mech_txt = str(row["mechanism"] or "")
        ov_claim = _jaccard_similarity(cand_toks, _content_word_tokens(claim_txt))
        ov_both = _jaccard_similarity(cand_toks, _content_word_tokens(f"{claim_txt} {mech_txt}"))
        ov = max(ov_claim, ov_both)
        if ov > best_overlap:
            best_overlap = ov
            best_insight_id = str(row["insight_id"])

    falsified_prior_hit = ""
    if best_overlap >= 0.45 and not differentiation_note.strip():
        falsified_prior_hit = best_insight_id
        if reflection_status == "ELIGIBLE":
            reflection_status = "VETOED_FALSIFIED_PRIOR"

    return True, reflection_status, falsified_prior_hit, round(best_overlap, 6), ""


def _insert_hypothesis_row(
    conn: sqlite3.Connection,
    *,
    hypothesis_id: str,
    problem_id: str,
    domain: str,
    round_index: int,
    category: str,
    title: str,
    statement: str,
    mechanism_tags: Sequence[str],
    sub_assumptions: Sequence[Dict[str, str]],
    anomalies_explained: Sequence[str],
    falsification_simulation: str,
    differentiation_note: str,
    falsified_prior_hit: str,
    reflection_status: str,
    elo_rating: float,
    parent_ids: Sequence[str],
    evolution_operator: str,
    addressed_pitfalls: Sequence[str],
    source_dois: Sequence[str],
    created_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO hypothesis_candidates (
            hypothesis_id, problem_id, domain, round_index, category, title, statement,
            mechanism_tags_json, sub_assumptions_json, anomalies_explained_json,
            falsification_simulation, differentiation_note, falsified_prior_hit,
            reflection_status, cluster_id, elo_rating, matches_played, wins, losses,
            draws, parent_ids_json, evolution_operator, addressed_pitfalls_json,
            source_dois_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, 0, 0, 0, 0, ?, ?, ?, ?, ?)
        ON CONFLICT(hypothesis_id) DO UPDATE SET
            problem_id=excluded.problem_id,
            domain=excluded.domain,
            round_index=excluded.round_index,
            category=excluded.category,
            title=excluded.title,
            statement=excluded.statement,
            mechanism_tags_json=excluded.mechanism_tags_json,
            sub_assumptions_json=excluded.sub_assumptions_json,
            anomalies_explained_json=excluded.anomalies_explained_json,
            falsification_simulation=excluded.falsification_simulation,
            differentiation_note=excluded.differentiation_note,
            falsified_prior_hit=excluded.falsified_prior_hit,
            reflection_status=excluded.reflection_status,
            cluster_id=excluded.cluster_id,
            elo_rating=excluded.elo_rating,
            matches_played=0,
            wins=0,
            losses=0,
            draws=0,
            parent_ids_json=excluded.parent_ids_json,
            evolution_operator=excluded.evolution_operator,
            addressed_pitfalls_json=excluded.addressed_pitfalls_json,
            source_dois_json=excluded.source_dois_json,
            created_at=excluded.created_at
        """,
        (
            hypothesis_id,
            problem_id,
            domain,
            int(round_index),
            category,
            title,
            statement,
            json.dumps(list(mechanism_tags), ensure_ascii=False),
            json.dumps(list(sub_assumptions), ensure_ascii=False),
            json.dumps(list(anomalies_explained), ensure_ascii=False),
            falsification_simulation,
            differentiation_note,
            falsified_prior_hit,
            reflection_status,
            float(elo_rating),
            json.dumps(list(parent_ids), ensure_ascii=False),
            evolution_operator,
            json.dumps(list(addressed_pitfalls), ensure_ascii=False),
            json.dumps(list(source_dois), ensure_ascii=False),
            created_at,
        ),
    )


def cmd_register_hypothesis(args: argparse.Namespace) -> int:
    raw_items: List[Dict[str, Any]] = []
    if args.hypotheses_json:
        try:
            loaded = _load_json_payload(args.hypotheses_json)
        except Exception as exc:
            _write_json_out({"status": "REJECTED", "error": f"Invalid --hypotheses-json: {exc}"}, args.output)
            return 1
        if isinstance(loaded, dict) and isinstance(loaded.get("hypotheses"), list):
            raw_items = list(loaded.get("hypotheses") or [])
        elif isinstance(loaded, list):
            raw_items = list(loaded)
        else:
            _write_json_out(
                {"status": "REJECTED", "error": "--hypotheses-json must be a JSON array or {'hypotheses': [...]}"},
                args.output,
            )
            return 1
    else:
        raw_items = [
            {
                "hypothesis_id": args.hypothesis_id,
                "domain": args.domain,
                "problem_id": args.problem_id,
                "round_index": args.round,
                "category": args.category,
                "title": args.title,
                "statement": args.statement,
                "mechanism_tags": args.mechanism_tags,
                "sub_assumptions": args.sub_assumptions_json,
                "anomalies_explained": args.anomalies_explained,
                "falsification_simulation": args.falsification_simulation,
                "differentiation_note": args.differentiation_note,
                "source_dois": args.source_dois,
            }
        ]

    if not raw_items:
        _write_json_out({"status": "REJECTED", "error": "No hypothesis items supplied"}, args.output)
        return 1

    db_path = Path(args.db).resolve()
    now = _utc_now_iso()
    conn = world_model._connect(db_path)
    recorded: List[Dict[str, Any]] = []
    try:
        _ensure_kb_schema(conn)
        with conn:
            for idx, item in enumerate(raw_items, start=1):
                if not isinstance(item, dict):
                    _write_json_out(
                        {"status": "REJECTED", "error": f"Item {idx} must be a JSON object"},
                        args.output,
                    )
                    return 1
                hid = str(item.get("hypothesis_id") or "").strip()
                dom_val = item.get("domain")
                if dom_val is None or not str(dom_val).strip():
                    dom_val = args.domain
                domain = str(dom_val or "").strip()
                prob_val = item.get("problem_id")
                if prob_val is None:
                    prob_val = args.problem_id
                problem_id = str(prob_val or "").strip()

                round_val = item.get("round_index")
                if round_val is None:
                    round_val = item.get("round")
                if round_val is None:
                    round_val = args.round
                round_index = int(round_val)

                cat_val = item.get("category")
                if cat_val is None:
                    cat_val = args.category
                category = str(cat_val or "").strip()
                title = str(item.get("title") or "").strip()
                statement = str(item.get("statement") or "").strip()

                if not hid or not domain or not title or not statement:
                    raise ValueError(
                        f"Item {idx} requires non-empty hypothesis_id, domain, title, and statement"
                    )
                if category not in HYPOTHESIS_CATEGORIES:
                    raise ValueError(
                        f"Item '{hid}' has invalid category '{category}'; expected one of {HYPOTHESIS_CATEGORIES}"
                    )

                mech_tags = _parse_any_str_list(item.get("mechanism_tags"))
                raw_sa = item.get("sub_assumptions")
                if raw_sa is None:
                    raw_sa = item.get("sub_assumptions_json")
                sub_assumptions = _parse_sub_assumptions(raw_sa)
                anomalies = _parse_any_str_list(item.get("anomalies_explained"))
                falsif_sim = str(item.get("falsification_simulation") or "").strip()
                diff_note = str(item.get("differentiation_note") or "").strip()
                source_dois = _parse_any_str_list(item.get("source_dois"))

                ok, refl_status, prior_hit, prior_overlap, err_msg = _evaluate_reflection_3knife(
                    conn=conn,
                    domain=domain,
                    category=category,
                    title=title,
                    statement=statement,
                    mechanism_tags=mech_tags,
                    sub_assumptions=sub_assumptions,
                    falsification_simulation=falsif_sim,
                    differentiation_note=diff_note,
                    allow_incomplete=bool(args.allow_incomplete),
                )
                if not ok:
                    raise ValueError(err_msg)

                _insert_hypothesis_row(
                    conn,
                    hypothesis_id=hid,
                    problem_id=problem_id,
                    domain=domain,
                    round_index=round_index,
                    category=category,
                    title=title,
                    statement=statement,
                    mechanism_tags=mech_tags,
                    sub_assumptions=sub_assumptions,
                    anomalies_explained=anomalies,
                    falsification_simulation=falsif_sim,
                    differentiation_note=diff_note,
                    falsified_prior_hit=prior_hit,
                    reflection_status=refl_status,
                    elo_rating=1200.0,
                    parent_ids=[],
                    evolution_operator="INITIAL",
                    addressed_pitfalls=[],
                    source_dois=source_dois,
                    created_at=now,
                )
                recorded.append(
                    {
                        "hypothesis_id": hid,
                        "domain": domain,
                        "round_index": round_index,
                        "category": category,
                        "reflection_status": refl_status,
                        "falsified_prior_hit": prior_hit,
                        "falsified_prior_overlap": prior_overlap,
                        "elo_rating": 1200.0,
                    }
                )
    except Exception as exc:
        _write_json_out({"status": "REJECTED", "error": str(exc)}, args.output)
        return 1
    finally:
        conn.close()

    out_payload: Dict[str, Any] = {
        "status": "HYPOTHESIS_REGISTERED",
        "registered_count": len(recorded),
        "results": recorded,
        "db": str(db_path),
    }
    if len(recorded) == 1:
        out_payload.update(recorded[0])
    _write_json_out(out_payload, args.output)
    return 0


def cmd_cluster_proximity(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.exists():
        _write_json_out({"status": "DB_MISSING", "db": str(db_path)}, args.output)
        return 1
    domain = str(args.domain or "").strip()
    if not domain:
        _write_json_out({"status": "REJECTED", "error": "--domain must be non-empty"}, args.output)
        return 1
    sim_threshold = float(args.sim_threshold)
    if not (0.0 <= sim_threshold <= 1.0):
        _write_json_out({"status": "REJECTED", "error": "--sim-threshold must lie in [0, 1]"}, args.output)
        return 1

    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        rows = conn.execute(
            "SELECT * FROM hypothesis_candidates WHERE domain = ? AND reflection_status = 'ELIGIBLE' "
            "ORDER BY hypothesis_id ASC",
            (domain,),
        ).fetchall()

        items: List[Dict[str, Any]] = []
        tok_map: Dict[str, Set[str]] = {}
        for r in rows:
            hid = str(r["hypothesis_id"])
            tags = json.loads(r["mechanism_tags_json"] or "[]")
            anoms = json.loads(r["anomalies_explained_json"] or "[]")
            tok_map[hid] = _hypothesis_proximity_tokens(str(r["title"]), str(r["statement"]), tags)
            items.append(
                {
                    "hypothesis_id": hid,
                    "category": str(r["category"]),
                    "elo_rating": float(r["elo_rating"]),
                    "anomalies_count": len(anoms),
                }
            )

        adj: Dict[str, Set[str]] = {it["hypothesis_id"]: set() for it in items}
        pairwise: List[Dict[str, Any]] = []
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                ha = items[i]["hypothesis_id"]
                hb = items[j]["hypothesis_id"]
                sim = _jaccard_similarity(tok_map[ha], tok_map[hb])
                pairwise.append({"hypothesis_a": ha, "hypothesis_b": hb, "jaccard": round(sim, 6)})
                if sim >= sim_threshold:
                    adj[ha].add(hb)
                    adj[hb].add(ha)

        by_id = {it["hypothesis_id"]: it for it in items}
        visited: Set[str] = set()
        raw_components: List[List[Dict[str, Any]]] = []
        for it in items:
            start = it["hypothesis_id"]
            if start in visited:
                continue
            stack = [start]
            comp_ids: List[str] = []
            visited.add(start)
            while stack:
                cur = stack.pop()
                comp_ids.append(cur)
                for nxt in sorted(adj[cur]):
                    if nxt not in visited:
                        visited.add(nxt)
                        stack.append(nxt)
            comp_items = [by_id[cid] for cid in comp_ids]
            comp_items.sort(key=lambda x: (-x["elo_rating"], -x["anomalies_count"], x["hypothesis_id"]))
            raw_components.append(comp_items)

        raw_components.sort(key=lambda comp: min(x["hypothesis_id"] for x in comp))

        clusters_out: List[Dict[str, Any]] = []
        merged_count = 0
        with conn:
            for idx, comp in enumerate(raw_components, start=1):
                cid = f"CLUST_{idx:02d}"
                rep = comp[0]
                merged_ids: List[str] = []
                for member in comp:
                    mid = member["hypothesis_id"]
                    conn.execute(
                        "UPDATE hypothesis_candidates SET cluster_id = ? WHERE hypothesis_id = ?",
                        (cid, mid),
                    )
                    if not args.no_merge and mid != rep["hypothesis_id"]:
                        conn.execute(
                            "UPDATE hypothesis_candidates SET reflection_status = 'REDUNDANT_CLUSTER_MERGED' "
                            "WHERE hypothesis_id = ?",
                            (mid,),
                        )
                        merged_ids.append(mid)
                        merged_count += 1
                clusters_out.append(
                    {
                        "cluster_id": cid,
                        "representative_id": rep["hypothesis_id"],
                        "representative_category": rep["category"],
                        "member_ids": [m["hypothesis_id"] for m in comp],
                        "merged_ids": merged_ids,
                    }
                )

        surviving = conn.execute(
            "SELECT hypothesis_id, category, cluster_id FROM hypothesis_candidates "
            "WHERE domain = ? AND reflection_status = 'ELIGIBLE' ORDER BY hypothesis_id ASC",
            (domain,),
        ).fetchall()
    finally:
        conn.close()

    distinct_clusters = sorted({str(r["cluster_id"]) for r in surviving if str(r["cluster_id"]).strip()})
    orthogonal_clusters_count = len(distinct_clusters)
    has_control = any(
        str(r["category"]) in {"ARTIFACT_CONFOUNDER", "CONSERVATIVE_NULL"} for r in surviving
    )
    diversity_gate_passed = bool(orthogonal_clusters_count >= 2 and has_control)

    _write_json_out(
        {
            "status": "PROXIMITY_CLUSTERED",
            "domain": domain,
            "sim_threshold": sim_threshold,
            "merged_applied": not bool(args.no_merge),
            "eligible_before": len(items),
            "eligible_after": len(surviving),
            "merged_count": merged_count,
            "orthogonal_clusters_count": orthogonal_clusters_count,
            "has_control_or_null": has_control,
            "diversity_gate_passed": diversity_gate_passed,
            "clusters": clusters_out,
            "pairwise_similarities": pairwise,
        },
        args.output,
    )
    return 0


def cmd_record_debate(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.exists():
        _write_json_out({"status": "DB_MISSING", "db": str(db_path)}, args.output)
        return 1

    raw_matches: List[Dict[str, Any]] = []
    if args.debates_json:
        try:
            loaded = _load_json_payload(args.debates_json)
        except Exception as exc:
            _write_json_out({"status": "REJECTED", "error": f"Invalid --debates-json: {exc}"}, args.output)
            return 1
        if isinstance(loaded, dict) and isinstance(loaded.get("debates"), list):
            raw_matches = list(loaded.get("debates") or [])
        elif isinstance(loaded, list):
            raw_matches = list(loaded)
        else:
            _write_json_out(
                {"status": "REJECTED", "error": "--debates-json must be a JSON array or {'debates': [...]}"},
                args.output,
            )
            return 1
    else:
        raw_matches = [
            {
                "match_id": args.match_id,
                "domain": args.domain,
                "round_index": args.round,
                "hypothesis_a": args.hypothesis_a,
                "hypothesis_b": args.hypothesis_b,
                "outcome": args.outcome,
                "k_factor": args.k_factor,
                "failure_tags": args.failure_tags,
                "rationale": args.rationale,
            }
        ]

    if not raw_matches:
        _write_json_out({"status": "REJECTED", "error": "No debate matches supplied"}, args.output)
        return 1

    now = _utc_now_iso()
    conn = world_model._connect(db_path)
    recorded: List[Dict[str, Any]] = []
    try:
        _ensure_kb_schema(conn)
        with conn:
            for idx, m in enumerate(raw_matches, start=1):
                if not isinstance(m, dict):
                    raise ValueError(f"Debate item {idx} must be a JSON object")
                mid = str(m.get("match_id") or "").strip()
                dom_val = m.get("domain")
                if dom_val is None or not str(dom_val).strip():
                    dom_val = args.domain
                domain = str(dom_val or "").strip()

                round_val = m.get("round_index")
                if round_val is None:
                    round_val = m.get("round")
                if round_val is None:
                    round_val = args.round
                round_index = int(round_val)

                ha = str(m.get("hypothesis_a") or "").strip()
                hb = str(m.get("hypothesis_b") or "").strip()
                outcome = str(m.get("outcome") or "").strip()

                k_val = m.get("k_factor")
                if k_val is None:
                    k_val = args.k_factor
                k_factor = float(k_val)

                failure_tags = _parse_any_str_list(m.get("failure_tags"))
                rationale = str(m.get("rationale") or "").strip()

                if not mid or not domain or not ha or not hb:
                    raise ValueError(
                        f"Debate item {idx} requires non-empty match_id, domain, hypothesis_a, and hypothesis_b"
                    )
                if ha == hb:
                    raise ValueError(f"Self-debate forbidden for hypothesis '{ha}'")
                if outcome not in DEBATE_OUTCOMES:
                    raise ValueError(f"Invalid debate outcome '{outcome}'; expected {DEBATE_OUTCOMES}")
                if k_factor <= 0.0:
                    raise ValueError(f"k_factor must be > 0, got {k_factor}")

                row_a = conn.execute(
                    "SELECT * FROM hypothesis_candidates WHERE hypothesis_id = ?", (ha,)
                ).fetchone()
                row_b = conn.execute(
                    "SELECT * FROM hypothesis_candidates WHERE hypothesis_id = ?", (hb,)
                ).fetchone()
                if row_a is None:
                    raise ValueError(f"Hypothesis '{ha}' not found")
                if row_b is None:
                    raise ValueError(f"Hypothesis '{hb}' not found")
                if str(row_a["domain"]) != domain or str(row_b["domain"]) != domain:
                    raise ValueError(f"Both hypotheses '{ha}' and '{hb}' must belong to domain '{domain}'")
                if str(row_a["reflection_status"]) != "ELIGIBLE":
                    raise ValueError(
                        f"Hypothesis '{ha}' is not ELIGIBLE (status={row_a['reflection_status']})"
                    )
                if str(row_b["reflection_status"]) != "ELIGIBLE":
                    raise ValueError(
                        f"Hypothesis '{hb}' is not ELIGIBLE (status={row_b['reflection_status']})"
                    )

                elo_a_before = float(row_a["elo_rating"])
                elo_b_before = float(row_b["elo_rating"])
                exp_a = 1.0 / (1.0 + 10.0 ** ((elo_b_before - elo_a_before) / 400.0))
                exp_b = 1.0 - exp_a
                if outcome == "A_WIN":
                    score_a, score_b = 1.0, 0.0
                    win_a, loss_a, draw_a = 1, 0, 0
                    win_b, loss_b, draw_b = 0, 1, 0
                elif outcome == "B_WIN":
                    score_a, score_b = 0.0, 1.0
                    win_a, loss_a, draw_a = 0, 1, 0
                    win_b, loss_b, draw_b = 1, 0, 0
                else:
                    score_a, score_b = 0.5, 0.5
                    win_a, loss_a, draw_a = 0, 0, 1
                    win_b, loss_b, draw_b = 0, 0, 1

                elo_a_after = elo_a_before + k_factor * (score_a - exp_a)
                elo_b_after = elo_b_before + k_factor * (score_b - exp_b)

                conn.execute(
                    """
                    UPDATE hypothesis_candidates
                    SET elo_rating = ?, matches_played = matches_played + 1,
                        wins = wins + ?, losses = losses + ?, draws = draws + ?
                    WHERE hypothesis_id = ?
                    """,
                    (elo_a_after, win_a, loss_a, draw_a, ha),
                )
                conn.execute(
                    """
                    UPDATE hypothesis_candidates
                    SET elo_rating = ?, matches_played = matches_played + 1,
                        wins = wins + ?, losses = losses + ?, draws = draws + ?
                    WHERE hypothesis_id = ?
                    """,
                    (elo_b_after, win_b, loss_b, draw_b, hb),
                )
                conn.execute(
                    """
                    INSERT INTO hypothesis_debates (
                        match_id, domain, round_index, hypothesis_a, hypothesis_b, outcome,
                        k_factor, elo_a_before, elo_a_after, elo_b_before, elo_b_after,
                        failure_tags_json, rationale, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mid,
                        domain,
                        round_index,
                        ha,
                        hb,
                        outcome,
                        k_factor,
                        elo_a_before,
                        elo_a_after,
                        elo_b_before,
                        elo_b_after,
                        json.dumps(failure_tags, ensure_ascii=False),
                        rationale,
                        now,
                    ),
                )
                recorded.append(
                    {
                        "match_id": mid,
                        "domain": domain,
                        "round_index": round_index,
                        "hypothesis_a": ha,
                        "hypothesis_b": hb,
                        "outcome": outcome,
                        "k_factor": k_factor,
                        "elo_a_before": round(elo_a_before, 6),
                        "elo_a_after": round(elo_a_after, 6),
                        "elo_b_before": round(elo_b_before, 6),
                        "elo_b_after": round(elo_b_after, 6),
                        "failure_tags": failure_tags,
                    }
                )
    except Exception as exc:
        _write_json_out({"status": "REJECTED", "error": str(exc)}, args.output)
        return 1
    finally:
        conn.close()

    out_payload: Dict[str, Any] = {
        "status": "DEBATE_RECORDED",
        "matches_recorded": len(recorded),
        "matches": recorded,
        "db": str(db_path),
    }
    if len(recorded) == 1:
        out_payload.update(recorded[0])
    _write_json_out(out_payload, args.output)
    return 0


def cmd_evolve_hypothesis(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.exists():
        _write_json_out({"status": "DB_MISSING", "db": str(db_path)}, args.output)
        return 1

    child_id = str(args.child_id or "").strip()
    domain = str(args.domain or "").strip()
    operator = str(args.operator or "").strip()
    title = str(args.title or "").strip()
    statement = str(args.statement or "").strip()
    if not child_id or not domain or not title or not statement:
        _write_json_out(
            {"status": "REJECTED", "error": "child_id, domain, title, and statement must be non-empty"},
            args.output,
        )
        return 1

    parent_ids = _parse_any_str_list(args.parent_ids)
    if child_id in parent_ids:
        _write_json_out(
            {"status": "REJECTED", "error": "child_id cannot match any parent_id (non-destructive lineage)"},
            args.output,
        )
        return 1

    if operator == "COMBINATION" and len(parent_ids) < 2:
        _write_json_out(
            {"status": "REJECTED", "error": "COMBINATION operator requires >= 2 distinct parent IDs"},
            args.output,
        )
        return 1
    if operator in {"GROUNDING", "SIMPLIFICATION"} and len(parent_ids) < 1:
        _write_json_out(
            {"status": "REJECTED", "error": f"{operator} operator requires >= 1 parent ID"},
            args.output,
        )
        return 1

    mech_tags = _parse_any_str_list(args.mechanism_tags)
    anomalies = _parse_any_str_list(args.anomalies_explained)
    addressed_pitfalls = _parse_any_str_list(args.addressed_pitfalls)
    source_dois = _parse_any_str_list(args.source_dois)
    falsif_sim = str(args.falsification_simulation or "").strip()
    diff_note = str(args.differentiation_note or "").strip()

    try:
        sub_assumptions = _parse_sub_assumptions(args.sub_assumptions_json)
    except Exception as exc:
        _write_json_out({"status": "REJECTED", "error": str(exc)}, args.output)
        return 1

    now = _utc_now_iso()
    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        existing_child = conn.execute(
            "SELECT hypothesis_id FROM hypothesis_candidates WHERE hypothesis_id = ?",
            (child_id,),
        ).fetchone()
        if existing_child is not None:
            _write_json_out(
                {
                    "status": "REJECTED",
                    "error": f"CHILD_ID_ALREADY_EXISTS: '{child_id}' already exists (non-destructive lock)",
                },
                args.output,
            )
            return 1

        parent_rows: List[sqlite3.Row] = []
        for pid in parent_ids:
            prow = conn.execute(
                "SELECT * FROM hypothesis_candidates WHERE hypothesis_id = ? AND domain = ?",
                (pid, domain),
            ).fetchone()
            if prow is None:
                _write_json_out(
                    {"status": "REJECTED", "error": f"Parent hypothesis '{pid}' not found in domain '{domain}'"},
                    args.output,
                )
                return 1
            parent_rows.append(prow)

        latest_meta = conn.execute(
            "SELECT * FROM hypothesis_meta_reviews WHERE domain = ? "
            "ORDER BY round_index DESC, created_at DESC, rowid DESC LIMIT 1",
            (domain,),
        ).fetchone()
        if latest_meta is not None and operator != "OUT_OF_BOX" and args.strict_meta_constraints:
            prior_modes = json.loads(latest_meta["recurring_failure_modes_json"] or "[]")
            if prior_modes and not addressed_pitfalls:
                _write_json_out(
                    {
                        "status": "REJECTED",
                        "error": "UNADDRESSED_META_REVIEW_PITFALL",
                        "meta_id": str(latest_meta["meta_id"]),
                        "recurring_failure_modes": prior_modes,
                    },
                    args.output,
                )
                return 1

        if operator == "OUT_OF_BOX" or not parent_rows:
            init_elo = 1200.0
        else:
            init_elo = sum(float(pr["elo_rating"]) for pr in parent_rows) / float(len(parent_rows))

        if args.category:
            category = args.category
        elif parent_rows:
            category = str(parent_rows[0]["category"])
        else:
            category = "MECHANISTIC_OR_METHOD"

        ok, refl_status, prior_hit, prior_overlap, err_msg = _evaluate_reflection_3knife(
            conn=conn,
            domain=domain,
            category=category,
            title=title,
            statement=statement,
            mechanism_tags=mech_tags,
            sub_assumptions=sub_assumptions,
            falsification_simulation=falsif_sim,
            differentiation_note=diff_note,
            allow_incomplete=bool(args.allow_incomplete),
        )
        if not ok:
            _write_json_out({"status": "REJECTED", "error": err_msg}, args.output)
            return 1

        with conn:
            _insert_hypothesis_row(
                conn,
                hypothesis_id=child_id,
                problem_id=str(parent_rows[0]["problem_id"]) if parent_rows else "",
                domain=domain,
                round_index=int(args.round),
                category=category,
                title=title,
                statement=statement,
                mechanism_tags=mech_tags,
                sub_assumptions=sub_assumptions,
                anomalies_explained=anomalies,
                falsification_simulation=falsif_sim,
                differentiation_note=diff_note,
                falsified_prior_hit=prior_hit,
                reflection_status=refl_status,
                elo_rating=init_elo,
                parent_ids=parent_ids,
                evolution_operator=operator,
                addressed_pitfalls=addressed_pitfalls,
                source_dois=source_dois,
                created_at=now,
            )
    finally:
        conn.close()

    _write_json_out(
        {
            "status": "HYPOTHESIS_EVOLVED",
            "child_id": child_id,
            "domain": domain,
            "round_index": int(args.round),
            "operator": operator,
            "category": category,
            "parent_ids": parent_ids,
            "elo_rating": round(init_elo, 6),
            "reflection_status": refl_status,
            "falsified_prior_hit": prior_hit,
            "falsified_prior_overlap": prior_overlap,
            "addressed_pitfalls": addressed_pitfalls,
            "db": str(db_path),
        },
        args.output,
    )
    return 0


def cmd_meta_review(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.exists():
        _write_json_out({"status": "DB_MISSING", "db": str(db_path)}, args.output)
        return 1
    domain = str(args.domain or "").strip()
    if not domain:
        _write_json_out({"status": "REJECTED", "error": "--domain must be non-empty"}, args.output)
        return 1

    round_index = int(args.round)
    top_k = max(1, int(args.top_k))
    meta_id = str(args.meta_id or "").strip() or f"META_{domain}_R{round_index}"
    now = _utc_now_iso()

    conn = world_model._connect(db_path)
    try:
        _ensure_kb_schema(conn)
        cands = conn.execute(
            "SELECT * FROM hypothesis_candidates WHERE domain = ? "
            "ORDER BY elo_rating DESC, wins DESC, hypothesis_id ASC",
            (domain,),
        ).fetchall()
        debates = conn.execute(
            "SELECT * FROM hypothesis_debates WHERE domain = ? ORDER BY created_at ASC, match_id ASC",
            (domain,),
        ).fetchall()

        eligible_rows = [r for r in cands if str(r["reflection_status"]) == "ELIGIBLE"]
        top_ids = [str(r["hypothesis_id"]) for r in eligible_rows[:top_k]]
        distinct_clusters = {
            str(r["cluster_id"]) for r in eligible_rows if str(r["cluster_id"]).strip()
        }
        orthogonal_clusters_count = len(distinct_clusters)

        primary_candidates = [
            r for r in eligible_rows if str(r["category"]) == "MECHANISTIC_OR_METHOD"
        ]
        control_candidates = [
            r
            for r in eligible_rows
            if str(r["category"]) in {"ARTIFACT_CONFOUNDER", "CONSERVATIVE_NULL"}
        ]
        selected_primary_id = str(primary_candidates[0]["hypothesis_id"]) if primary_candidates else ""
        selected_control_id = str(control_candidates[0]["hypothesis_id"]) if control_candidates else ""

        mode_counts: Dict[str, int] = {}
        mode_sources: Dict[str, Set[str]] = {}
        for drow in debates:
            for tag in json.loads(drow["failure_tags_json"] or "[]"):
                t = str(tag).strip()
                if not t:
                    continue
                if t not in mode_counts:
                    mode_counts[t] = 0
                    mode_sources[t] = set()
                mode_counts[t] += 1
                mode_sources[t].add("debate_failure_tag")

        for crow in cands:
            rstat = str(crow["reflection_status"])
            if rstat != "ELIGIBLE":
                if rstat not in mode_counts:
                    mode_counts[rstat] = 0
                    mode_sources[rstat] = set()
                mode_counts[rstat] += 1
                mode_sources[rstat].add("reflection_veto")

        recurring_failure_modes = [
            {
                "mode": mode,
                "count": mode_counts[mode],
                "sources": sorted(mode_sources[mode]),
            }
            for mode in sorted(mode_counts.keys(), key=lambda m: (-mode_counts[m], m))
        ]

        next_round_constraints: List[str] = [
            f"Address recurring failure mode '{item['mode']}' (n={item['count']})"
            for item in recurring_failure_modes
        ]
        if not selected_control_id:
            next_round_constraints.append(
                "Add at least one ELIGIBLE ARTIFACT_CONFOUNDER or CONSERVATIVE_NULL control hypothesis"
            )
        if orthogonal_clusters_count < 2:
            next_round_constraints.append(
                "Expand orthogonal mechanism diversity to >= 2 distinct proximity clusters"
            )

        with conn:
            conn.execute(
                """
                INSERT INTO hypothesis_meta_reviews (
                    meta_id, domain, round_index, top_hypothesis_ids_json,
                    orthogonal_clusters_count, recurring_failure_modes_json,
                    next_round_constraints_json, selected_primary_id,
                    selected_control_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(meta_id) DO UPDATE SET
                    domain=excluded.domain,
                    round_index=excluded.round_index,
                    top_hypothesis_ids_json=excluded.top_hypothesis_ids_json,
                    orthogonal_clusters_count=excluded.orthogonal_clusters_count,
                    recurring_failure_modes_json=excluded.recurring_failure_modes_json,
                    next_round_constraints_json=excluded.next_round_constraints_json,
                    selected_primary_id=excluded.selected_primary_id,
                    selected_control_id=excluded.selected_control_id,
                    created_at=excluded.created_at
                """,
                (
                    meta_id,
                    domain,
                    round_index,
                    json.dumps(top_ids, ensure_ascii=False),
                    orthogonal_clusters_count,
                    json.dumps(recurring_failure_modes, ensure_ascii=False),
                    json.dumps(next_round_constraints, ensure_ascii=False),
                    selected_primary_id,
                    selected_control_id,
                    now,
                ),
            )
    finally:
        conn.close()

    tsv_written = None
    if args.tsv_out:
        tsv_p = Path(args.tsv_out).resolve()
        tsv_p.parent.mkdir(parents=True, exist_ok=True)
        ordered_cands = sorted(
            cands,
            key=lambda r: (
                0 if str(r["reflection_status"]) == "ELIGIBLE" else 1,
                -float(r["elo_rating"]),
                -int(r["wins"]),
                str(r["hypothesis_id"]),
            ),
        )
        fieldnames = [
            "hypothesis_id",
            "problem_id",
            "domain",
            "round_index",
            "category",
            "title",
            "reflection_status",
            "cluster_id",
            "elo_rating",
            "matches_played",
            "wins",
            "losses",
            "draws",
            "evolution_operator",
            "parent_ids",
            "selected_role",
            "falsified_prior_hit",
            "anomalies_explained_count",
            "source_dois",
        ]
        with open(tsv_p, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames, delimiter="\t", lineterminator="\n")
            writer.writeheader()
            for r in ordered_cands:
                hid = str(r["hypothesis_id"])
                rstat = str(r["reflection_status"])
                if hid == selected_primary_id:
                    role = "PRIMARY"
                elif hid == selected_control_id:
                    role = "CONTROL"
                elif rstat == "ELIGIBLE":
                    role = "CANDIDATE"
                else:
                    role = rstat
                parents = json.loads(r["parent_ids_json"] or "[]")
                anoms = json.loads(r["anomalies_explained_json"] or "[]")
                dois = json.loads(r["source_dois_json"] or "[]")
                writer.writerow(
                    {
                        "hypothesis_id": hid,
                        "problem_id": str(r["problem_id"] or ""),
                        "domain": str(r["domain"]),
                        "round_index": int(r["round_index"]),
                        "category": str(r["category"]),
                        "title": str(r["title"]),
                        "reflection_status": rstat,
                        "cluster_id": str(r["cluster_id"]),
                        "elo_rating": f"{float(r['elo_rating']):.2f}",
                        "matches_played": int(r["matches_played"]),
                        "wins": int(r["wins"]),
                        "losses": int(r["losses"]),
                        "draws": int(r["draws"]),
                        "evolution_operator": str(r["evolution_operator"]),
                        "parent_ids": ",".join(str(p) for p in parents),
                        "selected_role": role,
                        "falsified_prior_hit": str(r["falsified_prior_hit"] or ""),
                        "anomalies_explained_count": len(anoms),
                        "source_dois": ",".join(str(d) for d in dois),
                    }
                )
        tsv_written = str(tsv_p)

    _write_json_out(
        {
            "status": "META_REVIEW_RECORDED",
            "meta_id": meta_id,
            "domain": domain,
            "round_index": round_index,
            "total_candidates": len(cands),
            "eligible_count": len(eligible_rows),
            "top_hypothesis_ids": top_ids,
            "orthogonal_clusters_count": orthogonal_clusters_count,
            "recurring_failure_modes": recurring_failure_modes,
            "next_round_constraints": next_round_constraints,
            "selected_primary_id": selected_primary_id,
            "selected_control_id": selected_control_id,
            "tsv_out": tsv_written,
            "db": str(db_path),
        },
        args.output,
    )
    return 0


def cmd_scan_anomalies(args: argparse.Namespace) -> int:
    import anomaly_scanner  # type: ignore

    res = anomaly_scanner.scan_project_anomalies(
        args.results_dirs,
        ledger_path=args.ledger,
        project_root=args.project_root,
    )
    now = world_model._utc_now_iso()
    if args.db:
        with world_model._connect(Path(args.db)) as conn:
            world_model.ensure_schema(conn)
            for idx, item in enumerate(res["anomalies"], 1):
                aid = f"ANOM_{args.domain.upper()}_{idx:03d}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO anomaly_register (
                        anomaly_id, domain, anomaly_class, source_file, entity, metric,
                        observed_value, summary, suggested_seats_json, status, detected_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
                    """,
                    (
                        aid,
                        args.domain,
                        item["anomaly_class"],
                        item["source_file"],
                        item["entity"],
                        item["metric"],
                        item.get("value"),
                        item["summary"],
                        json.dumps(item.get("suggested_frontier_seats") or [], ensure_ascii=False),
                        now,
                    ),
                )
            conn.commit()
    _write_json_out(res, args.output)
    return 0


def cmd_register_platt_tree(args: argparse.Namespace) -> int:
    spec = json.loads(Path(args.tree_json).read_text(encoding="utf-8"))
    tree_id = str(spec.get("tree_id") or args.tree_id or "").strip()
    domain = str(spec.get("domain") or args.domain or "").strip()
    problem_statement = str(spec.get("problem_statement") or "").strip()
    hypotheses = spec.get("hypotheses") or []
    kill_tests = spec.get("kill_tests") or []
    routes = spec.get("routes") or []
    wf_mode = str(spec.get("workflow_mode") or "exploration").lower()

    errors: List[str] = []
    if not tree_id or not domain or not problem_statement:
        errors.append("PLATT_MISSING_METADATA: tree_id, domain, and problem_statement are required")

    cats = {str(h.get("category") or "").strip().upper() for h in hypotheses if isinstance(h, dict)}
    for req_cat in ("MECHANISTIC_OR_METHOD", "ARTIFACT_CONFOUNDER", "CONSERVATIVE_NULL"):
        if req_cat not in cats:
            errors.append(f"PLATT_MISSING_HYPOTHESIS_CATEGORY:{req_cat}")

    drylab_tests = [
        t for t in kill_tests
        if isinstance(t, dict)
        and str(t.get("execution_tier") or "").upper() == "DRYLAB_48H_KILL_TEST"
        and str(t.get("kill_threshold") or "").strip()
        and str(t.get("discriminating_observable") or "").strip()
    ]
    if not drylab_tests:
        errors.append("PLATT_MISSING_DRYLAB_48H_KILL_TEST_WITH_THRESHOLD")

    route_types = {str(r.get("route_type") or "").strip().upper() for r in routes if isinstance(r, dict)}
    for req_rt in ("SAFE_FLOOR", "FRONTIER_LEAP", "PARADIGM_INVERSION"):
        if req_rt not in route_types:
            errors.append(f"PLATT_MISSING_FRONTIER_ROUTE:{req_rt}")

    if errors:
        _write_json_out({"status": "PLATT-TREE-REJECTED", "tree_id": tree_id, "errors": errors}, args.output)
        return 1

    now = world_model._utc_now_iso()
    with world_model._connect(Path(args.db)) as conn:
        world_model.ensure_schema(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO platt_inference_trees (
                tree_id, domain, problem_statement, hypotheses_json, status, workflow_mode, created_at
            ) VALUES (?, ?, ?, ?, 'ACTIVE', ?, ?)
            """,
            (tree_id, domain, problem_statement, json.dumps(hypotheses, ensure_ascii=False), wf_mode, now),
        )
        for idx, kt in enumerate(kill_tests, 1):
            tid = str(kt.get("test_id") or f"{tree_id}_KT{idx:02d}")
            conn.execute(
                """
                INSERT OR REPLACE INTO platt_kill_tests (
                    test_id, tree_id, hypothesis_a, hypothesis_b, discriminating_observable,
                    pred_under_a, pred_under_b, pred_under_null, execution_tier,
                    kill_threshold, status, outcome_receipt_path, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    tree_id,
                    str(kt.get("hypothesis_a") or ""),
                    str(kt.get("hypothesis_b") or ""),
                    str(kt.get("discriminating_observable") or ""),
                    str(kt.get("pred_under_a") or ""),
                    str(kt.get("pred_under_b") or ""),
                    str(kt.get("pred_under_null") or ""),
                    str(kt.get("execution_tier") or "DRYLAB_48H_KILL_TEST"),
                    str(kt.get("kill_threshold") or ""),
                    str(kt.get("status") or "PENDING"),
                    str(kt.get("outcome_receipt_path") or ""),
                    now,
                ),
            )
        for idx, rt in enumerate(routes, 1):
            rid = str(rt.get("route_id") or f"{tree_id}_R{idx:02d}")
            conn.execute(
                """
                INSERT OR REPLACE INTO frontier_routes (
                    route_id, tree_id, route_type, archetype, title, rationale, blocking_keys_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    tree_id,
                    str(rt["route_type"]).upper(),
                    str(rt.get("archetype") or ""),
                    str(rt.get("title") or ""),
                    str(rt.get("rationale") or ""),
                    json.dumps(rt.get("blocking_keys") or [], ensure_ascii=False),
                    now,
                ),
            )
        conn.commit()

    rep = {
        "status": "PLATT-TREE-REGISTERED",
        "tree_id": tree_id,
        "domain": domain,
        "workflow_mode": wf_mode,
        "hypotheses_count": len(hypotheses),
        "kill_tests_count": len(kill_tests),
        "routes_count": len(routes),
    }
    _write_json_out(rep, args.output)
    return 0


def cmd_record_kill_test(args: argparse.Namespace) -> int:
    now = world_model._utc_now_iso()
    with world_model._connect(Path(args.db)) as conn:
        world_model.ensure_schema(conn)
        row = conn.execute("SELECT test_id FROM platt_kill_tests WHERE test_id = ?", (args.test_id,)).fetchone()
        if row is None:
            _write_json_out({"status": "NOT_FOUND", "test_id": args.test_id}, args.output)
            return 1
        conn.execute(
            "UPDATE platt_kill_tests SET status = ?, outcome_receipt_path = ?, updated_at = ? WHERE test_id = ?",
            (args.status, args.receipt_path or "", now, args.test_id),
        )
        conn.commit()
    _write_json_out({"status": "KILL-TEST-UPDATED", "test_id": args.test_id, "outcome": args.status}, args.output)
    return 0


def cmd_load_frontier_priors(args: argparse.Namespace) -> int:
    import evidence_pack  # type: ignore

    priors_p = (
        Path(args.priors_json).expanduser().resolve()
        if args.priors_json
        else (Path(__file__).resolve().parent.parent / "resources" / "frontier_exemplar_priors.json")
    )
    if not priors_p.exists():
        _write_json_out({"status": "PRIORS-MISSING", "path": str(priors_p)}, args.output)
        return 1
    raw_txt = priors_p.read_text(encoding="utf-8")
    data = json.loads(raw_txt)
    calc_sha = evidence_pack.canonical_payload_sha256(data, "priors_sha256")
    decl_sha = str(data.get("priors_sha256") or "").lower()
    jargon_hits = evidence_pack.scan_public_jargon_lines(raw_txt.splitlines(), priors_p.name)
    if calc_sha != decl_sha:
        _write_json_out(
            {"status": "PRIORS-SHA-MISMATCH", "expected": decl_sha, "computed": calc_sha},
            args.output,
        )
        return 1
    if jargon_hits:
        _write_json_out({"status": "PRIORS-JARGON-REJECTED", "jargon_hits": jargon_hits}, args.output)
        return 1
    out = {
        "status": "PRIORS-VERIFIED",
        "priors_tag": "UNVERIFIED_EXTERNAL_PRIOR",
        "priors_sha256": calc_sha,
        "template_count": len(data.get("archetype_templates") or []),
        "archetype_templates": data.get("archetype_templates") or [],
    }
    _write_json_out(out, args.output)
    return 0


def cmd_council_index(args: argparse.Namespace) -> int:
    import council_fsm  # type: ignore
    import council_router  # type: ignore
    import surface_indexer  # type: ignore

    manifest = surface_indexer.build_surface_manifest(
        args.project_dir,
        active_scope_config=args.active_scope_config,
        chunk_lines=int(args.chunk_lines),
        include_files=args.include_files or None,
    )
    if args.manifest_out:
        mp = Path(args.manifest_out).expanduser().resolve()
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    seats = [s.strip() for s in str(args.seats).split(",") if s.strip()]
    slices = surface_indexer.partition_slices(manifest, seat_ids=seats, mode=args.workflow_mode)
    init_rep = council_fsm.init_run(
        args.council_db,
        run_id=args.run_id,
        project_dir=args.project_dir,
        manifest=manifest,
        workflow_mode=args.workflow_mode,
        tier=args.tier,
        seat_assignments=slices,
    )
    drifts = council_router.detect_cross_file_version_drift(manifest, args.project_dir)
    rep = {
        "status": "COUNCIL-INDEXED",
        "run": init_rep,
        "manifest_sha256": manifest["manifest_sha256"],
        "total_files": manifest["total_files"],
        "total_chunks": manifest["total_chunks"],
        "seat_chunk_counts": {k: len(v["chunk_ids"]) for k, v in slices.items()},
        "cross_file_version_drifts": drifts,
    }
    _write_json_out(rep, args.output)
    return 0


def cmd_council_ingest(args: argparse.Namespace) -> int:
    import council_fsm  # type: ignore

    receipt = json.loads(Path(args.receipt_json).read_text(encoding="utf-8"))
    res = council_fsm.ingest_seat_receipt(
        args.council_db,
        args.run_id,
        receipt,
        args.project_dir,
        sweep_round=int(args.sweep_round),
    )
    _write_json_out(res, args.output)
    return 0 if res.get("accepted") else 1


def cmd_council_route(args: argparse.Namespace) -> int:
    import council_router  # type: ignore

    res = council_router.route_council_round(args.council_db, args.run_id, args.project_dir)
    _write_json_out(res, args.output)
    return 1 if res.get("blocked_by_uncovered") else 0


def cmd_council_status(args: argparse.Namespace) -> int:
    import council_fsm  # type: ignore

    res = council_fsm.get_council_status(args.council_db, run_id=args.run_id)
    _write_json_out(res, args.output)
    return 0


def cmd_council_close_ticket(args: argparse.Namespace) -> int:
    import council_fsm  # type: ignore

    res = council_fsm.close_ticket(
        args.council_db,
        args.ticket_id,
        args.project_dir,
        acceptance_passed=bool(args.acceptance_passed),
        resolution_mode=args.resolution_mode,
        verification_stdout=args.verification_stdout or "",
        disclosure_proof=args.disclosure_proof or "",
    )
    _write_json_out(res, args.output)
    return 0 if res.get("closed") else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Gewu L0.5 Empirical Knowledge Condensation & InsightPro Adapter")
    sub = p.add_subparsers(dest="command", required=True)

    ap = sub.add_parser("add-problem", help="Record an open domain problem into research_world.sqlite")
    ap.add_argument("--db", required=True)
    ap.add_argument("--problem-id", required=True)
    ap.add_argument("--domain", required=True)
    ap.add_argument("--statement", required=True)
    ap.add_argument("--scope", default="")
    ap.add_argument("--source-origin", choices=list(PROBLEM_ORIGINS), default="biomedical_curated")
    ap.add_argument("--external-ref-id", default="")
    ap.add_argument("--source-dois", default="")
    ap.add_argument("--status", choices=list(PROBLEM_STATUSES), default="OPEN")
    ap.add_argument("--output", default=None)

    ai = sub.add_parser("add-insight", help="Record a 6-field empirical insight card into research_world.sqlite")
    ai.add_argument("--db", required=True)
    ai.add_argument("--insight-id", required=True)
    ai.add_argument("--domain", required=True)
    ai.add_argument("--problem-id", default=None)
    ai.add_argument("--claim-text", required=True)
    ai.add_argument("--mechanism", default="")
    ai.add_argument("--applicability-boundary", required=True)
    ai.add_argument("--evidence-tier", choices=list(EVIDENCE_TIERS), required=True)
    ai.add_argument("--confounder-risks", default="")
    ai.add_argument("--source-dois", default="")
    ai.add_argument("--cite-check-verified", action="store_true")
    ai.add_argument("--source-origin", choices=list(PROBLEM_ORIGINS), default="biomedical_curated")
    ai.add_argument("--external-ref-id", default="")
    ai.add_argument("--linked-blind-id", default="")
    ai.add_argument("--linked-claim-id", default="")
    ai.add_argument("--output", default=None)

    qr = sub.add_parser("query", help="Search condensed empirical problems and insights via FTS5 BM25")
    qr.add_argument("--db", required=True)
    qr.add_argument("--q", default="")
    qr.add_argument("--kind", choices=["all", "problem", "insight"], default="all")
    qr.add_argument("--domain", default=None)
    qr.add_argument("--evidence-tier", choices=list(EVIDENCE_TIERS), default=None)
    qr.add_argument("--replication-status", choices=list(REPLICATION_STATUSES), default=None)
    qr.add_argument("--limit", type=int, default=20)
    qr.add_argument("--output", default=None)

    rr = sub.add_parser("record-replication", help="Record local replication/falsification outcome for an insight")
    rr.add_argument("--db", required=True)
    rr.add_argument("--insight-id", required=True)
    rr.add_argument("--status", choices=list(REPLICATION_STATUSES), required=True)
    rr.add_argument("--linked-claim-id", default=None)
    rr.add_argument("--notes", default="")
    rr.add_argument("--wiki-md", default=None)
    rr.add_argument("--output", default=None)

    cd = sub.add_parser("condense", help="Emit single-context CONDENSED_DOMAIN_KB.json (+ optional Markdown brief)")
    cd.add_argument("--db", required=True)
    cd.add_argument("--output", required=True)
    cd.add_argument("--md-out", default=None)

    ec = sub.add_parser("export-context", help="Emit signed domain_knowledge_context JSON for evidence_bundle.json")
    ec.add_argument("--db", required=True)
    ec.add_argument("--output", required=True)

    qi = sub.add_parser("query-insightpro", help="Read-only query against optional local InsightPro library.db")
    qi.add_argument("--insightpro-db", default=None)
    qi.add_argument("--q", default=None)
    qi.add_argument("--show", default=None)
    qi.add_argument("--paper", default=None)
    qi.add_argument("--list-domains", action="store_true")
    qi.add_argument("--kind", choices=["problem", "insight"], default=None)
    qi.add_argument("--unit", default=None)
    qi.add_argument("--limit", type=int, default=12)
    qi.add_argument("--output", default=None)

    ii = sub.add_parser("import-insightpro", help="Import selected InsightPro entries into research_world.sqlite as unverified priors")
    ii.add_argument("--insightpro-db", default=None)
    ii.add_argument("--db", required=True)
    ii.add_argument("--entry-ids", required=True)
    ii.add_argument("--domain-override", default=None)
    ii.add_argument("--output", default=None)

    rh = sub.add_parser("register-hypothesis", help="Register hypothesis candidate(s) with 3-Knife Reflection gate")
    rh.add_argument("--db", required=True)
    rh.add_argument("--hypothesis-id", default=None)
    rh.add_argument("--domain", default=None)
    rh.add_argument("--problem-id", default="")
    rh.add_argument("--round", type=int, default=1)
    rh.add_argument("--category", choices=list(HYPOTHESIS_CATEGORIES), default=None)
    rh.add_argument("--title", default="")
    rh.add_argument("--statement", default="")
    rh.add_argument("--mechanism-tags", default="")
    rh.add_argument("--sub-assumptions-json", default="[]")
    rh.add_argument("--anomalies-explained", default="")
    rh.add_argument("--falsification-simulation", default="")
    rh.add_argument("--differentiation-note", default="")
    rh.add_argument("--source-dois", default="")
    rh.add_argument("--allow-incomplete", action="store_true")
    rh.add_argument("--hypotheses-json", default=None)
    rh.add_argument("--output", default=None)

    cp = sub.add_parser("cluster-proximity", help="Cluster eligible hypotheses by unweighted Jaccard similarity")
    cp.add_argument("--db", required=True)
    cp.add_argument("--domain", required=True)
    cp.add_argument("--sim-threshold", type=float, default=0.60)
    cp.add_argument("--no-merge", action="store_true")
    cp.add_argument("--output", default=None)

    rd = sub.add_parser("record-debate", help="Record pairwise scientific debate and update exact Elo ratings")
    rd.add_argument("--db", required=True)
    rd.add_argument("--match-id", default=None)
    rd.add_argument("--domain", default=None)
    rd.add_argument("--round", type=int, default=1)
    rd.add_argument("--hypothesis-a", default=None)
    rd.add_argument("--hypothesis-b", default=None)
    rd.add_argument("--outcome", choices=list(DEBATE_OUTCOMES), default=None)
    rd.add_argument("--k-factor", type=float, default=32.0)
    rd.add_argument("--failure-tags", default="")
    rd.add_argument("--rationale", default="")
    rd.add_argument("--debates-json", default=None)
    rd.add_argument("--output", default=None)

    eh = sub.add_parser("evolve-hypothesis", help="Non-destructively evolve child hypothesis via 4 tournament operators")
    eh.add_argument("--db", required=True)
    eh.add_argument("--child-id", required=True)
    eh.add_argument("--domain", required=True)
    eh.add_argument("--round", type=int, default=2)
    eh.add_argument("--operator", choices=["GROUNDING", "COMBINATION", "SIMPLIFICATION", "OUT_OF_BOX"], required=True)
    eh.add_argument("--parent-ids", default="")
    eh.add_argument("--category", choices=list(HYPOTHESIS_CATEGORIES), default=None)
    eh.add_argument("--title", required=True)
    eh.add_argument("--statement", required=True)
    eh.add_argument("--mechanism-tags", default="")
    eh.add_argument("--sub-assumptions-json", default="[]")
    eh.add_argument("--anomalies-explained", default="")
    eh.add_argument("--falsification-simulation", default="")
    eh.add_argument("--differentiation-note", default="")
    eh.add_argument("--addressed-pitfalls", default="")
    eh.add_argument("--source-dois", default="")
    eh.add_argument("--strict-meta-constraints", action="store_true")
    eh.add_argument("--allow-incomplete", action="store_true")
    eh.add_argument("--output", default=None)

    mr = sub.add_parser("meta-review", help="Synthesize recurring failure modes, select primary/control, and export TSV")
    mr.add_argument("--db", required=True)
    mr.add_argument("--domain", required=True)
    mr.add_argument("--round", type=int, default=1)
    mr.add_argument("--meta-id", default=None)
    mr.add_argument("--top-k", type=int, default=5)
    mr.add_argument("--tsv-out", default=None)
    mr.add_argument("--output", default=None)

    sa = sub.add_parser("scan-anomalies", help="Full-table zero-truncation Anomaly-First paradox scanner")
    sa.add_argument("--results-dirs", nargs="+", required=True)
    sa.add_argument("--ledger", default=None)
    sa.add_argument("--project-root", default=None)
    sa.add_argument("--db", default=None)
    sa.add_argument("--domain", default="compbio")
    sa.add_argument("--output", default=None)

    pt = sub.add_parser("register-platt-tree", help="Register fail-closed Platt (1964) Strong Inference tree + 3 routes")
    pt.add_argument("--db", required=True)
    pt.add_argument("--tree-json", required=True)
    pt.add_argument("--tree-id", default=None)
    pt.add_argument("--domain", default=None)
    pt.add_argument("--output", default=None)

    rk = sub.add_parser("record-kill-test", help="Record outcome of a Platt dry-lab or wet-lab kill test")
    rk.add_argument("--db", required=True)
    rk.add_argument("--test-id", required=True)
    rk.add_argument("--status", choices=["PENDING", "PASSED", "KILLED", "INCONCLUSIVE"], required=True)
    rk.add_argument("--receipt-path", default="")
    rk.add_argument("--output", default=None)

    fp = sub.add_parser("load-frontier-priors", help="Verify SHA-256 and load read-only 20K frontier exemplar priors")
    fp.add_argument("--priors-json", default=None)
    fp.add_argument("--output", default=None)

    ci = sub.add_parser("council-index", help="Build 100%%-coverage surface manifest, init council FSM, check version drift")
    ci.add_argument("--council-db", required=True)
    ci.add_argument("--project-dir", required=True)
    ci.add_argument("--run-id", required=True)
    ci.add_argument("--seats", default="V1,V2,V3,V4,V5,V6,V7,V8,V9,V10")
    ci.add_argument("--tier", choices=["T1", "T2", "T3"], default="T2")
    ci.add_argument("--workflow-mode", choices=["freeze", "exploration"], default="freeze")
    ci.add_argument("--active-scope-config", default=None)
    ci.add_argument("--include-files", nargs="*", default=None)
    ci.add_argument("--chunk-lines", type=int, default=250)
    ci.add_argument("--manifest-out", default=None)
    ci.add_argument("--output", default=None)

    cing = sub.add_parser("council-ingest", help="Validate tail-half disk anchors and ingest one seat receipt")
    cing.add_argument("--council-db", required=True)
    cing.add_argument("--run-id", required=True)
    cing.add_argument("--project-dir", required=True)
    cing.add_argument("--receipt-json", required=True)
    cing.add_argument("--sweep-round", type=int, default=0)
    cing.add_argument("--output", default=None)

    cr = sub.add_parser("council-route", help="Zero-LLM 4-bucket council router (blocks if UNCOVERED_SURFACE non-empty)")
    cr.add_argument("--council-db", required=True)
    cr.add_argument("--run-id", required=True)
    cr.add_argument("--project-dir", required=True)
    cr.add_argument("--output", default=None)

    cs = sub.add_parser("council-status", help="Print compaction-immune council FSM status and next required action")
    cs.add_argument("--council-db", required=True)
    cs.add_argument("--run-id", default=None)
    cs.add_argument("--output", default=None)

    cct = sub.add_parser("council-close-ticket", help="Fail-closed ticket closure requiring disk SHA change + passing verification")
    cct.add_argument("--council-db", required=True)
    cct.add_argument("--ticket-id", required=True)
    cct.add_argument("--project-dir", required=True)
    cct.add_argument("--acceptance-passed", action="store_true")
    cct.add_argument("--resolution-mode", choices=["FIXED", "WONTFIX_DISCLOSED"], default="FIXED")
    cct.add_argument("--verification-stdout", default="")
    cct.add_argument("--disclosure-proof", default="")
    cct.add_argument("--output", default=None)

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "add-problem": cmd_add_problem,
        "add-insight": cmd_add_insight,
        "query": cmd_query,
        "record-replication": cmd_record_replication,
        "condense": cmd_condense,
        "export-context": cmd_export_context,
        "query-insightpro": cmd_query_insightpro,
        "import-insightpro": cmd_import_insightpro,
        "register-hypothesis": cmd_register_hypothesis,
        "cluster-proximity": cmd_cluster_proximity,
        "record-debate": cmd_record_debate,
        "evolve-hypothesis": cmd_evolve_hypothesis,
        "meta-review": cmd_meta_review,
        "scan-anomalies": cmd_scan_anomalies,
        "register-platt-tree": cmd_register_platt_tree,
        "record-kill-test": cmd_record_kill_test,
        "load-frontier-priors": cmd_load_frontier_priors,
        "council-index": cmd_council_index,
        "council-ingest": cmd_council_ingest,
        "council-route": cmd_council_route,
        "council-status": cmd_council_status,
        "council-close-ticket": cmd_council_close_ticket,
    }
    return int(dispatch[args.command](args))


if __name__ == "__main__":
    raise SystemExit(main())
