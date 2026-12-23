#!/usr/bin/env python3
"""
world_model.py — Structured SQLite Research World Model, Blind Arena, and Power
Design Engine for Gewu (格物) Empirical Research OS (100% Python 3.9+ standard library).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import hmac
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json_out(data: Any, output_path: Optional[str]) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    """Acklam's rational approximation to the standard normal inverse CDF."""
    if not (0.0 < p < 1.0):
        raise ValueError(f"Probability p must lie in (0, 1), got {p}")
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    if p > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
        ((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0
    )


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def tokenize_fts(text: str) -> List[str]:
    """Tokenize ASCII words/numbers and Chinese character bigrams for SQLite FTS5."""
    parts = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", str(text or "").lower())
    out: List[str] = []
    seen = set()
    for p in parts:
        if re.search(r"[\u4e00-\u9fff]", p):
            grams = [p] if len(p) == 1 else [p[i : i + 2] for i in range(len(p) - 1)]
        else:
            grams = [p]
        for g in grams:
            if g not in seen:
                seen.add(g)
                out.append(g)
    return out


def refresh_domain_kb_fts(
    conn: sqlite3.Connection, entry_id: str, entry_kind: str, domain: str, content: str
) -> None:
    """Refresh one row in domain_kb_fts when domain_problems/domain_insights changes."""
    has_fts = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='domain_kb_fts'"
    ).fetchone()
    if has_fts is None:
        return
    conn.execute(
        "DELETE FROM domain_kb_fts WHERE entry_id = ? AND entry_kind = ?",
        (entry_id, entry_kind),
    )
    toks = tokenize_fts(" ".join([entry_id, domain, content]))
    conn.execute(
        "INSERT INTO domain_kb_fts (entry_id, entry_kind, domain, content) VALUES (?, ?, ?, ?)",
        (entry_id, entry_kind, domain, " ".join(toks)),
    )


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS cohorts (
    cohort_id TEXT PRIMARY KEY,
    accession TEXT NOT NULL,
    regimen TEXT NOT NULL,
    modality TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN (
        'DISCOVERY',
        'VALIDATION_LOCKED',
        'SPECIFICITY_CONTROL',
        'PHARMACODYNAMIC_ONLY'
    )),
    total_n INTEGER NOT NULL,
    clean_pretreat_tumor_n INTEGER NOT NULL,
    gene_coverage REAL NOT NULL DEFAULT 1.0,
    confounder_traps TEXT NOT NULL DEFAULT '',
    data_sha256 TEXT NOT NULL DEFAULT '',
    registered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prior_studies (
    study_id TEXT PRIMARY KEY,
    citation TEXT NOT NULL,
    claimed_mechanism TEXT NOT NULL,
    reported_n INTEGER NOT NULL,
    pre_post_confounded INTEGER NOT NULL DEFAULT 0,
    site_confounded INTEGER NOT NULL DEFAULT 0,
    platform_limitation TEXT NOT NULL DEFAULT '',
    replication_verdict TEXT NOT NULL DEFAULT 'PENDING',
    effect_shrinkage REAL
);

CREATE TABLE IF NOT EXISTS blind_registry (
    blind_id TEXT PRIMARY KEY,
    real_name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL CHECK (category IN (
        'PRIOR_LITERATURE',
        'NOVEL_STOICHIOMETRY',
        'CONFOUNDER_CONTROL'
    )),
    definition_json TEXT NOT NULL,
    sealed_sha256 TEXT NOT NULL,
    sealed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS arena_verdicts (
    blind_id TEXT PRIMARY KEY,
    meta_effect_g REAL,
    meta_ci_low REAL,
    meta_ci_high REAL,
    meta_p REAL,
    meta_fdr REAL,
    heterogeneity_i2 REAL,
    venet_emp_p REAL,
    lrt_inc_p REAL,
    specificity_ctrl_g REAL,
    loco_sign_stable INTEGER,
    final_verdict TEXT NOT NULL,
    fail_reasons TEXT NOT NULL DEFAULT '',
    evaluated_at TEXT NOT NULL,
    FOREIGN KEY (blind_id) REFERENCES blind_registry(blind_id)
);

CREATE TABLE IF NOT EXISTS validation_locks (
    lock_id TEXT PRIMARY KEY,
    target_assay TEXT NOT NULL,
    frozen_model_json TEXT NOT NULL,
    frozen_sha256 TEXT NOT NULL,
    locked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lab_work_orders (
    order_id TEXT PRIMARY KEY,
    audience TEXT NOT NULL CHECK (audience IN ('PI', 'CLINICAL_BIOBANK', 'PATHOLOGY', 'WET_LAB')),
    assay_platform TEXT NOT NULL,
    required_n_total INTEGER NOT NULL,
    power_target REAL NOT NULL,
    alpha_level REAL NOT NULL,
    deliverable_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS arena_runs (
    arena_id TEXT PRIMARY KEY,
    sealed_at TEXT NOT NULL,
    sealed_count INTEGER NOT NULL,
    blinded_sha256 TEXT NOT NULL,
    seal_entry_sha256 TEXT NOT NULL,
    unsealed INTEGER NOT NULL DEFAULT 0,
    unsealed_at TEXT,
    unseal_entry_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS exploratory_trials (
    trial_id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp_utc TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    target_files TEXT NOT NULL,
    metric_key TEXT NOT NULL,
    direction TEXT NOT NULL,
    baseline_val REAL,
    observed_val REAL,
    delta REAL,
    decision TEXT NOT NULL,
    restore_mode TEXT NOT NULL,
    reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS defect_tickets (
    ticket_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    source_pillar TEXT NOT NULL CHECK (source_pillar IN ('gewu', 'danqing', 'wenshu', 'steward')),
    target_pillar TEXT NOT NULL CHECK (target_pillar IN ('gewu', 'danqing', 'wenshu', 'research_world')),
    severity TEXT NOT NULL CHECK (severity IN ('CRITICAL', 'HIGH', 'WARNING')),
    category TEXT NOT NULL CHECK (category IN (
        'EXECUTION_DRIFT',
        'IMAGE_DUPLICATION',
        'SOURCE_DATA_MISMATCH',
        'CITATION_ENTAILMENT',
        'EQUATOR_OMISSION',
        'STEALTH_FILLER',
        'OVERCLAIM',
        'RETRACTION_ALERT',
        'REBUTTAL_EXPERIMENT_REQUIRED'
    )),
    claim_id TEXT,
    evidence_path TEXT NOT NULL,
    blocking INTEGER NOT NULL CHECK (blocking IN (0, 1)),
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'MITIGATED', 'CLOSED_VERIFIED', 'WONTFIX_DISCLOSED')),
    created_at_utc TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    ticket_bundle_sha256 TEXT NOT NULL DEFAULT '',
    ingested_at TEXT NOT NULL,
    rebuttal_spec_json TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS domain_problems (
    problem_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    statement TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT '',
    source_origin TEXT NOT NULL CHECK (source_origin IN (
        'biomedical_curated', 'zotero_local', 'literature_api', 'insightpro_external'
    )),
    external_ref_id TEXT NOT NULL DEFAULT '',
    source_dois_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'PARTIALLY_ADDRESSED', 'RESOLVED', 'SUPERSEDED')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS domain_insights (
    insight_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    problem_id TEXT,
    claim_text TEXT NOT NULL,
    mechanism TEXT NOT NULL DEFAULT '',
    applicability_boundary TEXT NOT NULL,
    evidence_tier TEXT NOT NULL CHECK (evidence_tier IN (
        'DESCRIPTIVE_OBSERVATIONAL',
        'ASSOCIATIVE_COHORT',
        'PREDICTIVE_VALIDATED',
        'CAUSAL_PERTURBED',
        'CLINICAL_PROSPECTIVE',
        'UNVERIFIED_EXTERNAL_PRIOR'
    )),
    confounder_risks TEXT NOT NULL DEFAULT '',
    source_dois_json TEXT NOT NULL DEFAULT '[]',
    cite_check_verified INTEGER NOT NULL DEFAULT 0 CHECK (cite_check_verified IN (0, 1)),
    source_origin TEXT NOT NULL CHECK (source_origin IN (
        'biomedical_curated', 'zotero_local', 'literature_api', 'insightpro_external'
    )),
    external_ref_id TEXT NOT NULL DEFAULT '',
    local_replication_status TEXT NOT NULL DEFAULT 'PENDING' CHECK (local_replication_status IN (
        'PENDING', 'REPLICATED', 'PARTIAL', 'FALSIFIED', 'NOT_EVALUABLE'
    )),
    linked_blind_id TEXT NOT NULL DEFAULT '',
    linked_claim_id TEXT NOT NULL DEFAULT '',
    replication_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (problem_id) REFERENCES domain_problems(problem_id)
);

CREATE VIRTUAL TABLE IF NOT EXISTS domain_kb_fts USING fts5(
    entry_id UNINDEXED,
    entry_kind UNINDEXED,
    domain,
    content
);

CREATE TABLE IF NOT EXISTS hypothesis_candidates (
    hypothesis_id TEXT PRIMARY KEY,
    problem_id TEXT DEFAULT '',
    domain TEXT NOT NULL,
    round_index INTEGER NOT NULL DEFAULT 1,
    category TEXT NOT NULL CHECK (category IN (
        'MECHANISTIC_OR_METHOD',
        'ARTIFACT_CONFOUNDER',
        'CONSERVATIVE_NULL'
    )),
    title TEXT NOT NULL,
    statement TEXT NOT NULL,
    mechanism_tags_json TEXT NOT NULL DEFAULT '[]',
    sub_assumptions_json TEXT NOT NULL DEFAULT '[]',
    anomalies_explained_json TEXT NOT NULL DEFAULT '[]',
    falsification_simulation TEXT NOT NULL DEFAULT '',
    differentiation_note TEXT NOT NULL DEFAULT '',
    falsified_prior_hit TEXT NOT NULL DEFAULT '',
    reflection_status TEXT NOT NULL CHECK (reflection_status IN (
        'ELIGIBLE',
        'VETOED_SUB_ASSUMPTION',
        'VETOED_FALSIFIED_PRIOR',
        'REDUNDANT_CLUSTER_MERGED'
    )),
    cluster_id TEXT NOT NULL DEFAULT '',
    elo_rating REAL NOT NULL DEFAULT 1200.0,
    matches_played INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    draws INTEGER NOT NULL DEFAULT 0,
    parent_ids_json TEXT NOT NULL DEFAULT '[]',
    evolution_operator TEXT NOT NULL DEFAULT 'INITIAL' CHECK (evolution_operator IN (
        'INITIAL',
        'GROUNDING',
        'COMBINATION',
        'SIMPLIFICATION',
        'OUT_OF_BOX'
    )),
    addressed_pitfalls_json TEXT NOT NULL DEFAULT '[]',
    source_dois_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hypothesis_debates (
    match_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    round_index INTEGER NOT NULL DEFAULT 1,
    hypothesis_a TEXT NOT NULL,
    hypothesis_b TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('A_WIN', 'B_WIN', 'DRAW')),
    k_factor REAL NOT NULL,
    elo_a_before REAL NOT NULL,
    elo_a_after REAL NOT NULL,
    elo_b_before REAL NOT NULL,
    elo_b_after REAL NOT NULL,
    failure_tags_json TEXT NOT NULL DEFAULT '[]',
    rationale TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hypothesis_meta_reviews (
    meta_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    round_index INTEGER NOT NULL DEFAULT 1,
    top_hypothesis_ids_json TEXT NOT NULL DEFAULT '[]',
    orthogonal_clusters_count INTEGER NOT NULL DEFAULT 0,
    recurring_failure_modes_json TEXT NOT NULL DEFAULT '[]',
    next_round_constraints_json TEXT NOT NULL DEFAULT '[]',
    selected_primary_id TEXT NOT NULL DEFAULT '',
    selected_control_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS molecule_ontology (
    symbol TEXT PRIMARY KEY,
    signaling_mode TEXT NOT NULL CHECK (signaling_mode IN (
        'juxtacrine_trans', 'paracrine_trans', 'autocrine_cis',
        'intracellular', 'secreted', 'nuclear_tf', 'receptor', 'unknown'
    )),
    compartment TEXT NOT NULL DEFAULT '',
    binding_partners_json TEXT NOT NULL DEFAULT '[]',
    assay_caveats TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS causal_dag (
    edge_id TEXT PRIMARY KEY,
    source_node TEXT NOT NULL,
    target_node TEXT NOT NULL,
    edge_type TEXT NOT NULL CHECK (edge_type IN (
        'direct_causal', 'mediator', 'confounder', 'collider', 'instrument', 'exploratory'
    )),
    mediator_node TEXT NOT NULL DEFAULT '',
    adjustment_rule TEXT NOT NULL DEFAULT '',
    evidence_note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collaborator_profile (
    note_id TEXT PRIMARY KEY,
    collaborator_name TEXT NOT NULL,
    domain_focus TEXT NOT NULL DEFAULT '',
    recurring_question TEXT NOT NULL,
    anticipated_followup TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'HIGH',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_rounds (
    round_id TEXT PRIMARY KEY,
    round_index INTEGER NOT NULL,
    cohort_n INTEGER NOT NULL,
    endpoints_json TEXT NOT NULL DEFAULT '[]',
    null_claims_json TEXT NOT NULL DEFAULT '[]',
    primary_method TEXT NOT NULL DEFAULT '',
    ledger_sha256 TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS anomaly_register (
    anomaly_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    anomaly_class TEXT NOT NULL,
    source_file TEXT NOT NULL,
    entity TEXT NOT NULL,
    metric TEXT NOT NULL,
    observed_value REAL,
    summary TEXT NOT NULL,
    suggested_seats_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'OPEN',
    detected_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS platt_inference_trees (
    tree_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    problem_statement TEXT NOT NULL,
    hypotheses_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    workflow_mode TEXT NOT NULL DEFAULT 'exploration' CHECK (workflow_mode IN ('exploration', 'freeze')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS platt_kill_tests (
    test_id TEXT PRIMARY KEY,
    tree_id TEXT NOT NULL,
    hypothesis_a TEXT NOT NULL,
    hypothesis_b TEXT NOT NULL,
    discriminating_observable TEXT NOT NULL,
    pred_under_a TEXT NOT NULL,
    pred_under_b TEXT NOT NULL,
    pred_under_null TEXT NOT NULL DEFAULT '',
    execution_tier TEXT NOT NULL CHECK (execution_tier IN ('DRYLAB_48H_KILL_TEST', 'WETLAB_MINIMAL_CRUCIAL')),
    kill_threshold TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'PASSED', 'KILLED', 'INCONCLUSIVE')),
    outcome_receipt_path TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (tree_id) REFERENCES platt_inference_trees(tree_id)
);

CREATE TABLE IF NOT EXISTS frontier_routes (
    route_id TEXT PRIMARY KEY,
    tree_id TEXT NOT NULL,
    route_type TEXT NOT NULL CHECK (route_type IN ('SAFE_FLOOR', 'FRONTIER_LEAP', 'PARADIGM_INVERSION')),
    archetype TEXT NOT NULL,
    title TEXT NOT NULL,
    rationale TEXT NOT NULL,
    blocking_keys_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    FOREIGN KEY (tree_id) REFERENCES platt_inference_trees(tree_id)
);

CREATE TABLE IF NOT EXISTS exploration_sessions (
    session_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    workflow_mode TEXT NOT NULL DEFAULT 'exploration' CHECK (workflow_mode IN ('exploration', 'freeze')),
    deliverable_profile TEXT NOT NULL DEFAULT 'P5_FAST_EXPLORATION',
    status TEXT NOT NULL DEFAULT 'OPEN',
    seal_eligible INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Initialize schema and migrate legacy defect_tickets DDL if lacking P6 constraints/columns."""
    conn.executescript(SCHEMA_SQL)
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='defect_tickets'"
    ).fetchone()
    if row is None:
        return
    ddl = str(row[0] or "")
    existing_cols = [str(r[1]) for r in conn.execute("PRAGMA table_info(defect_tickets)").fetchall()]
    needs_migration = (
        "REBUTTAL_EXPERIMENT_REQUIRED" not in ddl
        or "rebuttal_spec_json" not in existing_cols
    )
    if not needs_migration:
        return

    target_cols = [
        "ticket_id",
        "project_id",
        "source_pillar",
        "target_pillar",
        "severity",
        "category",
        "claim_id",
        "evidence_path",
        "blocking",
        "status",
        "created_at_utc",
        "detail",
        "ticket_bundle_sha256",
        "ingested_at",
        "rebuttal_spec_json",
    ]
    shared_cols = [c for c in target_cols if c in existing_cols]
    cols_csv = ", ".join(shared_cols)
    with conn:
        conn.execute("DROP TABLE IF EXISTS defect_tickets_migrated_tmp")
        conn.execute(
            """
            CREATE TABLE defect_tickets_migrated_tmp (
                ticket_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                source_pillar TEXT NOT NULL CHECK (source_pillar IN ('gewu', 'danqing', 'wenshu', 'steward')),
                target_pillar TEXT NOT NULL CHECK (target_pillar IN ('gewu', 'danqing', 'wenshu', 'research_world')),
                severity TEXT NOT NULL CHECK (severity IN ('CRITICAL', 'HIGH', 'WARNING')),
                category TEXT NOT NULL CHECK (category IN (
                    'EXECUTION_DRIFT',
                    'IMAGE_DUPLICATION',
                    'SOURCE_DATA_MISMATCH',
                    'CITATION_ENTAILMENT',
                    'EQUATOR_OMISSION',
                    'STEALTH_FILLER',
                    'OVERCLAIM',
                    'RETRACTION_ALERT',
                    'REBUTTAL_EXPERIMENT_REQUIRED'
                )),
                claim_id TEXT,
                evidence_path TEXT NOT NULL,
                blocking INTEGER NOT NULL CHECK (blocking IN (0, 1)),
                status TEXT NOT NULL CHECK (status IN ('OPEN', 'MITIGATED', 'CLOSED_VERIFIED', 'WONTFIX_DISCLOSED')),
                created_at_utc TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                ticket_bundle_sha256 TEXT NOT NULL DEFAULT '',
                ingested_at TEXT NOT NULL,
                rebuttal_spec_json TEXT NOT NULL DEFAULT ''
            )
            """
        )
        if shared_cols:
            conn.execute(
                f"INSERT INTO defect_tickets_migrated_tmp ({cols_csv}) SELECT {cols_csv} FROM defect_tickets"
            )
        conn.execute("DROP TABLE defect_tickets")
        conn.execute("ALTER TABLE defect_tickets_migrated_tmp RENAME TO defect_tickets")


def ingest_defect_tickets(db_path: Path, ticket_bundle: Dict[str, Any]) -> int:
    """Persist validated suite.defect_ticket.v1.1 records into SQLite World Model."""
    tickets = list(ticket_bundle.get("tickets") or [])
    project_id = str(ticket_bundle.get("project_id") or "")
    bundle_sha = str(ticket_bundle.get("ticket_bundle_sha256") or "").lower()
    now = _utc_now_iso()
    conn = _connect(db_path)
    try:
        ensure_schema(conn)
        for t in tickets:
            rebuttal_spec = t.get("rebuttal_spec")
            rebuttal_spec_json = (
                json.dumps(rebuttal_spec, ensure_ascii=False, sort_keys=True)
                if isinstance(rebuttal_spec, dict)
                else ""
            )
            conn.execute(
                """
                INSERT INTO defect_tickets (
                    ticket_id, project_id, source_pillar, target_pillar, severity,
                    category, claim_id, evidence_path, blocking, status,
                    created_at_utc, detail, ticket_bundle_sha256, ingested_at,
                    rebuttal_spec_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticket_id) DO UPDATE SET
                    project_id=excluded.project_id,
                    source_pillar=excluded.source_pillar,
                    target_pillar=excluded.target_pillar,
                    severity=excluded.severity,
                    category=excluded.category,
                    claim_id=excluded.claim_id,
                    evidence_path=excluded.evidence_path,
                    blocking=excluded.blocking,
                    status=excluded.status,
                    created_at_utc=excluded.created_at_utc,
                    detail=excluded.detail,
                    ticket_bundle_sha256=excluded.ticket_bundle_sha256,
                    ingested_at=excluded.ingested_at,
                    rebuttal_spec_json=excluded.rebuttal_spec_json
                """,
                (
                    str(t["ticket_id"]),
                    project_id,
                    str(t["source_pillar"]),
                    str(t["target_pillar"]),
                    str(t["severity"]),
                    str(t["category"]),
                    t.get("claim_id"),
                    str(t["evidence_path"]),
                    1 if bool(t["blocking"]) else 0,
                    str(t["status"]),
                    str(t["created_at_utc"]),
                    str(t.get("detail") or ""),
                    bundle_sha,
                    now,
                    rebuttal_spec_json,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return len(tickets)


# ---------------------------------------------------------------------------
# Hash-Chained Append-Only Blind Arena Ledger Helpers
# ---------------------------------------------------------------------------
def _resolve_arena_ledger(db_path: Path, explicit_ledger: Optional[str] = None) -> Path:
    if explicit_ledger:
        return Path(explicit_ledger).resolve()
    return db_path.parent / "ARENA_LEDGER.jsonl"


def _canonical_jsonl_sha256(entry: Dict[str, Any]) -> str:
    payload = {k: v for k, v in entry.items() if k != "entry_sha256"}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _verify_arena_ledger(ledger_path: Path) -> Tuple[bool, List[Dict[str, Any]], List[Dict[str, Any]]]:
    if not ledger_path.exists():
        return True, [], []
    entries: List[Dict[str, Any]] = []
    defects: List[Dict[str, Any]] = []
    expected_prev = "GENESIS"
    unsealed_arenas: set = set()
    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            entry = json.loads(stripped)
        except json.JSONDecodeError as exc:
            defects.append({"line": line_no, "rule": "MALFORMED_LEDGER_JSON", "detail": str(exc)})
            continue
        if not isinstance(entry, dict):
            defects.append({"line": line_no, "rule": "INVALID_LEDGER_ENTRY_TYPE", "detail": "Entry must be JSON object"})
            continue
        prev = str(entry.get("prev_sha256", ""))
        if prev != expected_prev:
            defects.append(
                {
                    "line": line_no,
                    "rule": "ARENA_LEDGER_CHAIN_BROKEN",
                    "detail": f"prev_sha256 '{prev}' != expected '{expected_prev}'",
                }
            )
        recorded_sha = str(entry.get("entry_sha256", ""))
        computed_sha = _canonical_jsonl_sha256(entry)
        if not recorded_sha or recorded_sha != computed_sha:
            defects.append(
                {
                    "line": line_no,
                    "rule": "ARENA_LEDGER_ENTRY_SHA256_MISMATCH",
                    "detail": f"recorded '{recorded_sha}' != computed '{computed_sha}'",
                }
            )
        ev = str(entry.get("event", ""))
        aid = str(entry.get("arena_id", "")).strip()
        if ev not in {"BLIND_SEAL", "BLIND_UNSEAL"} or not aid:
            defects.append(
                {
                    "line": line_no,
                    "rule": "INVALID_ARENA_EVENT",
                    "detail": f"Invalid event '{ev}' or empty arena_id",
                }
            )
        if ev == "BLIND_UNSEAL" and aid:
            if aid in unsealed_arenas:
                defects.append(
                    {
                        "line": line_no,
                        "rule": "DUPLICATE_ARENA_UNSEAL",
                        "detail": f"Arena '{aid}' unsealed more than once",
                    }
                )
            unsealed_arenas.add(aid)
        entries.append(entry)
        expected_prev = recorded_sha or computed_sha
    return len(defects) == 0, entries, defects


def _append_arena_ledger_entry(ledger_path: Path, entry: Dict[str, Any]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    with open(ledger_path, "a", encoding="utf-8") as fh:
        fh.write(line)


# ---------------------------------------------------------------------------
# Subcommand: world-init
# ---------------------------------------------------------------------------
def cmd_world_init(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    conn = _connect(db_path)
    try:
        ensure_schema(conn)
        conn.commit()
        tables = [
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
    finally:
        conn.close()
    _write_json_out(
        {"status": "WORLD_INITIALIZED", "db": str(db_path), "tables": tables},
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: world-register-cohort
# ---------------------------------------------------------------------------
def cmd_world_register_cohort(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    conn = _connect(db_path)
    try:
        ensure_schema(conn)
        now = _utc_now_iso()
        conn.execute(
            """
            INSERT INTO cohorts (
                cohort_id, accession, regimen, modality, role,
                total_n, clean_pretreat_tumor_n, gene_coverage,
                confounder_traps, data_sha256, registered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cohort_id) DO UPDATE SET
                accession=excluded.accession,
                regimen=excluded.regimen,
                modality=excluded.modality,
                role=excluded.role,
                total_n=excluded.total_n,
                clean_pretreat_tumor_n=excluded.clean_pretreat_tumor_n,
                gene_coverage=excluded.gene_coverage,
                confounder_traps=excluded.confounder_traps,
                data_sha256=excluded.data_sha256,
                registered_at=excluded.registered_at
            """,
            (
                args.cohort_id,
                args.accession,
                args.regimen,
                args.modality,
                args.role,
                int(args.total_n),
                int(args.clean_pretreat_tumor_n),
                float(args.gene_coverage),
                args.confounder_traps,
                args.data_sha256,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    _write_json_out(
        {
            "status": "COHORT_REGISTERED",
            "cohort_id": args.cohort_id,
            "role": args.role,
            "clean_pretreat_tumor_n": int(args.clean_pretreat_tumor_n),
        },
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: blind-seal
# ---------------------------------------------------------------------------
def cmd_blind_seal(args: argparse.Namespace) -> int:
    cand_path = Path(args.candidates_json).resolve()
    db_path = Path(args.db).resolve()
    out_path = Path(args.blinded_out).resolve()
    ledger_path = _resolve_arena_ledger(db_path, getattr(args, "arena_ledger", None))

    ledger_ok, entries, ledger_defects = _verify_arena_ledger(ledger_path)
    if not ledger_ok:
        _write_json_out(
            {
                "status": "ARENA_LEDGER_TAMPERED",
                "ledger": str(ledger_path),
                "defects": ledger_defects,
            },
            args.output,
        )
        return 1

    raw_bytes = cand_path.read_bytes()
    candidates = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("--candidates-json must contain a non-empty JSON list")

    salt = args.salt or hashlib.sha256(raw_bytes).hexdigest()[:16]
    keyed: List[Tuple[str, Dict[str, Any]]] = []
    for item in candidates:
        name = str(item["name"]).strip()
        cat = str(item["category"]).strip()
        if cat not in {"PRIOR_LITERATURE", "NOVEL_STOICHIOMETRY", "CONFOUNDER_CONTROL"}:
            raise ValueError(f"Invalid category '{cat}' for candidate '{name}'")
        digest = hmac.new(salt.encode("utf-8"), name.encode("utf-8"), hashlib.sha256).hexdigest()
        keyed.append((digest, item))

    keyed.sort(key=lambda pair: pair[0])

    blinded_payload: List[Dict[str, Any]] = []
    now = _utc_now_iso()
    for idx, (_digest, item) in enumerate(keyed, start=1):
        blind_id = f"SIG_BLIND_{idx:02d}"
        blinded_payload.append({"blind_id": blind_id, "definition": item["definition"]})

    blinded_bytes = (json.dumps(blinded_payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    blinded_sha256 = hashlib.sha256(blinded_bytes).hexdigest()
    candidates_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    seq_no = len(entries) + 1
    arena_hash = hashlib.sha256(f"{now}|{blinded_sha256}|{seq_no}".encode("utf-8")).hexdigest()[:12]
    arena_id = f"ARENA_{seq_no:04d}_{arena_hash}"
    prev_sha = str(entries[-1]["entry_sha256"]) if entries else "GENESIS"
    seal_entry: Dict[str, Any] = {
        "seq": seq_no,
        "event": "BLIND_SEAL",
        "arena_id": arena_id,
        "timestamp_utc": now,
        "sealed_count": len(blinded_payload),
        "candidates_sha256": candidates_sha256,
        "blinded_sha256": blinded_sha256,
        "prev_sha256": prev_sha,
    }
    seal_entry["entry_sha256"] = _canonical_jsonl_sha256(seal_entry)

    conn = _connect(db_path)
    try:
        ensure_schema(conn)
        conn.execute("DELETE FROM arena_verdicts")
        conn.execute("DELETE FROM blind_registry")
        for idx, (digest, item) in enumerate(keyed, start=1):
            blind_id = f"SIG_BLIND_{idx:02d}"
            def_json = json.dumps(item["definition"], sort_keys=True, ensure_ascii=False)
            conn.execute(
                """
                INSERT INTO blind_registry (
                    blind_id, real_name, category, definition_json, sealed_sha256, sealed_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (blind_id, item["name"], item["category"], def_json, digest, now),
            )
        conn.execute(
            """
            INSERT INTO arena_runs (
                arena_id, sealed_at, sealed_count, blinded_sha256,
                seal_entry_sha256, unsealed, unsealed_at, unseal_entry_sha256
            ) VALUES (?, ?, ?, ?, ?, 0, NULL, NULL)
            """,
            (arena_id, now, len(blinded_payload), blinded_sha256, seal_entry["entry_sha256"]),
        )
        conn.commit()
    finally:
        conn.close()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blinded_bytes)
    _append_arena_ledger_entry(ledger_path, seal_entry)
    _write_json_out(
        {
            "status": "BLIND_SEALED",
            "arena_id": arena_id,
            "sealed_count": len(blinded_payload),
            "blinded_out": str(out_path),
            "blinded_sha256": blinded_sha256,
            "arena_ledger": str(ledger_path),
            "entry_sha256": seal_entry["entry_sha256"],
            "db": str(db_path),
        },
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: blind-unseal
# ---------------------------------------------------------------------------
def _to_opt_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() in {"na", "nan", "none", "null"}:
        return None
    val = float(s)
    return None if (math.isnan(val) or math.isinf(val)) else val


def cmd_blind_unseal(args: argparse.Namespace) -> int:
    arena_p = Path(args.arena_tsv).resolve()
    db_path = Path(args.db).resolve()
    out_p = Path(args.out_tsv).resolve()
    ledger_path = _resolve_arena_ledger(db_path, getattr(args, "arena_ledger", None))

    ledger_ok, entries, ledger_defects = _verify_arena_ledger(ledger_path)
    if not ledger_ok:
        _write_json_out(
            {
                "status": "ARENA_LEDGER_TAMPERED",
                "ledger": str(ledger_path),
                "defects": ledger_defects,
            },
            args.output,
        )
        return 1

    arena_tsv_sha256 = hashlib.sha256(arena_p.read_bytes()).hexdigest()
    with open(arena_p, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        rows = list(reader)
        in_fields = list(reader.fieldnames or [])

    if "blind_id" not in in_fields or "final_verdict" not in in_fields:
        raise ValueError("--arena-tsv must contain 'blind_id' and 'final_verdict' columns")

    conn = _connect(db_path)
    unsealed_rows: List[Dict[str, Any]] = []
    now = _utc_now_iso()
    try:
        ensure_schema(conn)
        latest_run = conn.execute(
            "SELECT * FROM arena_runs ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        if latest_run is not None:
            active_arena_id = str(latest_run["arena_id"])
            expected_seal_sha = str(latest_run["seal_entry_sha256"])
            if not any(e.get("entry_sha256") == expected_seal_sha for e in entries):
                _write_json_out(
                    {
                        "status": "ARENA_LEDGER_TAMPERED",
                        "error": "SEAL_ENTRY_MISSING_FROM_LEDGER",
                        "arena_id": active_arena_id,
                        "arena_ledger": str(ledger_path),
                    },
                    args.output,
                )
                return 1
            already_in_ledger = any(
                e.get("event") == "BLIND_UNSEAL" and e.get("arena_id") == active_arena_id
                for e in entries
            )
            if int(latest_run["unsealed"]) == 1 or already_in_ledger:
                _write_json_out(
                    {
                        "status": "UNSEAL_REJECTED",
                        "error": "ARENA_ALREADY_UNSEALED",
                        "arena_id": active_arena_id,
                        "arena_ledger": str(ledger_path),
                    },
                    args.output,
                )
                return 1
        else:
            existing_verdicts = conn.execute("SELECT COUNT(*) FROM arena_verdicts").fetchone()
            if existing_verdicts and int(existing_verdicts[0]) > 0:
                _write_json_out(
                    {
                        "status": "UNSEAL_REJECTED",
                        "error": "ARENA_ALREADY_UNSEALED",
                        "arena_id": "ARENA_LEGACY_0001",
                        "arena_ledger": str(ledger_path),
                    },
                    args.output,
                )
                return 1
            active_arena_id = "ARENA_LEGACY_0001"

        reg_map = {
            r["blind_id"]: dict(r)
            for r in conn.execute("SELECT * FROM blind_registry").fetchall()
        }
        locked_cohorts = [
            r["cohort_id"]
            for r in conn.execute("SELECT cohort_id FROM cohorts WHERE role='VALIDATION_LOCKED'").fetchall()
        ]
        for row in rows:
            bid = row["blind_id"].strip()
            if bid not in reg_map:
                raise KeyError(f"Unknown blind_id '{bid}' in {db_path}")
            reg = reg_map[bid]
            conn.execute(
                """
                INSERT INTO arena_verdicts (
                    blind_id, meta_effect_g, meta_ci_low, meta_ci_high, meta_p,
                    meta_fdr, heterogeneity_i2, venet_emp_p, lrt_inc_p,
                    specificity_ctrl_g, loco_sign_stable, final_verdict,
                    fail_reasons, evaluated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(blind_id) DO UPDATE SET
                    meta_effect_g=excluded.meta_effect_g,
                    meta_ci_low=excluded.meta_ci_low,
                    meta_ci_high=excluded.meta_ci_high,
                    meta_p=excluded.meta_p,
                    meta_fdr=excluded.meta_fdr,
                    heterogeneity_i2=excluded.heterogeneity_i2,
                    venet_emp_p=excluded.venet_emp_p,
                    lrt_inc_p=excluded.lrt_inc_p,
                    specificity_ctrl_g=excluded.specificity_ctrl_g,
                    loco_sign_stable=excluded.loco_sign_stable,
                    final_verdict=excluded.final_verdict,
                    fail_reasons=excluded.fail_reasons,
                    evaluated_at=excluded.evaluated_at
                """,
                (
                    bid,
                    _to_opt_float(row.get("meta_effect_g")),
                    _to_opt_float(row.get("meta_ci_low")),
                    _to_opt_float(row.get("meta_ci_high")),
                    _to_opt_float(row.get("meta_p")),
                    _to_opt_float(row.get("meta_fdr")),
                    _to_opt_float(row.get("heterogeneity_i2")),
                    _to_opt_float(row.get("venet_emp_p")),
                    _to_opt_float(row.get("lrt_inc_p")),
                    _to_opt_float(row.get("specificity_ctrl_g")),
                    int(row["loco_sign_stable"]) if str(row.get("loco_sign_stable", "")).strip() in {"0", "1"} else None,
                    row["final_verdict"].strip(),
                    row.get("fail_reasons", "").strip(),
                    now,
                ),
            )
            merged = {"blind_id": bid, "real_name": reg["real_name"], "category": reg["category"]}
            for col in in_fields:
                if col != "blind_id":
                    merged[col] = row[col]
            unsealed_rows.append(merged)

        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_fields = ["blind_id", "real_name", "category"] + [c for c in in_fields if c != "blind_id"]
        with open(out_p, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=out_fields, delimiter="\t")
            writer.writeheader()
            writer.writerows(unsealed_rows)
        unsealed_tsv_sha256 = hashlib.sha256(out_p.read_bytes()).hexdigest()

        verdict_counts: Dict[str, int] = {}
        for ur in unsealed_rows:
            v = str(ur["final_verdict"])
            verdict_counts[v] = verdict_counts.get(v, 0) + 1

        seq_no = len(entries) + 1
        prev_sha = str(entries[-1]["entry_sha256"]) if entries else "GENESIS"
        unseal_entry: Dict[str, Any] = {
            "seq": seq_no,
            "event": "BLIND_UNSEAL",
            "arena_id": active_arena_id,
            "timestamp_utc": now,
            "unsealed_count": len(unsealed_rows),
            "arena_tsv_sha256": arena_tsv_sha256,
            "unsealed_tsv_sha256": unsealed_tsv_sha256,
            "verdict_counts": verdict_counts,
            "prev_sha256": prev_sha,
        }
        unseal_entry["entry_sha256"] = _canonical_jsonl_sha256(unseal_entry)

        if latest_run is not None:
            conn.execute(
                """
                UPDATE arena_runs
                SET unsealed = 1, unsealed_at = ?, unseal_entry_sha256 = ?
                WHERE arena_id = ?
                """,
                (now, unseal_entry["entry_sha256"], active_arena_id),
            )

        kb_updated_count = 0
        has_kb_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='domain_insights'"
        ).fetchone()
        if has_kb_tbl is not None:
            for ur in unsealed_rows:
                v_up = str(ur["final_verdict"]).upper()
                if "FAIL" in v_up or "REJECT" in v_up:
                    rep_status = "FALSIFIED"
                elif "PASS" in v_up or "SURVIV" in v_up or "REPLICAT" in v_up:
                    rep_status = "REPLICATED"
                else:
                    continue
                fail_detail = str(ur.get("fail_reasons") or "").strip()
                notes_txt = f"arena:{active_arena_id} verdict={ur['final_verdict']}"
                if fail_detail:
                    notes_txt = f"{notes_txt} ({fail_detail})"
                matched_ins = conn.execute(
                    """
                    SELECT insight_id, domain, claim_text, mechanism, applicability_boundary, confounder_risks
                    FROM domain_insights
                    WHERE linked_blind_id = ? OR (linked_blind_id = '' AND external_ref_id = ?)
                    """,
                    (str(ur["blind_id"]), str(ur["real_name"])),
                ).fetchall()
                cur = conn.execute(
                    """
                    UPDATE domain_insights
                    SET local_replication_status = ?, replication_notes = ?, updated_at = ?
                    WHERE linked_blind_id = ? OR (linked_blind_id = '' AND external_ref_id = ?)
                    """,
                    (
                        rep_status,
                        notes_txt,
                        now,
                        str(ur["blind_id"]),
                        str(ur["real_name"]),
                    ),
                )
                for ins_row in matched_ins:
                    refresh_domain_kb_fts(
                        conn,
                        str(ins_row["insight_id"]),
                        "insight",
                        str(ins_row["domain"]),
                        " ".join(
                            [
                                str(ins_row["claim_text"]),
                                str(ins_row["mechanism"]),
                                str(ins_row["applicability_boundary"]),
                                str(ins_row["confounder_risks"]),
                                rep_status,
                                notes_txt,
                            ]
                        ),
                    )
                kb_updated_count += cur.rowcount

        conn.commit()
    finally:
        conn.close()

    _append_arena_ledger_entry(ledger_path, unseal_entry)
    _write_json_out(
        {
            "status": "BLIND_UNSEALED",
            "arena_id": active_arena_id,
            "unsealed_count": len(unsealed_rows),
            "validation_locked_cohorts_count": len(locked_cohorts),
            "verdict_counts": verdict_counts,
            "kb_insights_updated": kb_updated_count,
            "out_tsv": str(out_p),
            "arena_ledger": str(ledger_path),
            "entry_sha256": unseal_entry["entry_sha256"],
        },
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: design-power
# ---------------------------------------------------------------------------
def _required_sample_size(
    effect_g: float, ratio_nr_to_r: float, alpha: float, power: float, dropout: float
) -> Dict[str, Any]:
    g = abs(float(effect_g))
    if g <= 0.0:
        raise ValueError("effect_g must be non-zero")
    if ratio_nr_to_r <= 0.0:
        raise ValueError("allocation_ratio must be > 0")
    if not (0.0 <= dropout < 0.9):
        raise ValueError("dropout must lie in [0, 0.9)")

    z_alpha = _norm_ppf(1.0 - alpha / 2.0)
    z_beta = _norm_ppf(power)
    # Normal approx with finite-sample Welch/normal shift correction (z_alpha^2 / 2)
    n1_float = ((1.0 + 1.0 / ratio_nr_to_r) * ((z_alpha + z_beta) ** 2)) / (g ** 2) + (z_alpha ** 2) / 4.0
    n_resp = max(3, int(math.ceil(n1_float)))
    n_nonresp = max(3, int(math.ceil(n_resp * ratio_nr_to_r)))
    n_eval = n_resp + n_nonresp
    n_gross_resp = int(math.ceil(n_resp / (1.0 - dropout)))
    n_gross_nonresp = int(math.ceil(n_nonresp / (1.0 - dropout)))
    return {
        "effect_g": round(g, 4),
        "allocation_ratio_nr_to_r": round(ratio_nr_to_r, 3),
        "alpha": alpha,
        "target_power": power,
        "dropout_rate": dropout,
        "n_responders_evaluable": n_resp,
        "n_nonresponders_evaluable": n_nonresp,
        "n_total_evaluable": n_eval,
        "n_responders_gross": n_gross_resp,
        "n_nonresponders_gross": n_gross_nonresp,
        "n_total_gross": n_gross_resp + n_gross_nonresp,
    }


def cmd_design_power(args: argparse.Namespace) -> int:
    ratios = [float(x) for x in args.ratios.split(",") if x.strip()]
    alphas = [float(x) for x in args.alphas.split(",") if x.strip()]
    powers = [float(x) for x in args.powers.split(",") if x.strip()]

    grid: List[Dict[str, Any]] = []
    for r in ratios:
        for a in alphas:
            for p in powers:
                grid.append(_required_sample_size(args.effect_g, r, a, p, args.dropout))

    # v3.0 Winner's Curse Shrinkage Guard: when small-N discovery reports |g| > 1.0,
    # automatically compute conservative 0.6x and 0.7x shrinkage sample-size grids.
    winners_curse_warning: Optional[str] = None
    conservative_shrinkage_grid: List[Dict[str, Any]] = []
    if abs(float(args.effect_g)) > 1.0:
        winners_curse_warning = (
            f"Reported effect_g={args.effect_g} exceeds 1.0 (high Winner's Curse inflation risk "
            "in discovery cohorts). Prospective validation power must plan against 0.6x-0.7x shrunk effects."
        )
        for factor in (0.6, 0.7):
            shrunk_g = round(abs(float(args.effect_g)) * factor, 4)
            for r in ratios:
                for a in alphas:
                    for p in powers:
                        row = _required_sample_size(shrunk_g, r, a, p, args.dropout)
                        row["shrinkage_factor"] = factor
                        conservative_shrinkage_grid.append(row)

    if args.out_tsv:
        out_p = Path(args.out_tsv).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with open(out_p, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(grid[0].keys()), delimiter="\t")
            writer.writeheader()
            writer.writerows(grid)

    out_payload: Dict[str, Any] = {
        "status": "POWER_COMPUTED",
        "effect_g": args.effect_g,
        "dropout": args.dropout,
        "scenarios": grid,
    }
    if winners_curse_warning:
        out_payload["winners_curse_warning"] = winners_curse_warning
        out_payload["conservative_shrinkage_grid"] = conservative_shrinkage_grid

    _write_json_out(out_payload, args.output)
    return 0


# ---------------------------------------------------------------------------
# Subcommand: lock-assay (Prospective SHA-256 Pre-Registration Lock)
# ---------------------------------------------------------------------------
def cmd_lock_assay(args: argparse.Namespace) -> int:
    model_p = Path(args.model_json).resolve()
    db_path = Path(args.db).resolve()
    raw_model = model_p.read_bytes()
    parsed = json.loads(raw_model.decode("utf-8"))
    canonical = json.dumps(parsed, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    now = _utc_now_iso()

    # v3.2.0 LOCKED_FORMULA_PARITY_OR_COLLAPSE guard
    import evidence_pack

    proj_guess = db_path.parent.parent if db_path.parent.name == "00_governance" else model_p.parent
    disc_data_arg = getattr(args, "discovery_data", None)
    disc_script_arg = getattr(args, "discovery_script", None)
    parity_defects = evidence_pack.audit_locked_formula_parity(
        proj_guess,
        model_p,
        discovery_data_path=Path(disc_data_arg).resolve() if disc_data_arg else None,
        discovery_script_path=Path(disc_script_arg).resolve() if disc_script_arg else None,
    )
    if parity_defects:
        _write_json_out(
            {
                "status": "ASSAY_LOCK_REJECTED",
                "lock_id": args.lock_id,
                "target_assay": args.target_assay,
                "frozen_sha256": digest,
                "defect_count": len(parity_defects),
                "defects": parity_defects,
            },
            args.output,
        )
        return 1

    conn = _connect(db_path)
    try:
        ensure_schema(conn)
        if args.mode == "create":
            conn.execute(
                """
                INSERT INTO validation_locks (
                    lock_id, target_assay, frozen_model_json, frozen_sha256, locked_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(lock_id) DO UPDATE SET
                    target_assay=excluded.target_assay,
                    frozen_model_json=excluded.frozen_model_json,
                    frozen_sha256=excluded.frozen_sha256,
                    locked_at=excluded.locked_at
                """,
                (args.lock_id, args.target_assay, canonical, digest, now),
            )
            conn.commit()
            report = {
                "status": "ASSAY_LOCK_CREATED",
                "lock_id": args.lock_id,
                "target_assay": args.target_assay,
                "frozen_sha256": digest,
                "locked_at": now,
            }
            _write_json_out(report, args.output)
            return 0

        row = conn.execute(
            "SELECT * FROM validation_locks WHERE lock_id = ?", (args.lock_id,)
        ).fetchone()
        if row is None:
            _write_json_out(
                {"status": "ASSAY_LOCK_MISSING", "lock_id": args.lock_id}, args.output
            )
            return 1
        intact = row["frozen_sha256"] == digest
        report = {
            "status": "ASSAY_LOCK_INTACT" if intact else "ASSAY_LOCK_BROKEN",
            "lock_id": args.lock_id,
            "expected_sha256": row["frozen_sha256"],
            "observed_sha256": digest,
            "locked_at": row["locked_at"],
        }
        _write_json_out(report, args.output)
        return 0 if intact else 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Subcommand: verify-arena-ledger
# ---------------------------------------------------------------------------
def cmd_verify_arena_ledger(args: argparse.Namespace) -> int:
    ledger_p = Path(args.ledger).resolve()
    if not ledger_p.exists():
        _write_json_out(
            {"status": "ARENA-LEDGER-MISSING", "ledger": str(ledger_p), "defects": [{"rule": "LEDGER_MISSING"}]},
            args.output,
        )
        return 1

    ok, entries, defects = _verify_arena_ledger(ledger_p)
    db_arg = getattr(args, "db", None)
    if db_arg:
        db_p = Path(db_arg).resolve()
        if not db_p.exists():
            defects.append({"rule": "DB_MISSING", "detail": f"World DB not found: {db_p}"})
        else:
            conn = _connect(db_p)
            try:
                tables = {
                    r["name"]
                    for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                if "arena_runs" in tables:
                    entry_shas = {str(e.get("entry_sha256", "")) for e in entries}
                    for run_row in conn.execute("SELECT * FROM arena_runs ORDER BY rowid").fetchall():
                        aid = str(run_row["arena_id"])
                        if str(run_row["seal_entry_sha256"]) not in entry_shas:
                            defects.append(
                                {
                                    "rule": "DB_SEAL_ENTRY_MISSING",
                                    "detail": f"Seal entry for '{aid}' missing from ledger",
                                }
                            )
                        if int(run_row["unsealed"]) == 1 and str(run_row["unseal_entry_sha256"] or "") not in entry_shas:
                            defects.append(
                                {
                                    "rule": "DB_UNSEAL_ENTRY_MISSING",
                                    "detail": f"Unseal entry for '{aid}' missing from ledger",
                                }
                            )
            finally:
                conn.close()

    intact = ok and len(defects) == 0
    _write_json_out(
        {
            "status": "ARENA-LEDGER-INTACT" if intact else "ARENA-LEDGER-TAMPERED",
            "ledger": str(ledger_p),
            "entry_count": len(entries),
            "chain_head_sha256": str(entries[-1]["entry_sha256"]) if entries else "GENESIS",
            "defects": defects,
        },
        args.output,
    )
    return 0 if intact else 1


# ---------------------------------------------------------------------------
# Living Biology World Model Helpers (v3.0)
# ---------------------------------------------------------------------------
def upsert_molecule_ontology(
    db_path: Path,
    symbol: str,
    signaling_mode: str,
    compartment: str = "",
    binding_partners: Optional[List[str]] = None,
    assay_caveats: str = "",
) -> Dict[str, Any]:
    conn = _connect(Path(db_path).resolve())
    now = _utc_now_iso()
    try:
        ensure_schema(conn)
        conn.execute(
            """
            INSERT INTO molecule_ontology (
                symbol, signaling_mode, compartment, binding_partners_json, assay_caveats, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                signaling_mode=excluded.signaling_mode,
                compartment=excluded.compartment,
                binding_partners_json=excluded.binding_partners_json,
                assay_caveats=excluded.assay_caveats,
                updated_at=excluded.updated_at
            """,
            (
                symbol.strip().upper(),
                signaling_mode.strip(),
                compartment.strip(),
                json.dumps(binding_partners or [], ensure_ascii=False),
                assay_caveats.strip(),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"symbol": symbol.strip().upper(), "signaling_mode": signaling_mode.strip(), "updated_at": now}


def upsert_causal_dag(
    db_path: Path,
    edge_id: str,
    source_node: str,
    target_node: str,
    edge_type: str,
    mediator_node: str = "",
    adjustment_rule: str = "",
    evidence_note: str = "",
) -> Dict[str, Any]:
    conn = _connect(Path(db_path).resolve())
    now = _utc_now_iso()
    try:
        ensure_schema(conn)
        conn.execute(
            """
            INSERT INTO causal_dag (
                edge_id, source_node, target_node, edge_type, mediator_node,
                adjustment_rule, evidence_note, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(edge_id) DO UPDATE SET
                source_node=excluded.source_node,
                target_node=excluded.target_node,
                edge_type=excluded.edge_type,
                mediator_node=excluded.mediator_node,
                adjustment_rule=excluded.adjustment_rule,
                evidence_note=excluded.evidence_note,
                updated_at=excluded.updated_at
            """,
            (
                edge_id.strip(),
                source_node.strip(),
                target_node.strip(),
                edge_type.strip(),
                mediator_node.strip(),
                adjustment_rule.strip(),
                evidence_note.strip(),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"edge_id": edge_id.strip(), "edge_type": edge_type.strip(), "updated_at": now}


def upsert_collaborator_note(
    db_path: Path,
    note_id: str,
    collaborator_name: str,
    recurring_question: str,
    domain_focus: str = "",
    anticipated_followup: str = "",
    priority: str = "HIGH",
) -> Dict[str, Any]:
    conn = _connect(Path(db_path).resolve())
    now = _utc_now_iso()
    try:
        ensure_schema(conn)
        conn.execute(
            """
            INSERT INTO collaborator_profile (
                note_id, collaborator_name, domain_focus, recurring_question,
                anticipated_followup, priority, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(note_id) DO UPDATE SET
                collaborator_name=excluded.collaborator_name,
                domain_focus=excluded.domain_focus,
                recurring_question=excluded.recurring_question,
                anticipated_followup=excluded.anticipated_followup,
                priority=excluded.priority,
                updated_at=excluded.updated_at
            """,
            (
                note_id.strip(),
                collaborator_name.strip(),
                domain_focus.strip(),
                recurring_question.strip(),
                anticipated_followup.strip(),
                priority.strip(),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"note_id": note_id.strip(), "collaborator_name": collaborator_name.strip(), "updated_at": now}


def record_review_round(
    db_path: Path,
    round_id: str,
    round_index: int,
    cohort_n: int,
    endpoints: Optional[List[str]] = None,
    null_claims: Optional[List[str]] = None,
    primary_method: str = "",
    ledger_sha256: str = "",
    notes: str = "",
) -> Dict[str, Any]:
    conn = _connect(Path(db_path).resolve())
    now = _utc_now_iso()
    try:
        ensure_schema(conn)
        conn.execute(
            """
            INSERT INTO review_rounds (
                round_id, round_index, cohort_n, endpoints_json, null_claims_json,
                primary_method, ledger_sha256, notes, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(round_id) DO UPDATE SET
                round_index=excluded.round_index,
                cohort_n=excluded.cohort_n,
                endpoints_json=excluded.endpoints_json,
                null_claims_json=excluded.null_claims_json,
                primary_method=excluded.primary_method,
                ledger_sha256=excluded.ledger_sha256,
                notes=excluded.notes,
                recorded_at=excluded.recorded_at
            """,
            (
                round_id.strip(),
                int(round_index),
                int(cohort_n),
                json.dumps(endpoints or [], ensure_ascii=False),
                json.dumps(null_claims or [], ensure_ascii=False),
                primary_method.strip(),
                ledger_sha256.strip(),
                notes.strip(),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"round_id": round_id.strip(), "round_index": int(round_index), "cohort_n": int(cohort_n)}


def load_living_biology_state(db_path: Path) -> Dict[str, Any]:
    p = Path(db_path).resolve()
    if not p.exists():
        return {"molecule_ontology": [], "causal_dag": [], "collaborator_profile": [], "review_rounds": []}
    conn = _connect(p)
    try:
        ensure_schema(conn)
        mols = [dict(r) for r in conn.execute("SELECT * FROM molecule_ontology ORDER BY symbol").fetchall()]
        dag = [dict(r) for r in conn.execute("SELECT * FROM causal_dag ORDER BY edge_id").fetchall()]
        collabs = [dict(r) for r in conn.execute("SELECT * FROM collaborator_profile ORDER BY note_id").fetchall()]
        rounds = []
        for r in conn.execute("SELECT * FROM review_rounds ORDER BY round_index, recorded_at").fetchall():
            d = dict(r)
            d["endpoints"] = json.loads(d.pop("endpoints_json", "[]") or "[]")
            d["null_claims"] = json.loads(d.pop("null_claims_json", "[]") or "[]")
            rounds.append(d)
        return {
            "molecule_ontology": mols,
            "causal_dag": dag,
            "collaborator_profile": collabs,
            "review_rounds": rounds,
        }
    finally:
        conn.close()
