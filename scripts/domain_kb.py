#!/usr/bin/env python3
"""
domain_kb.py — L0.5 Empirical Knowledge Condensation Engine and Optional Read-Only
InsightPro Adapter for Gewu (格物) Empirical Research OS (100% Python 3.9+ stdlib).
"""
# UNIT_OF_INFERENCE: domain_knowledge_card
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple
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
    conn.executescript(world_model.SCHEMA_SQL)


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
    }
    return int(dispatch[args.command](args))


if __name__ == "__main__":
    raise SystemExit(main())
