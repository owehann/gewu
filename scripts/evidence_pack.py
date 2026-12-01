#!/usr/bin/env python3
"""
evidence_pack.py — Signed Evidence Pack Exporter and Surgical Post-Writing Binding
Verifier for Gewu (格物) Empirical Research OS (100% Python 3.9+ stdlib).

Implements Contract B (`gewu.evidence_bundle.v1.0`), Contract C (`danqing.fidelity_certificate.v1.0`
read-only receipt verification), Contract D (`wenshu.compile_manifest.v1.0` binding checks),
and Section 6 (`verify-evidence-binding`) of `SUITE_INTEROP_CONTRACT_v1.md`.
"""
# UNIT_OF_INFERENCE: study_evidence_bundle
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

SCHEMA_VERSION = "gewu.evidence_bundle.v1.0"
DANQING_CERT_SCHEMA = "danqing.fidelity_certificate.v1.0"
WENSHU_MANIFEST_SCHEMA = "wenshu.compile_manifest.v1.0"

ALLOWED_CLAIM_SCOPES: Tuple[str, ...] = (
    "DESCRIPTIVE_ONLY",
    "ASSOCIATIVE",
    "PREDICTIVE_VALIDATED",
    "CAUSAL_PERTURBED",
    "CLINICAL_PROSPECTIVE",
)

DEFAULT_OVERCLAIM_TERMS: Dict[str, List[str]] = {
    "DESCRIPTIVE_ONLY": [
        "causal",
        "causally drives",
        "proves causality",
        "in-silico knockout",
        "improves survival",
        "clinical efficacy",
    ],
    "ASSOCIATIVE": [
        "causal",
        "causally drives",
        "proves causality",
        "in-silico knockout",
        "improves survival",
        "clinical efficacy",
    ],
    "PREDICTIVE_VALIDATED": [
        "causal",
        "causally drives",
        "proves causality",
        "in-silico knockout",
    ],
    "CAUSAL_PERTURBED": [
        "clinical efficacy",
        "improves patient survival",
    ],
    "CLINICAL_PROSPECTIVE": [],
}

_NEGATION_PREFIX_RE = re.compile(
    r"(?:\b(?:not|non|no|cannot|can\s+not|without|never|neither|does\s+not|"
    r"do\s+not|did\s+not|failed\s+to|unable\s+to|rather\s+than)\b[\s\-\w,;:()]{0,36}$|"
    r"(?:未|并非|不能|无法|不可|绝不可|而非)[^\n。；;，,]{0,20}$)",
    re.IGNORECASE,
)
_CLAIM_TOKEN_RE = re.compile(r"\{\{CLAIM:([A-Za-z0-9_.-]+)(?::[^}]+)?\}\}")
_REF_HEADING_RE = re.compile(r"(?im)^#{1,3}\s+(?:references|bibliography|参考文献)\b")
_NULL_ALPHA_THRESHOLD = 0.05


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_payload_sha256(payload: Dict[str, Any], exclude_key: str) -> str:
    """Compute canonical SHA-256 matching danqing/core/danqing/certificate.py."""
    clean = {k: v for k, v in payload.items() if k != exclude_key}
    encoded = json.dumps(clean, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _rel_label(path: Path, root: Path) -> str:
    p = path.resolve()
    r = root.resolve()
    try:
        return p.relative_to(r).as_posix()
    except ValueError:
        return p.name


def _write_json_out(data: Any, output_path: Optional[str]) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)


def _strip_references_section(text: str) -> str:
    m = _REF_HEADING_RE.search(text)
    if m:
        return text[: m.start()]
    return text


def _pick_first_float(row: Dict[str, str], candidates: Sequence[str], to_float: Callable[[Any], Optional[float]]) -> Optional[float]:
    lower_map = {k.lower(): k for k in row.keys()}
    for cand in candidates:
        actual = lower_map.get(cand.lower())
        if actual is not None:
            v = to_float(row[actual])
            if v is not None:
                return v
    return None


def _pick_first_str(row: Dict[str, str], candidates: Sequence[str]) -> str:
    lower_map = {k.lower(): k for k in row.keys()}
    for cand in candidates:
        actual = lower_map.get(cand.lower())
        if actual is not None and str(row[actual]).strip():
            return str(row[actual]).strip()
    return ""


def _infer_unit_from_day0(day0_path: Path) -> str:
    if not day0_path.exists():
        return ""
    text = day0_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"Declared Primary Unit of Inference\*\*:\s*`([^`]+)`", text)
    if m:
        return m.group(1).strip()
    m2 = re.search(r"True Experimental Unit[^:]*:\s*`([^`]+)`", text)
    if m2:
        return m2.group(1).strip()
    return ""


def _count_exploratory_trials(proj: Path) -> int:
    count = 0
    wiki_p = proj / "00_governance" / "RESEARCH_WIKI.md"
    if wiki_p.exists():
        for line in wiki_p.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s.startswith("|") and ("**KEEP**" in s or "**REVERTED**" in s):
                count += 1
    db_p = proj / "00_governance" / "research_world.sqlite"
    if db_p.exists():
        conn = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
        try:
            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "exploratory_trials" in tables:
                row = conn.execute("SELECT COUNT(*) FROM exploratory_trials").fetchone()
                if row:
                    count = max(count, int(row[0]))
        finally:
            conn.close()
    return count


def _verify_frozen_manifest(
    manifest_p: Path,
    proj: Path,
    verify_freeze_manifest: Callable[[Path, Path], Dict[str, Any]],
    sha256_file: Callable[[Path], str],
) -> Tuple[bool, str, str]:
    if not manifest_p.exists():
        return False, "", f"Frozen manifest missing: {manifest_p.name}"
    manifest_sha = sha256_file(manifest_p)
    rep = verify_freeze_manifest(manifest_p, proj)
    if rep.get("total_entries", 0) == 0:
        return False, manifest_sha, "Frozen manifest contains zero rows"
    if rep.get("status") != "PROVENANCE-INTACT":
        return False, manifest_sha, f"Frozen manifest provenance broken (missing={rep.get('missing')}, mismatches={len(rep.get('mismatches', []))})"
    return True, manifest_sha, ""


_REJECTING_TIERS: Tuple[str, ...] = ("REJECTED", "INADMISSIBLE", "UNSPECIFIED")


def _extract_verdict_section(text: str) -> str:
    m = re.search(r"^##\s+Verdict\b[^\n]*\n(.*?)(?=^##\s+|\Z)", text, flags=re.IGNORECASE | re.MULTILINE | re.DOTALL)
    if m:
        return m.group(1)
    return text


def _parse_verdict_receipt(path: Path, root: Path, sha256_file: Callable[[Path], str]) -> Dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    verdict_scope = _extract_verdict_section(text)
    tier = "UNSPECIFIED"
    for candidate_tier in (
        "REJECTED",
        "INADMISSIBLE",
        "ADMISSIBLE",
        "CALIBRATION-VERIFIED",
        "CLAIMS-VERIFIED",
        "STATIC-CLEAN",
        "TABLES-CLEAN",
    ):
        if re.search(rf"\b{re.escape(candidate_tier)}\b", verdict_scope):
            tier = candidate_tier
            break
    author_m = re.search(r"(?:author_session_id|Builder(?:\s+session)?)\s*[:=]\s*`?([A-Za-z0-9._-]+)`?", text, re.IGNORECASE)
    rev_m = re.search(r"(?:reviewer_session_id|Chief Steward(?:\s*&\s*Grand Inquisitor)?)\s*(?:\(|[:=])\s*`?([0-9a-f-]{8,36})`?", text, re.IGNORECASE)
    return {
        "kind": "gewu.verdict",
        "path": _rel_label(path, root),
        "sha256": sha256_file(path),
        "tier": tier,
        "author_session_id": author_m.group(1) if author_m else "",
        "reviewer_session_id": rev_m.group(1) if rev_m else "",
    }


def cmd_export_evidence_pack(
    args: argparse.Namespace,
    *,
    read_table_rows: Callable[[Path], Tuple[List[str], List[Dict[str, str]]]],
    filter_rows: Callable[[List[Dict[str, str]], str], List[Dict[str, str]]],
    aggregate_metric: Callable[[List[Dict[str, str]], str, str], float],
    to_float: Callable[[Any], Optional[float]],
    sha256_file: Callable[[Path], str],
    verify_freeze_manifest: Callable[[Path, Path], Dict[str, Any]],
    version: str = "0.1.0",
) -> int:
    proj = Path(args.project_dir).resolve()
    ledger_p = Path(args.ledger).resolve() if args.ledger else (proj / "00_governance" / "CLAIMS_LEDGER.tsv").resolve()
    out_p = Path(args.output).resolve()

    if not ledger_p.exists():
        _write_json_out({"status": "EXPORT-FAILED", "error": f"CLAIMS_LEDGER.tsv missing: {_rel_label(ledger_p, proj)}"}, None)
        return 1

    # Load optional DESIGN_AUDIT.json
    design_audit: Dict[str, Any] = {}
    design_audit_p = Path(args.design_audit).resolve() if args.design_audit else (proj / "00_governance" / "DESIGN_AUDIT.json").resolve()
    design_audit_sha256 = ""
    if design_audit_p.exists():
        design_audit = json.loads(design_audit_p.read_text(encoding="utf-8"))
        design_audit_sha256 = sha256_file(design_audit_p)

    # Verify FROZEN_MANIFEST.tsv if present or required
    frozen_p = Path(args.frozen_manifest).resolve() if args.frozen_manifest else (proj / "00_governance" / "FROZEN_MANIFEST.tsv").resolve()
    frozen_manifest_sha256 = ""
    if frozen_p.exists() or args.strict_frozen:
        ok_frz, frozen_manifest_sha256, frz_err = _verify_frozen_manifest(frozen_p, proj, verify_freeze_manifest, sha256_file)
        if not ok_frz:
            _write_json_out({"status": "EXPORT-FAILED", "error": frz_err}, None)
            return 1

    # Optional assay lock and verified citations bib
    assay_lock_sha256 = ""
    if args.assay_lock:
        al_p = Path(args.assay_lock).resolve()
        if not al_p.exists():
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Assay lock missing: {args.assay_lock}"}, None)
            return 1
        assay_lock_sha256 = sha256_file(al_p)

    citations_bib_sha256 = ""
    if args.citations_bib:
        cb_p = Path(args.citations_bib).resolve()
        if not cb_p.exists():
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Verified citations bib missing: {args.citations_bib}"}, None)
            return 1
        citations_bib_sha256 = sha256_file(cb_p)

    # Optional claim metadata enrichment
    claim_meta: Dict[str, Dict[str, Any]] = {}
    if args.claim_meta_json:
        cm_raw = json.loads(Path(args.claim_meta_json).read_text(encoding="utf-8"))
        if isinstance(cm_raw, dict):
            claim_meta = {str(k): dict(v) for k, v in cm_raw.items() if isinstance(v, dict)}

    # Recompute and verify every claim in CLAIMS_LEDGER.tsv
    _, ledger_rows = read_table_rows(ledger_p)
    claims_out: List[Dict[str, Any]] = []
    claim_errors: List[Dict[str, Any]] = []
    table_cache: Dict[Path, List[Dict[str, str]]] = {}
    unit_counts: Dict[str, int] = {}

    for row in ledger_rows:
        cid = str(row.get("claim_id") or "").strip()
        if not cid:
            continue
        src_rel = str(row.get("source_table") or "").strip()
        src_p = Path(src_rel)
        if not src_p.is_absolute():
            src_p = (proj / src_p).resolve()
        if not src_p.exists():
            claim_errors.append({"claim_id": cid, "error": f"Source table missing: {src_rel}"})
            continue
        if src_p not in table_cache:
            _, t_rows = read_table_rows(src_p)
            table_cache[src_p] = t_rows

        metric_col = str(row.get("metric_col") or "").strip()
        agg = str(row.get("agg") or "").strip() or "value"
        row_filter = str(row.get("row_filter") or "").strip()
        unit = str(row.get("unit_of_inference") or "").strip() or "unspecified"
        unit_counts[unit] = unit_counts.get(unit, 0) + 1

        try:
            matched = filter_rows(table_cache[src_p], row_filter)
            obs = aggregate_metric(matched, metric_col, agg)
            exp = to_float(row.get("expected_value"))
            tol = to_float(row.get("tolerance"))
            if tol is None:
                tol = 1e-6
            if exp is None:
                claim_errors.append({"claim_id": cid, "error": "expected_value is non-numeric"})
                continue
            diff = abs(obs - exp)
            if diff > tol:
                claim_errors.append(
                    {
                        "claim_id": cid,
                        "expected": exp,
                        "observed": obs,
                        "tolerance": tol,
                        "error": f"Numeric drift {diff:.6g} exceeds tolerance {tol}",
                    }
                )
                continue
        except Exception as exc:
            claim_errors.append({"claim_id": cid, "error": str(exc)})
            continue

        extra = claim_meta.get(cid, {})
        first_row = matched[0] if len(matched) == 1 else {}
        exact_p = extra.get("exact_p")
        if exact_p is None and first_row:
            exact_p = _pick_first_float(first_row, ("exact_p", "p_val", "pval", "p_value", "meta_p", "p_emp", "lrt_p"), to_float)
        if exact_p is None and any(tok in metric_col.lower() for tok in ("pval", "p_val", "meta_p", "lrt_p")):
            exact_p = obs

        adj_p = extra.get("adj_p")
        if adj_p is None and first_row:
            adj_p = _pick_first_float(first_row, ("adj_p", "padj", "fdr", "meta_fdr", "q_val", "qvalue"), to_float)
        if adj_p is None and any(tok in metric_col.lower() for tok in ("fdr", "padj", "adj_p", "qval")):
            adj_p = obs

        ci_low = extra.get("ci_low")
        if ci_low is None and first_row:
            ci_low = _pick_first_float(first_row, ("ci_low", "ci95_low", "ci_lower"), to_float)
        ci_high = extra.get("ci_high")
        if ci_high is None and first_row:
            ci_high = _pick_first_float(first_row, ("ci_high", "ci95_high", "ci_upper"), to_float)

        test_method = str(extra.get("test_method") or (first_row and _pick_first_str(first_row, ("test_method", "method", "stat_test"))) or f"ledger_{agg}")
        n_units_val = extra.get("n_units")
        if n_units_val is None and first_row:
            nf = _pick_first_float(first_row, ("n_units", "n_total_gross", "clean_samples", "total_samples", "n_patients"), to_float)
            n_units_val = int(round(nf)) if nf is not None else len(matched)
        elif n_units_val is None:
            n_units_val = len(matched)

        notes_str = str(row.get("notes") or "")
        is_null_like = bool(
            (adj_p is not None and float(adj_p) >= _NULL_ALPHA_THRESHOLD)
            or (exact_p is not None and float(exact_p) >= _NULL_ALPHA_THRESHOLD and adj_p is None)
            or any(k in notes_str.lower() for k in ("null", "collapse", "auc=0.500", "non-specific"))
        )
        direction = str(extra.get("direction") or ("null" if is_null_like else ("positive" if obs > 0 else ("negative" if obs < 0 else "neutral"))))
        mandatory = bool(extra["mandatory_disclosure"]) if "mandatory_disclosure" in extra else bool(is_null_like and adj_p is not None)

        rec: Dict[str, Any] = {
            "claim_id": cid,
            "value": round(obs, 10),
            "expected_value": exp,
            "tolerance": tol,
            "exact_p": exact_p,
            "adj_p": adj_p,
            "ci_low": ci_low,
            "ci_high": ci_high,
            "test_method": test_method,
            "unit_of_inference": unit,
            "n_units": int(n_units_val),
            "source_file": _rel_label(src_p, proj),
            "source_file_sha256": sha256_file(src_p),
            "source_row_col": f"{row_filter or '*'} -> {metric_col}",
            "direction": direction,
            "evidence_tier": str(extra.get("evidence_tier") or "CLAIMS-VERIFIED"),
            "mandatory_disclosure": mandatory,
        }
        if extra.get("figure_ref"):
            rec["figure_ref"] = str(extra["figure_ref"])
        if extra.get("figure_panel_ids"):
            rec["figure_panel_ids"] = [str(p) for p in extra["figure_panel_ids"]]
        if extra.get("table_ref"):
            rec["table_ref"] = str(extra["table_ref"])
        claims_out.append(rec)

    if claim_errors or not claims_out:
        _write_json_out(
            {
                "status": "EXPORT-FAILED",
                "claims_verified": len(claims_out),
                "claim_errors": claim_errors or [{"error": "No valid claims found in CLAIMS_LEDGER.tsv"}],
            },
            None,
        )
        return 1

    # Design constraints
    scope = str(args.allowed_claim_scope or design_audit.get("allowed_claim_scope") or "DESCRIPTIVE_ONLY").strip()
    if scope not in ALLOWED_CLAIM_SCOPES:
        _write_json_out({"status": "EXPORT-FAILED", "error": f"Invalid allowed_claim_scope '{scope}'"}, None)
        return 1

    primary_unit = (
        str(args.unit_of_inference or "").strip()
        or str(design_audit.get("primary_unit_of_inference") or "").strip()
        or _infer_unit_from_day0(proj / "00_governance" / "DAY0_CONTRACT.md")
        or max(unit_counts.items(), key=lambda kv: kv[1])[0]
    )

    n_per_arm: Dict[str, int] = dict(design_audit.get("n_per_arm") or {})
    if args.n_per_arm_json:
        raw_arm = args.n_per_arm_json.strip()
        arm_obj = json.loads(Path(raw_arm).read_text(encoding="utf-8")) if raw_arm.startswith(("/", ".")) or Path(raw_arm).exists() else json.loads(raw_arm)
        n_per_arm = {str(k): int(v) for k, v in arm_obj.items()}

    confounders: List[str] = list(design_audit.get("confounders") or [])
    if args.confounders:
        confounders = [c.strip() for c in args.confounders.split(",") if c.strip()]

    forbidden_terms: List[str] = list(design_audit.get("forbidden_overclaim_terms") or DEFAULT_OVERCLAIM_TERMS[scope])
    if args.forbidden_terms:
        extra_terms = [t.strip() for t in args.forbidden_terms.split(",") if t.strip()]
        for et in extra_terms:
            if et not in forbidden_terms:
                forbidden_terms.append(et)

    design_constraints: Dict[str, Any] = {
        "primary_unit_of_inference": primary_unit,
        "n_per_arm": n_per_arm,
        "confounders": confounders,
        "allowed_claim_scope": scope,
        "forbidden_overclaim_terms": forbidden_terms,
    }

    # Negative and null findings (Section 3.5)
    claim_index = {c["claim_id"]: c for c in claims_out}
    null_findings: List[Dict[str, Any]] = []
    covered_null_cids: Set[str] = set()

    if args.null_findings_json:
        nf_raw = json.loads(Path(args.null_findings_json).read_text(encoding="utf-8"))
        if not isinstance(nf_raw, list):
            _write_json_out({"status": "EXPORT-FAILED", "error": "--null-findings-json must contain a JSON array"}, None)
            return 1
        for idx, item in enumerate(nf_raw, start=1):
            mand = bool(item.get("mandatory_disclosure", True))
            cid_ref = str(item.get("claim_id") or "").strip()
            if mand and cid_ref not in claim_index:
                _write_json_out(
                    {"status": "EXPORT-FAILED", "error": f"Mandatory null finding '{item.get('finding_id', idx)}' claim_id '{cid_ref}' missing from CLAIMS_LEDGER.tsv"},
                    None,
                )
                return 1
            src_c = claim_index.get(cid_ref, {})
            null_findings.append(
                {
                    "finding_id": str(item.get("finding_id") or f"NULL-{idx:03d}"),
                    "claim_id": cid_ref,
                    "summary": str(item.get("summary") or f"Mandatory null/negative disclosure for {cid_ref}"),
                    "required_keywords": [str(k) for k in (item.get("required_keywords") or [])],
                    "mandatory_disclosure": mand,
                    "source_file": str(item.get("source_file") or src_c.get("source_file") or ""),
                    "source_file_sha256": str(item.get("source_file_sha256") or src_c.get("source_file_sha256") or ""),
                }
            )
            if cid_ref:
                covered_null_cids.add(cid_ref)

    if not args.no_auto_detect_nulls:
        auto_idx = len(null_findings) + 1
        for c in claims_out:
            if c["claim_id"] in covered_null_cids:
                continue
            if c["mandatory_disclosure"]:
                null_findings.append(
                    {
                        "finding_id": f"NULL-{auto_idx:03d}",
                        "claim_id": c["claim_id"],
                        "summary": f"Adjusted p/FDR >= {_NULL_ALPHA_THRESHOLD} null/non-significant finding ({c['claim_id']} = {c['value']})",
                        "required_keywords": [],
                        "mandatory_disclosure": True,
                        "source_file": c["source_file"],
                        "source_file_sha256": c["source_file_sha256"],
                    }
                )
                auto_idx += 1

    # Verdict certificates & Danqing receipts (Section 3.7)
    verdict_certs: List[Dict[str, Any]] = []
    for dc_raw in args.danqing_certs or []:
        dc_p = Path(dc_raw).resolve()
        if not dc_p.exists():
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Danqing certificate missing: {dc_raw}"}, None)
            return 1
        cert = json.loads(dc_p.read_text(encoding="utf-8"))
        if cert.get("schema_version") != DANQING_CERT_SCHEMA:
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Invalid Danqing cert schema in {_rel_label(dc_p, proj)}"}, None)
            return 1
        calc_sha = canonical_payload_sha256(cert, "certificate_sha256")
        if calc_sha != str(cert.get("certificate_sha256") or "").lower():
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Danqing certificate SHA-256 tampered: {_rel_label(dc_p, proj)}"}, None)
            return 1
        if not bool(cert.get("all_gates_passed")):
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Danqing certificate failed gates: {_rel_label(dc_p, proj)}"}, None)
            return 1
        verdict_certs.append(
            {
                "kind": DANQING_CERT_SCHEMA,
                "path": _rel_label(dc_p, proj),
                "modality": str(cert.get("modality") or "figure"),
                "certificate_sha256": str(cert["certificate_sha256"]).lower(),
                "all_gates_passed": True,
            }
        )

    for vd_raw in args.verdicts or []:
        vd_p = Path(vd_raw).resolve()
        if not vd_p.exists():
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Verdict file missing: {vd_raw}"}, None)
            return 1
        v_rec = _parse_verdict_receipt(vd_p, proj, sha256_file)
        if v_rec["tier"] in _REJECTING_TIERS:
            _write_json_out(
                {"status": "EXPORT-FAILED", "error": f"Non-admissible verdict tier '{v_rec['tier']}' rejected: {v_rec['path']}"},
                None,
            )
            return 1
        if v_rec["author_session_id"] and v_rec["reviewer_session_id"] and v_rec["author_session_id"] == v_rec["reviewer_session_id"]:
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Cosplay verdict rejected (author == reviewer): {v_rec['path']}"}, None)
            return 1
        verdict_certs.append(v_rec)

    payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "created_at_utc": _utc_now_iso(),
        "producer": {
            "tool": "gewu",
            "version": version,
            "project_root": proj.name,
        },
        "project_id": str(args.project_id or proj.name),
        "frozen_manifest_sha256": frozen_manifest_sha256,
        "claims_ledger_sha256": sha256_file(ledger_p),
        "assay_lock_sha256": assay_lock_sha256,
        "design_audit_sha256": design_audit_sha256,
        "verified_citations_bib_sha256": citations_bib_sha256,
        "exploratory_trials_count": _count_exploratory_trials(proj),
        "design_constraints": design_constraints,
        "claims": claims_out,
        "negative_and_null_findings": null_findings,
        "verdict_certificates": verdict_certs,
    }

    if args.figure_assets_json:
        fa_raw = json.loads(Path(args.figure_assets_json).read_text(encoding="utf-8"))
        if not isinstance(fa_raw, list):
            _write_json_out({"status": "EXPORT-FAILED", "error": "--figure-assets-json must contain a JSON array"}, None)
            return 1
        payload["figure_assets"] = fa_raw

    payload["bundle_sha256"] = canonical_payload_sha256(payload, "bundle_sha256")
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = {
        "status": "EVIDENCE-PACK-EXPORTED",
        "schema_version": SCHEMA_VERSION,
        "project_id": payload["project_id"],
        "allowed_claim_scope": scope,
        "claims_count": len(claims_out),
        "mandatory_nulls_count": sum(1 for n in null_findings if n.get("mandatory_disclosure")),
        "verdict_certificates_count": len(verdict_certs),
        "frozen_manifest_sha256": frozen_manifest_sha256,
        "bundle_sha256": payload["bundle_sha256"],
        "output": str(out_p),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def _resolve_under_root(raw_path: str, root: Path) -> Path:
    p = Path(raw_path)
    if not p.is_absolute():
        return (root / p).resolve()
    return p.resolve()


def cmd_verify_evidence_binding(
    args: argparse.Namespace,
    *,
    sha256_file: Callable[[Path], str],
    scan_privacy_lines: Callable[[List[str], str, Optional[Sequence[Tuple[str, re.Pattern[str]]]]], List[Dict[str, Any]]],
) -> int:
    bundle_p = Path(args.bundle).resolve()
    root = Path(args.repo_root).resolve()
    defects: List[Dict[str, Any]] = []

    if not bundle_p.exists():
        _write_json_out({"status": "REJECTED", "defects": [{"rule": "BUNDLE_MISSING", "detail": str(bundle_p)}]}, args.output)
        return 1

    bundle_text = bundle_p.read_text(encoding="utf-8")
    bundle = json.loads(bundle_text)

    # Check 1: Cryptographic Provenance Integrity
    if bundle.get("schema_version") != SCHEMA_VERSION:
        defects.append({"rule": "INVALID_BUNDLE_SCHEMA", "detail": f"Expected {SCHEMA_VERSION}, got {bundle.get('schema_version')}"})

    expected_b_sha = str(bundle.get("bundle_sha256") or "").lower()
    if canonical_payload_sha256(bundle, "bundle_sha256") != expected_b_sha:
        defects.append({"rule": "BUNDLE_SHA256_MISMATCH", "detail": "evidence_bundle.json failed canonical SHA-256 verification"})

    ledger_p = Path(args.ledger).resolve() if args.ledger else (root / "00_governance" / "CLAIMS_LEDGER.tsv").resolve()
    if not ledger_p.exists():
        defects.append({"rule": "CLAIMS_LEDGER_MISSING", "detail": _rel_label(ledger_p, root)})
    elif sha256_file(ledger_p).lower() != str(bundle.get("claims_ledger_sha256") or "").lower():
        defects.append({"rule": "CLAIMS_LEDGER_SHA256_MISMATCH", "detail": "On-disk CLAIMS_LEDGER.tsv diverges from signed evidence bundle"})

    frz_sha = str(bundle.get("frozen_manifest_sha256") or "").strip().lower()
    if frz_sha:
        frz_p = (root / "00_governance" / "FROZEN_MANIFEST.tsv").resolve()
        if not frz_p.exists() or sha256_file(frz_p).lower() != frz_sha:
            defects.append({"rule": "FROZEN_MANIFEST_SHA256_MISMATCH", "detail": "On-disk FROZEN_MANIFEST.tsv missing or diverges from signed bundle"})

    da_sha = str(bundle.get("design_audit_sha256") or "").strip().lower()
    if da_sha:
        da_p = (root / "00_governance" / "DESIGN_AUDIT.json").resolve()
        if not da_p.exists() or sha256_file(da_p).lower() != da_sha:
            defects.append({"rule": "DESIGN_AUDIT_SHA256_MISMATCH", "detail": "On-disk DESIGN_AUDIT.json missing or diverges from signed bundle"})

    for vc in bundle.get("verdict_certificates") or []:
        kind = vc.get("kind")
        vc_rel = str(vc.get("path") or "").strip()
        if kind == DANQING_CERT_SCHEMA:
            if not bool(vc.get("all_gates_passed")):
                defects.append({"rule": "DANQING_CERT_GATES_FAILED", "detail": vc_rel})
            if not vc_rel:
                defects.append({"rule": "DANQING_CERT_ONDISK_MISMATCH", "detail": "Danqing certificate missing path"})
            else:
                dc_disk = _resolve_under_root(vc_rel, root)
                if not dc_disk.exists():
                    defects.append({"rule": "DANQING_CERT_ONDISK_MISMATCH", "detail": f"On-disk Danqing certificate missing: {vc_rel}"})
                else:
                    try:
                        cert_obj = json.loads(dc_disk.read_text(encoding="utf-8"))
                        calc_csha = canonical_payload_sha256(cert_obj, "certificate_sha256")
                        exp_csha = str(vc.get("certificate_sha256") or "").lower()
                        if (
                            cert_obj.get("schema_version") != DANQING_CERT_SCHEMA
                            or calc_csha != exp_csha
                            or str(cert_obj.get("certificate_sha256") or "").lower() != exp_csha
                            or not bool(cert_obj.get("all_gates_passed"))
                        ):
                            defects.append({"rule": "DANQING_CERT_ONDISK_MISMATCH", "detail": f"On-disk Danqing certificate failed integrity or gates: {vc_rel}"})
                    except Exception as exc:
                        defects.append({"rule": "DANQING_CERT_ONDISK_MISMATCH", "detail": f"Invalid JSON in {vc_rel}: {exc}"})
        if kind == "gewu.verdict":
            v_tier = str(vc.get("tier") or "UNSPECIFIED").upper()
            if v_tier in _REJECTING_TIERS:
                defects.append({"rule": "REJECTED_VERDICT_CERTIFICATE", "detail": f"{vc_rel} carries non-admissible tier '{v_tier}'"})
            a_id = str(vc.get("author_session_id") or "")
            r_id = str(vc.get("reviewer_session_id") or "")
            if a_id and r_id and a_id == r_id:
                defects.append({"rule": "COSPLAY_VERDICT_FORBIDDEN", "detail": f"{vc_rel} has author == reviewer ({a_id})"})
            if not vc_rel:
                defects.append({"rule": "VERDICT_CERT_ARTIFACT_MISMATCH", "detail": "Verdict certificate missing path"})
            else:
                vp_disk = _resolve_under_root(vc_rel, root)
                exp_vsha = str(vc.get("sha256") or "").lower()
                if not vp_disk.exists() or sha256_file(vp_disk).lower() != exp_vsha:
                    defects.append({"rule": "VERDICT_CERT_ARTIFACT_MISMATCH", "detail": f"On-disk verdict file missing or SHA-256 tampered: {vc_rel}"})
                else:
                    disk_rec = _parse_verdict_receipt(vp_disk, root, sha256_file)
                    if disk_rec["tier"] in _REJECTING_TIERS:
                        defects.append({"rule": "REJECTED_VERDICT_CERTIFICATE", "detail": f"On-disk verdict {vc_rel} resolved to '{disk_rec['tier']}'"})

    manifest: Optional[Dict[str, Any]] = None
    manifest_text = ""
    if args.manifest:
        m_p = Path(args.manifest).resolve()
        if not m_p.exists():
            defects.append({"rule": "WENSHU_MANIFEST_MISSING", "detail": str(m_p)})
        else:
            manifest_text = m_p.read_text(encoding="utf-8")
            manifest = json.loads(manifest_text)
            if manifest.get("schema_version") != WENSHU_MANIFEST_SCHEMA:
                defects.append({"rule": "INVALID_WENSHU_MANIFEST_SCHEMA", "detail": str(manifest.get("schema_version"))})
            if canonical_payload_sha256(manifest, "manifest_sha256") != str(manifest.get("manifest_sha256") or "").lower():
                defects.append({"rule": "MANIFEST_SHA256_MISMATCH", "detail": "Wenshu compilation manifest failed canonical SHA-256 verification"})
            if str(manifest.get("bundle_sha256") or "").lower() != expected_b_sha:
                defects.append({"rule": "MANIFEST_BUNDLE_MISMATCH", "detail": "Manifest bundle_sha256 does not match evidence bundle"})
            if str(manifest.get("claims_ledger_sha256") or "").lower() != str(bundle.get("claims_ledger_sha256") or "").lower():
                defects.append({"rule": "MANIFEST_LEDGER_MISMATCH", "detail": "Manifest claims_ledger_sha256 does not match evidence bundle"})
            b_bib_sha = str(bundle.get("verified_citations_bib_sha256") or "").strip().lower()
            m_bib_sha = str(manifest.get("citations_bib_sha256") or "").strip().lower()
            if b_bib_sha and m_bib_sha and b_bib_sha != m_bib_sha:
                defects.append({"rule": "MANIFEST_CITATIONS_BIB_MISMATCH", "detail": "Manifest citations_bib_sha256 diverges from bundle verified_citations_bib_sha256"})
            for path_key, sha_key in (
                ("template_md_path", "template_md_sha256"),
                ("compiled_md_path", "compiled_md_sha256"),
                ("docx_path", "docx_sha256"),
                ("citations_bib_path", "citations_bib_sha256"),
            ):
                declared_p = str(manifest.get(path_key) or "").strip()
                declared_sha = str(manifest.get(sha_key) or "").strip().lower()
                if declared_p:
                    fp = _resolve_under_root(declared_p, root)
                    if not fp.exists():
                        defects.append({"rule": "MANIFEST_ARTIFACT_MISSING", "detail": f"{path_key}: {declared_p}"})
                    elif declared_sha and sha256_file(fp).lower() != declared_sha:
                        defects.append({"rule": "MANIFEST_ARTIFACT_SHA256_MISMATCH", "detail": f"{path_key}: {declared_p}"})

    # Load template and compiled texts
    tmpl_text = ""
    if args.template:
        tp = Path(args.template).resolve()
        if not tp.exists():
            defects.append({"rule": "TEMPLATE_MISSING", "detail": str(tp)})
        else:
            tmpl_text = tp.read_text(encoding="utf-8", errors="replace")
    elif manifest and manifest.get("template_md_path"):
        tp = _resolve_under_root(str(manifest["template_md_path"]), root)
        if tp.exists():
            tmpl_text = tp.read_text(encoding="utf-8", errors="replace")

    compiled_text = ""
    if args.compiled:
        cp = Path(args.compiled).resolve()
        if not cp.exists():
            defects.append({"rule": "COMPILED_MANUSCRIPT_MISSING", "detail": str(cp)})
        else:
            compiled_text = cp.read_text(encoding="utf-8", errors="replace")
    elif manifest and manifest.get("compiled_md_path"):
        cp = _resolve_under_root(str(manifest["compiled_md_path"]), root)
        if cp.exists():
            compiled_text = cp.read_text(encoding="utf-8", errors="replace")

    if compiled_text:
        unresolved_compiled = sorted(set(_CLAIM_TOKEN_RE.findall(compiled_text)))
        if unresolved_compiled:
            defects.append(
                {
                    "rule": "UNRESOLVED_CLAIM_PLACEHOLDER",
                    "detail": f"Compiled manuscript retains unresolved {{CLAIM:...}} tokens: {unresolved_compiled}",
                }
            )

    # Check 2: Design-Scope & Unit-of-Inference Overclaim Guard
    dc = bundle.get("design_constraints") or {}
    scope = str(dc.get("allowed_claim_scope") or "")
    if scope not in ALLOWED_CLAIM_SCOPES:
        defects.append({"rule": "INVALID_ALLOWED_CLAIM_SCOPE", "detail": f"Invalid scope '{scope}'"})

    bundle_claim_ids = {str(c.get("claim_id") or "").strip() for c in (bundle.get("claims") or [])}
    claims_used: Set[str] = set(_CLAIM_TOKEN_RE.findall(tmpl_text))
    if manifest and isinstance(manifest.get("claims_used"), list):
        claims_used.update(str(c).strip() for c in manifest["claims_used"] if str(c).strip())

    unknown_used = sorted(cid for cid in claims_used if cid not in bundle_claim_ids)
    if unknown_used:
        defects.append({"rule": "UNKNOWN_CLAIMS_REFERENCED", "detail": f"Claims absent from evidence bundle: {unknown_used}"})

    prose_to_scan = compiled_text if compiled_text else tmpl_text
    body_prose = _strip_references_section(prose_to_scan)
    forbidden_terms = [str(t).strip() for t in (dc.get("forbidden_overclaim_terms") or []) if str(t).strip()]
    if body_prose and forbidden_terms:
        for term in forbidden_terms:
            rx = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])", flags=re.IGNORECASE)
            for m in rx.finditer(body_prose):
                prefix = body_prose[max(0, m.start() - 48) : m.start()]
                if _NEGATION_PREFIX_RE.search(prefix):
                    continue
                line_no = body_prose[: m.start()].count("\n") + 1
                defects.append(
                    {
                        "rule": "SCOPE_OVERCLAIM_VIOLATION",
                        "line": line_no,
                        "detail": f"Term '{m.group(0)}' violates allowed_claim_scope='{scope}'",
                    }
                )

    # Check 3: Mandatory Null / Negative-Result Non-Omission
    nulls = bundle.get("negative_and_null_findings") or []
    check_binding_presence = bool(tmpl_text or manifest is not None)
    for nf in nulls:
        if not bool(nf.get("mandatory_disclosure")):
            continue
        fid = str(nf.get("finding_id") or "")
        cid_ref = str(nf.get("claim_id") or "").strip()
        if not cid_ref or cid_ref not in bundle_claim_ids:
            defects.append({"rule": "INVALID_MANDATORY_NULL_BINDING", "detail": f"{fid} missing valid claim_id '{cid_ref}'"})
            continue
        if check_binding_presence and cid_ref not in claims_used:
            defects.append(
                {
                    "rule": "MANDATORY_NULL_CLAIM_OMITTED",
                    "detail": f"Mandatory null finding {fid} (CLAIM:{cid_ref}) omitted from manuscript template/manifest",
                }
            )
        req_kw = [str(k).strip() for k in (nf.get("required_keywords") or []) if str(k).strip()]
        if body_prose and req_kw:
            body_low = body_prose.lower()
            missing_kw = [k for k in req_kw if k.lower() not in body_low]
            if missing_kw:
                defects.append(
                    {
                        "rule": "MANDATORY_NULL_KEYWORD_OMITTED",
                        "detail": f"Mandatory null finding {fid} missing required keywords in prose: {missing_kw}",
                    }
                )

    # Check 4: Pre-Release Privacy Gate
    privacy_targets: List[Tuple[str, str]] = [("evidence_bundle.json", bundle_text)]
    if manifest_text:
        privacy_targets.append(("wenshu_manifest.json", manifest_text))
    if tmpl_text:
        privacy_targets.append(("manuscript_template.md", tmpl_text))
    if compiled_text:
        privacy_targets.append(("manuscript_compiled.md", compiled_text))
    for label, content in privacy_targets:
        hits = scan_privacy_lines(content.splitlines(), label, None)
        for h in hits:
            defects.append(
                {
                    "rule": "PRIVACY_LEAK_IN_DELIVERABLE",
                    "file": label,
                    "line": h["line"],
                    "detail": f"{h['rule']}: {h['match']}",
                }
            )

    passed = len(defects) == 0
    report = {
        "status": "EVIDENCE-BOUND" if passed else "REJECTED",
        "tier": "CLAIMS-VERIFIED" if passed else "REJECTED",
        "allowed_claim_scope": scope,
        "claims_total": len(bundle_claim_ids),
        "claims_used_count": len(claims_used),
        "mandatory_nulls_checked": sum(1 for n in nulls if n.get("mandatory_disclosure")),
        "defect_count": len(defects),
        "defects": defects,
    }
    _write_json_out(report, args.output)
    return 0 if passed else 1
