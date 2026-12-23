#!/usr/bin/env python3
"""
evidence_pack.py — Signed Evidence Pack Exporter and Surgical Post-Writing Binding
Verifier for Gewu (格物) Empirical Research OS (100% Python 3.9+ stdlib).

Implements Contract B (`gewu.evidence_bundle.v1.0`), Contract C (`danqing.fidelity_certificate.v1.0`
read-only receipt verification), Contract D (`wenshu.compile_manifest.v1.0` binding checks),
Contract E (`suite.defect_ticket.v1.1`), Contract F (`RO-Crate 1.1` / `W3C PROV-O`),
Contract G (`gewu.evidence_bundle.v1.1`), and Section 6 (`verify-evidence-binding`).
"""
# UNIT_OF_INFERENCE: study_evidence_bundle
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple


def _set_safe_csv_field_limit() -> None:
    """Safely raise csv.field_size_limit so wide bioinformatics TSVs (>128 KB) never crash."""
    max_int = sys.maxsize
    while True:
        try:
            csv.field_size_limit(max_int)
            break
        except OverflowError:
            max_int //= 10


_set_safe_csv_field_limit()

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import recompute_oracle  # noqa: E402
import world_model  # noqa: E402

try:
    from rocrate.rocrate import ROCrate  # type: ignore
    _HAS_ROCRATE = True
except ImportError:
    ROCrate = None
    _HAS_ROCRATE = False

SCHEMA_VERSION = "gewu.evidence_bundle.v1.0"
SCHEMA_VERSION_V1_1 = "gewu.evidence_bundle.v1.1"
SCHEMA_VERSION_V2_0 = "gewu.evidence_bundle.v2.0"
SUPPORTED_BUNDLE_SCHEMAS: Tuple[str, ...] = (SCHEMA_VERSION, SCHEMA_VERSION_V1_1, SCHEMA_VERSION_V2_0)
RELEASE_SEAL_SCHEMA = "gewu.release_seal.v2.0"
STATIC_CLEAN_DISCLAIMER = (
    "STATIC-CLEAN, TABLES-CLEAN, and RELEASE-SEALED verify necessary schema, provenance, and forensic gates only; "
    "they do not substitute for formula/design-matrix inspection or fresh-eyes scientific logic review "
    "(SUITE_INTEROP_CONTRACT_v3 Law 0)."
)
DESIGN_CARD_REQUIRED_FIELDS: Tuple[str, ...] = (
    "formula_spec",
    "contrast_matrix",
    "unit_of_inference",
    "dof_formula",
    "multiple_testing_family",
    "frozen_sap_decision_rules",
    "author_session_fp",
    "reviewer_session_fp",
)
DEFECT_TICKET_SCHEMA = "suite.defect_ticket.v1.1"
ROCRATE_CONTEXT = "https://w3id.org/ro/crate/1.1/context"
DANQING_CERT_SCHEMA = "danqing.fidelity_certificate.v1.0"
WENSHU_MANIFEST_SCHEMA = "wenshu.compile_manifest.v1.0"


_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def session_fp(conversation_id: str) -> str:
    """Compute salted SHA-256 fingerprint for a runtime conversation ID."""
    return hashlib.sha256(f"gewu.session.v2:{conversation_id}".encode("utf-8")).hexdigest()


def _parse_iso_ts_utc(raw_val: str) -> Optional[float]:
    """Parse an ISO-8601 timestamp string (including trailing Z) to UTC epoch seconds."""
    txt = str(raw_val or "").strip()
    if not txt:
        return None
    norm = txt[:-1] + "+00:00" if txt.endswith(("Z", "z")) else txt
    try:
        parsed = dt.datetime.fromisoformat(norm)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.timestamp()


def _parse_round_num(raw_val: str) -> Optional[int]:
    txt = str(raw_val or "").strip()
    if not txt:
        return None
    m = re.search(r"(\d+)", txt)
    return int(m.group(1)) if m else None

_TICKET_SOURCE_PILLARS = {"gewu", "danqing", "wenshu", "steward"}
_TICKET_TARGET_PILLARS = {"gewu", "danqing", "wenshu", "research_world"}
_TICKET_SEVERITIES = {"CRITICAL", "HIGH", "WARNING"}
_TICKET_CATEGORIES = {
    "EXECUTION_DRIFT",
    "IMAGE_DUPLICATION",
    "SOURCE_DATA_MISMATCH",
    "CITATION_ENTAILMENT",
    "EQUATOR_OMISSION",
    "STEALTH_FILLER",
    "OVERCLAIM",
    "RETRACTION_ALERT",
    "REBUTTAL_EXPERIMENT_REQUIRED",
}
_TICKET_STATUSES = {"OPEN", "MITIGATED", "CLOSED_VERIFIED", "WONTFIX_DISCLOSED"}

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
    r"(?:\b(?:not|non|no|zero|cannot|can\s+not|without|never|neither|forbid(?:s|den)?|"
    r"does\s+not|do\s+not|did\s+not|failed\s+to|unable\s+to|rather\s+than)\b[\s\-\w,;:()]{0,36}$|"
    r"(?:未|并非|不能|无法|不可|绝不可|而非|严禁|禁止)[^\n。；;，,]{0,20}$)",
    re.IGNORECASE,
)
_CLAIM_TOKEN_RE = re.compile(r"\{\{CLAIM:([A-Za-z0-9_.-]+)(?::[^}]+)?\}\}")
_REF_HEADING_RE = re.compile(r"(?im)^#{1,3}\s+(?:references|bibliography|参考文献)\b")
_NULL_ALPHA_THRESHOLD = 0.05

_CURATED_PROVENANCE_TYPES = {"custom_literature_curated", "platform_builtin"}
_SUPERSEDED_CONTEXT_RE = re.compile(
    r"(?:\b(?:superseded|replaced|deprecated|legacy|formerly|withdrawn|retired)\b[\s\-\w,;:()]{0,36}$)",
    re.IGNORECASE,
)

_STAT_TYPE_TO_DANQING_RECIPE: Dict[str, str] = {
    "two_arm_opposing": "butterfly_mirrored_bar",
    "opposing_enrichment": "butterfly_mirrored_bar",
    "multi_group_de": "multi_group_banded_volcano",
    "dual_matrix": "dual_triangle_heatmap",
    "multitrack_cohort": "multi_track_aligned_composite",
    "group_distribution": "raincloud_diff",
    "multi_cohort_corr": "faceted_bubble_corr",
    "compartment_fc_fc": "fc_fc_diagonal_band",
    "circular_grouped": "circular_grouped_bar",
    "mantel_network": "mantel_network_heatmap",
    "dense_scatter": "density_contour_scatter",
    "oncoprint_multimodal": "oncoprint_clinical_trackstack",
    "continuous_survival": "continuous_spline_hazard",
    "paired_pre_post": "paired_donor_slope_trajectory",
    "multivariate_clinical_cox": "multivariate_forest_ablation",
}


def _validate_visual_intent_hints(raw: Any) -> Tuple[Optional[List[Dict[str, Any]]], List[Dict[str, Any]]]:
    """Validate & normalize optional visual_intent_hints[] for Danqing/Wenshu recipe routing."""
    defects: List[Dict[str, Any]] = []
    if not isinstance(raw, list):
        return None, [{"rule": "INVALID_VISUAL_INTENT_HINTS", "detail": "visual_intent_hints must be a JSON array"}]
    normalized: List[Dict[str, Any]] = []
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            defects.append({"rule": "INVALID_VISUAL_INTENT_HINTS", "detail": f"visual_intent_hints[{idx}] must be an object"})
            continue
        stat_type = str(entry.get("stat_type") or "").strip().lower()
        recipe_id = str(entry.get("recommended_recipe_id") or entry.get("recipe_id") or "").strip()
        if not recipe_id and stat_type in _STAT_TYPE_TO_DANQING_RECIPE:
            recipe_id = _STAT_TYPE_TO_DANQING_RECIPE[stat_type]
        if not recipe_id:
            defects.append(
                {
                    "rule": "INVALID_VISUAL_INTENT_HINTS",
                    "detail": f"visual_intent_hints[{idx}] requires 'recommended_recipe_id' or known 'stat_type'",
                }
            )
            continue
        item = dict(entry)
        item["recommended_recipe_id"] = recipe_id
        if stat_type:
            item["stat_type"] = stat_type
        item.setdefault("visual_mode", "paper")
        item.setdefault("cutpoint_policy", "cutpoint_free_continuous" if stat_type == "continuous_survival" else "unspecified")
        serialized = json.dumps(item, ensure_ascii=False).splitlines()
        for jh in scan_public_jargon_lines(serialized, f"visual_intent_hints[{idx}]"):
            defects.append(
                {
                    "rule": "PUBLIC_INTERNAL_JARGON_LEAK",
                    "file": f"visual_intent_hints[{idx}]",
                    "line": jh["line"],
                    "detail": f"Internal audit token '{jh['match']}' ({jh['token_tag']}) leaked into visual_intent_hints",
                }
            )
        normalized.append(item)
    return normalized, defects

_PREREGISTERED_CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:pre[- ]?registered|Day[- ]?0\s+primary)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_REBUTTAL_NEGATION_RE = re.compile(
    r"(?:\b(?:not|non|no|never|without|unlike|neither|instead\s+of|rather\s+than|distinct\s+from|not\s+a)\b[\s\-\w,;:()]{0,36}$|"
    r"(?:未|并非|而非|不同于|不是)[^\n。；;，,]{0,20}$)",
    re.IGNORECASE,
)
_POST_HOC_DISCLOSURE_RE = re.compile(
    r"(?:\b(?:post[- ]?hoc|rebuttal|exploratory|sensitivity\s+analysis|unregistered)\b|事后|补充实验|审稿回复)",
    re.IGNORECASE,
)
_HEADING_LINE_RE = re.compile(r"^\s*#{1,6}\s+(.+)$")
_SENTENCE_SPLIT_RE = re.compile(r"\.(?!\d)|[!?。；;]")


def _has_non_negated_preregistered(span: str) -> Optional[re.Match[str]]:
    for m in _PREREGISTERED_CLAIM_RE.finditer(span):
        prefix = span[max(0, m.start() - 48) : m.start()]
        if _NEGATION_PREFIX_RE.search(prefix) or _REBUTTAL_NEGATION_RE.search(prefix):
            continue
        return m
    return None


def _iter_sentences_with_headings(body_text: str) -> List[Tuple[int, str, str]]:
    out: List[Tuple[int, str, str]] = []
    current_heading = ""
    for line_no, raw_line in enumerate(body_text.splitlines(), start=1):
        hm = _HEADING_LINE_RE.match(raw_line)
        if hm:
            current_heading = hm.group(1).strip()
            continue
        for sent in _SENTENCE_SPLIT_RE.split(raw_line):
            cleaned = sent.strip()
            if cleaned:
                out.append((line_no, current_heading, cleaned))
    return out


def _candidate_claim_value_tokens(claim: Dict[str, Any], extra_formats: Sequence[str]) -> List[str]:
    tokens: List[str] = []
    seen: Set[str] = set()
    for raw_val in (claim.get("value"), claim.get("expected_value")):
        if not isinstance(raw_val, (int, float)) or isinstance(raw_val, bool):
            continue
        fval = float(raw_val)
        cands = [f"{fval:.4g}", str(fval), f"{fval:.2f}", f"{fval:.3f}"]
        if fval.is_integer():
            cands.append(str(int(fval)))
        for fmt in extra_formats:
            try:
                if fmt.endswith("d"):
                    cands.append(format(int(round(fval)), fmt))
                else:
                    cands.append(format(fval, fmt))
            except (ValueError, TypeError):
                pass
        for c in cands:
            if c and c not in seen:
                seen.add(c)
                tokens.append(c)
    return tokens


def _check_post_hoc_rebuttal_disguise(
    claims: Sequence[Dict[str, Any]],
    tmpl_text: str,
    compiled_text: str,
) -> List[Dict[str, Any]]:
    rebuttal_claims = [c for c in claims if isinstance(c, dict) and bool(c.get("post_hoc_rebuttal"))]
    if not rebuttal_claims or (not tmpl_text and not compiled_text):
        return []

    defects: List[Dict[str, Any]] = []
    seen_keys: Set[Tuple[str, str, int]] = set()
    tmpl_body = _strip_references_section(tmpl_text) if tmpl_text else ""
    compiled_body = _strip_references_section(compiled_text) if compiled_text else ""
    tmpl_sentences = _iter_sentences_with_headings(tmpl_body) if tmpl_body else []
    compiled_sentences = _iter_sentences_with_headings(compiled_body) if compiled_body else []

    for claim in rebuttal_claims:
        cid = str(claim.get("claim_id") or "").strip()
        if not cid:
            continue
        token_rx = re.compile(rf"\{{\{{CLAIM:{re.escape(cid)}(?::([^}}]+))?\}}\}}")
        fmt_specs = [m.group(1).strip() for m in token_rx.finditer(tmpl_body) if m.group(1)]

        for line_no, heading, sent in tmpl_sentences:
            if not token_rx.search(sent):
                continue
            m = _has_non_negated_preregistered(sent)
            if m is None and heading and not _POST_HOC_DISCLOSURE_RE.search(sent):
                m = _has_non_negated_preregistered(heading)
            if m is not None:
                key = (cid, m.group(0).lower(), line_no)
                if key not in seen_keys:
                    seen_keys.add(key)
                    defects.append(
                        {
                            "rule": "POST_HOC_DISGUISED_AS_PREREGISTERED",
                            "severity": "CRITICAL",
                            "category": "OVERCLAIM",
                            "claim_id": cid,
                            "line": line_no,
                            "detail": (
                                f"Post-hoc rebuttal claim '{cid}' described as '{m.group(0)}' "
                                "without negation or post-hoc disclosure"
                            ),
                        }
                    )

        val_tokens = _candidate_claim_value_tokens(claim, fmt_specs)
        ref_parts = [re.escape(cid)] + [re.escape(tok) for tok in val_tokens]
        compiled_ref_rx = re.compile(rf"(?<![A-Za-z0-9_.])(?:{'|'.join(ref_parts)})(?!\.[0-9]|[A-Za-z0-9_])")
        for line_no, heading, sent in compiled_sentences:
            if not compiled_ref_rx.search(sent):
                continue
            m = _has_non_negated_preregistered(sent)
            if m is None and heading and not _POST_HOC_DISCLOSURE_RE.search(sent):
                m = _has_non_negated_preregistered(heading)
            if m is not None:
                key = (cid, m.group(0).lower(), line_no)
                if key not in seen_keys:
                    seen_keys.add(key)
                    defects.append(
                        {
                            "rule": "POST_HOC_DISGUISED_AS_PREREGISTERED",
                            "severity": "CRITICAL",
                            "category": "OVERCLAIM",
                            "claim_id": cid,
                            "line": line_no,
                            "detail": (
                                f"Post-hoc rebuttal claim '{cid}' described as '{m.group(0)}' "
                                "without negation or post-hoc disclosure"
                            ),
                        }
                    )
    return defects


PUBLIC_JARGON_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("HONEST_PAREN", re.compile(r"\(Honest\)", re.IGNORECASE)),
    ("HONEST_LIMITATIONS", re.compile(r"\bHonest\s+Limitations\b", re.IGNORECASE)),
    ("SLIDE_FLOOR_HONESTY", re.compile(r"\bslide[- ]floor\s+honesty\b", re.IGNORECASE)),
    ("KILL_SHOT", re.compile(r"\bKill[- ]?Shot\b", re.IGNORECASE)),
    ("PROSECUTOR", re.compile(r"\bProsecutor\b", re.IGNORECASE)),
    ("ANTI_LENIENCY", re.compile(r"\bAnti[- ]?Leniency\b", re.IGNORECASE)),
    ("CLEAN7", re.compile(r"\bClean7\b", re.IGNORECASE)),
    ("ADMISSIBLE", re.compile(r"\bAdmissible\b", re.IGNORECASE)),
    ("TRACK_NUM", re.compile(r"\bTrack[1-7]\b", re.IGNORECASE)),
    ("L0_L4_ARCH", re.compile(r"(?:\bL0\s*[-–—]+\s*L[1-4]\b|L0\s*(?:to|到)\s*L[1-4]|\bL[0-4]\s+(?:Raw\s+Read[- ]?Only|Claim[- ]?Bound|Frozen\s+Foundations?)\b)", re.IGNORECASE)),
    ("DYNAMIC_CLAIMS", re.compile(r"(?:\bDynamic\s+Claims?\b|动态声明)", re.IGNORECASE)),
    ("NULL_TAGGED_CLAIMS", re.compile(r"(?:\bNull[- ]?Tagged\s+Claims?\b|\b\d[\d,]*\s+(?:Dynamic\s+|Null[- ]?(?:Tagged\s+)?)?Claims\b)", re.IGNORECASE)),
    ("LEDGER_VERIFIED", re.compile(r"(?:\bLedger[- ]?Verified\b|\bCLAIMS_LEDGER\b|冻结账本)", re.IGNORECASE)),
    ("BRACKET_RESOLVED", re.compile(r"\[[^\]\n]{1,40}\bRESOLVED\b\]")),
    ("CLEAN_COHORT_INTERNAL", re.compile(r"\bClean[- ]?(?:[1-9]\d?)\b")),
    ("WAVE_INTERNAL", re.compile(r"\bWave\s+[1-9]\b", re.IGNORECASE)),
    ("SAP_VERSION_INTERNAL", re.compile(r"\bSAP\s+v\d+(?:\.\d+)?\b", re.IGNORECASE)),
    # v3.3.1: Synced Chinese revision meta-prose firewall with Wenshu v3.5.1
    ("REVISION_META_PROSE", re.compile(
        r"(?:补齐[^\n。；，,]{0,24}列|增补[^\n。；，,]{0,24}列|将图例移至[^\n。；，,]{0,24}避免遮挡|图例移至[^\n。；，,]{0,24}避免遮挡|"
        r"遗留特征|自正文移入|移出主图|排除出主图|移至\s*Extended\s*Data|严禁[^\n。；，,]{0,18}混轴|"
        r"杜绝[^\n。；，,]{0,18}混轴|对角线置灰|严格限制横轴|诚实标明|诚实标为|诚实报告|诚实标示|"
        r"透明披露|透明标注|正式降级|写死|回溯补齐|"
        r"密码学锁定|基于修正洁净表|完整独立全量重算|敏感性审计表|直接动态读取|降级排除|另注上游微态表)"
    )),
]

_FINANCIAL_RECEIPT_CTX_RE = re.compile(
    r"(?:报销|发票|费用|付款|缴费|支付|金额|财务|收费|门诊|住院|人民币|港币|美元|元|HKD|USD|RMB)",
    re.IGNORECASE,
)


def scan_public_jargon_lines(lines: Sequence[str], rel_label: str) -> List[Dict[str, Any]]:
    """Detect internal Gewu/prosecutor governance tokens in public-facing text."""
    hits: List[Dict[str, Any]] = []
    for line_no, line in enumerate(lines, start=1):
        seen_spans: Set[Tuple[int, int]] = set()
        for tag, rx in PUBLIC_JARGON_RULES:
            for m in rx.finditer(line):
                span = (m.start(), m.end())
                if span in seen_spans:
                    continue
                seen_spans.add(span)
                hits.append(
                    {
                        "file": rel_label,
                        "line": line_no,
                        "rule": "PUBLIC_INTERNAL_JARGON_LEAK",
                        "severity": "HIGH",
                        "token_tag": tag,
                        "match": m.group(0),
                    }
                )
        for m in re.finditer(r"收据", line):
            span = (m.start(), m.end())
            if span in seen_spans:
                continue
            win = line[max(0, m.start() - 18) : min(len(line), m.end() + 18)]
            if _FINANCIAL_RECEIPT_CTX_RE.search(win):
                continue
            seen_spans.add(span)
            hits.append(
                {
                    "file": rel_label,
                    "line": line_no,
                    "rule": "PUBLIC_INTERNAL_JARGON_LEAK",
                    "severity": "HIGH",
                    "token_tag": "REVISION_META_PROSE",
                    "match": m.group(0),
                }
            )
    return hits


def _validate_curated_modules_provenance(items: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    defects: List[Dict[str, Any]] = []
    cleaned: List[Dict[str, Any]] = []
    if not isinstance(items, list):
        defects.append(
            {
                "rule": "INVALID_CURATED_MODULE_PROVENANCE",
                "severity": "HIGH",
                "detail": "curated_modules_provenance must be a JSON array",
            }
        )
        return cleaned, defects
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            defects.append(
                {
                    "rule": "INVALID_CURATED_MODULE_PROVENANCE",
                    "severity": "HIGH",
                    "detail": f"curated_modules_provenance[{idx}] must be an object",
                }
            )
            continue
        mname = str(item.get("module_name") or "").strip()
        stype = str(item.get("source_type") or item.get("provenance_type") or "").strip()
        absent = item.get("absent_genes") or []
        reason = str(
            item.get("omission_reason")
            or item.get("absent_genes_reason")
            or item.get("biological_omission_reason")
            or ""
        ).strip()
        if not mname:
            defects.append(
                {
                    "rule": "INVALID_CURATED_MODULE_PROVENANCE",
                    "severity": "HIGH",
                    "detail": f"curated_modules_provenance[{idx}] missing non-empty module_name",
                }
            )
        if stype not in _CURATED_PROVENANCE_TYPES:
            defects.append(
                {
                    "rule": "INVALID_CURATED_MODULE_PROVENANCE",
                    "severity": "HIGH",
                    "detail": f"curated_modules_provenance[{idx}] ('{mname or idx}') invalid source_type '{stype}' (expected one of {sorted(_CURATED_PROVENANCE_TYPES)})",
                }
            )
        if isinstance(absent, list) and len(absent) > 0 and not reason:
            defects.append(
                {
                    "rule": "INVALID_CURATED_MODULE_PROVENANCE",
                    "severity": "HIGH",
                    "detail": f"curated_modules_provenance[{idx}] ('{mname or idx}') lists absent_genes without omission_reason",
                }
            )
        if mname and isinstance(absent, list) and len(absent) > 0:
            if not bool(item.get("eponymous_absence_disclosed")) and str(item.get("status") or "").upper() != "NOT_EVALUABLE":
                import bio_oracles  # lazy local import

                epon = bio_oracles._extract_eponymous_genes(mname)
                if epon:
                    absent_up = {str(g).strip().upper() for g in absent if str(g).strip()}
                    missing_epon = epon & absent_up
                    if len(missing_epon) / float(len(epon)) > 0.50:
                        defects.append(
                            {
                                "rule": "ASSAY_EPONYMOUS_GENE_ABSENT",
                                "severity": "CRITICAL",
                                "detail": (
                                    f"Curated module '{mname}' is missing {len(missing_epon)}/{len(epon)} "
                                    f"eponymous core genes ({sorted(missing_epon)}) in assay panel; must be NOT_EVALUABLE."
                                ),
                            }
                        )
        cleaned.append(dict(item))
    return cleaned, defects


def _parse_iso_utc_ts(val: str) -> Optional[float]:
    s = str(val or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        from datetime import datetime as _dt_cls
        return _dt_cls.fromisoformat(s).timestamp()
    except ValueError:
        return None


def _welch_two_sample_p(g0: Sequence[float], g1: Sequence[float]) -> Optional[float]:
    """Stdlib two-sided normal-approx / Welch t p-value for empirical landmark collapse probe."""
    if len(g0) < 3 or len(g1) < 3:
        return None
    m0 = sum(g0) / float(len(g0))
    m1 = sum(g1) / float(len(g1))
    v0 = sum((x - m0) ** 2 for x in g0) / float(len(g0) - 1)
    v1 = sum((x - m1) ** 2 for x in g1) / float(len(g1) - 1)
    se = math.sqrt(v0 / float(len(g0)) + v1 / float(len(g1)))
    if se <= 0.0:
        return 1.0
    t_abs = abs(m1 - m0) / se
    # Conservative two-sided normal tail (exact t tail is even larger, so p > 0.05 here guarantees t-test p > 0.05)
    return float(math.erfc(t_abs / math.sqrt(2.0)))


def audit_locked_formula_parity(
    project_dir: Path,
    lock_path: Path,
    *,
    discovery_data_path: Optional[Path] = None,
    discovery_script_path: Optional[Path] = None,
    results_dir: Optional[Path] = None,
    target_dir: Optional[Path] = None,
    legacy_archives: Optional[Sequence[Any]] = None,
) -> List[Dict[str, Any]]:
    """Verify locked assay/formula JSON is non-collapsed, matches discovery term/scaling parity, and holds on landmark."""
    defects: List[Dict[str, Any]] = []
    lp = Path(lock_path).resolve()
    proj = Path(project_dir).resolve()
    if not lp.exists():
        return defects
    # Skip lock receipt / verification sidecars (only audit formula/model locks)
    if re.search(r"(?i)(?:receipt|verify)\.json$", lp.name):
        return defects
    try:
        obj = json.loads(lp.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return [
            {
                "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                "severity": "CRITICAL",
                "file": lp.name,
                "detail": f"Cannot parse locked assay/formula JSON '{lp.name}': {exc}",
            }
        ]
    if not isinstance(obj, dict):
        return [
            {
                "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                "severity": "CRITICAL",
                "file": lp.name,
                "detail": f"Locked formula JSON '{lp.name}' must be a JSON object.",
            }
        ]
    # Skip non-model receipt dicts that only store hashes
    if obj.get("schema_version") and "receipt" in str(obj.get("schema_version")).lower():
        return defects

    # v3.3.1: IFN-inducible housekeeping gene (B2M) on IFN/ISG assay guard
    try:
        import bio_oracles as _bo_hkg
        defects.extend(_bo_hkg.audit_ifn_inducible_hkg_on_isg_assay(lp, obj))
    except Exception:
        pass

    # 1. Structural collapse checks
    f_spec = str(obj.get("formula_spec") or obj.get("formula") or "").strip()
    if f_spec:
        if re.match(r"^[A-Za-z0-9_.\s]*~\s*1\s*$", f_spec) or re.match(r"(?i)^(?:na|none|todo|tbd|placeholder)$", f_spec):
            defects.append(
                {
                    "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                    "severity": "CRITICAL",
                    "file": lp.name,
                    "detail": f"Locked formula_spec '{f_spec}' is collapsed (intercept-only or placeholder).",
                }
            )
    weights = obj.get("weights") or obj.get("coefficients") or obj.get("model_weights")
    if isinstance(weights, dict) and weights:
        w_vals: List[float] = []
        for k, v in weights.items():
            try:
                fv = float(v)
                if math.isnan(fv) or math.isinf(fv):
                    defects.append(
                        {
                            "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                            "severity": "CRITICAL",
                            "file": lp.name,
                            "detail": f"Locked weight '{k}' is NaN/Inf.",
                        }
                    )
                else:
                    w_vals.append(fv)
            except (TypeError, ValueError):
                pass
        if w_vals and all(abs(x) <= 1e-12 for x in w_vals):
            defects.append(
                {
                    "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                    "severity": "CRITICAL",
                    "file": lp.name,
                    "detail": "All locked model weights are zero (collapsed formula).",
                }
            )
    terms = obj.get("terms") or obj.get("components") or obj.get("features")
    if isinstance(terms, list) and len(terms) == 0:
        defects.append(
            {
                "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                "severity": "CRITICAL",
                "file": lp.name,
                "detail": "Locked formula declares an empty terms/features list.",
            }
        )

    # 2. Parity against FORMULA_AND_DESIGN_CARD.json or declared discovery_terms / discovery_standardization
    lock_n_terms = len(terms) if isinstance(terms, list) else (len(weights) if isinstance(weights, dict) else obj.get("n_terms"))
    lock_std = str(obj.get("standardization") or obj.get("scaling_cohort") or obj.get("normalization") or "").strip().lower()
    disc_n_terms = obj.get("discovery_n_terms")
    if disc_n_terms is None and isinstance(obj.get("discovery_terms"), list):
        disc_n_terms = len(obj["discovery_terms"])
    disc_std = str(obj.get("discovery_standardization") or obj.get("discovery_scaling_cohort") or "").strip().lower()

    dc_p = proj / "00_governance" / "FORMULA_AND_DESIGN_CARD.json"
    if dc_p.exists() and dc_p.resolve() != lp:
        try:
            dc_obj = json.loads(dc_p.read_text(encoding="utf-8"))
            if isinstance(dc_obj, dict):
                if disc_n_terms is None:
                    dc_terms = dc_obj.get("terms") or dc_obj.get("components") or dc_obj.get("features")
                    if isinstance(dc_terms, list) and dc_terms:
                        disc_n_terms = len(dc_terms)
                if not disc_std:
                    disc_std = str(dc_obj.get("standardization") or dc_obj.get("scaling_cohort") or "").strip().lower()
        except Exception:
            pass

    if discovery_script_path is None and obj.get("discovery_script"):
        cand_sc = Path(str(obj["discovery_script"]))
        if not cand_sc.is_absolute():
            cand_sc = (proj / cand_sc).resolve()
        if cand_sc.exists():
            discovery_script_path = cand_sc
    if discovery_script_path is not None and Path(discovery_script_path).exists():
        sc_txt = Path(discovery_script_path).read_text(encoding="utf-8", errors="replace")
        if not disc_std:
            m_std = re.search(r"(?i)(?:standardization|scaling_cohort)\s*[:=]\s*['\"]([A-Za-z0-9_-]+)['\"]", sc_txt)
            if m_std:
                disc_std = m_std.group(1).strip().lower()
        if disc_n_terms is None:
            m_nt = re.search(r"(?i)(?:n_terms|n_gaps)\s*[:=]\s*(\d+)", sc_txt)
            if m_nt:
                disc_n_terms = int(m_nt.group(1))

    if lock_n_terms is not None and disc_n_terms is not None and int(lock_n_terms) != int(disc_n_terms):
        defects.append(
            {
                "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                "severity": "CRITICAL",
                "file": lp.name,
                "detail": (
                    f"Locked formula term count ({lock_n_terms}) mismatches discovery formula "
                    f"term count ({disc_n_terms}); locked assay does not match discovery specification."
                ),
            }
        )
    if lock_std and disc_std and lock_std != disc_std:
        defects.append(
            {
                "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                "severity": "CRITICAL",
                "file": lp.name,
                "detail": (
                    f"Locked standardization cohort ('{lock_std}') mismatches discovery standardization "
                    f"('{disc_std}'); recalibrate or align locked formula before sealing."
                ),
            }
        )

    # 3. Empirical landmark verification (either recorded landmark_p or live calculation on discovery_data)
    collapse_disclosed = bool(obj.get("exploratory_collapse_disclosed"))
    lm_val = obj.get("landmark_validation") if isinstance(obj.get("landmark_validation"), dict) else {}
    lm_p_raw = obj.get("landmark_p", lm_val.get("landmark_p", lm_val.get("primary_p")))
    if lm_p_raw is not None and not collapse_disclosed:
        try:
            lm_p = float(lm_p_raw)
            if not math.isnan(lm_p) and lm_p > 0.05:
                defects.append(
                    {
                        "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                        "severity": "CRITICAL",
                        "file": lp.name,
                        "landmark_p": lm_p,
                        "detail": (
                            f"Locked formula collapses on its own locked discovery landmark "
                            f"(landmark_p={lm_p:.4g} > 0.05)."
                        ),
                    }
                )
        except (TypeError, ValueError):
            pass

    data_p = discovery_data_path
    if data_p is None and obj.get("discovery_data"):
        cand_d = Path(str(obj["discovery_data"]))
        if not cand_d.is_absolute():
            cand_d = (proj / cand_d).resolve()
        if cand_d.exists():
            data_p = cand_d
    if data_p is not None and Path(data_p).exists() and isinstance(weights, dict) and weights and not collapse_disclosed:
        delim = "\t" if Path(data_p).suffix.lower() in {".tsv", ".txt"} else ","
        try:
            with open(data_p, "r", encoding="utf-8", errors="replace", newline="") as fh:
                rdr = csv.DictReader(fh, delimiter=delim)
                d_fields = list(rdr.fieldnames or [])
                d_rows = list(rdr)
            out_col = next((c for c in d_fields if c.lower() in {"event", "outcome", "status", "label", "y", "os_event", "efs_event"}), None)
            lm_col = next((c for c in d_fields if c.lower() in {"landmark", "timepoint", "visit", "is_landmark"}), None)
            target_lm = str(obj.get("landmark") or "").strip().lower()
            if out_col and all(k in d_fields for k in weights.keys()):
                scores_0: List[float] = []
                scores_1: List[float] = []
                for dr in d_rows:
                    if lm_col and target_lm:
                        if str(dr.get(lm_col) or "").strip().lower() != target_lm:
                            continue
                    try:
                        sc = sum(float(dr[k]) * float(w) for k, w in weights.items())
                        yv = float(dr[out_col])
                    except (TypeError, ValueError, KeyError):
                        continue
                    if yv <= 0.0:
                        scores_0.append(sc)
                    else:
                        scores_1.append(sc)
                emp_p = _welch_two_sample_p(scores_0, scores_1)
                if emp_p is not None and emp_p > 0.05:
                    defects.append(
                        {
                            "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                            "severity": "CRITICAL",
                            "file": lp.name,
                            "landmark_p": round(emp_p, 6),
                            "detail": (
                                f"Live evaluation of locked formula on discovery landmark '{target_lm or 'all'}' "
                                f"(n0={len(scores_0)}, n1={len(scores_1)}) collapses to p={emp_p:.4g} (>0.05)."
                            ),
                        }
                    )
        except OSError:
            pass

    # 4. Nested formula_components parity & discovery landmark check (gewu.assay_lock_model.v1.0)
    f_comps = obj.get("formula_components")
    if isinstance(f_comps, dict) and f_comps and not collapse_disclosed:
        locked_gap_counts: List[Tuple[str, int]] = []
        locked_within_3m = bool(re.search(r"(?i)within[-_ ]?(?:tp[-_ ]?)?(?:3m|timepoint|landmark|cohort)", lock_std))
        ambig_defs: List[str] = []
        for comp_name, comp_val in f_comps.items():
            if isinstance(comp_val, dict):
                cdef = str(comp_val.get("definition") or "")
                cstd = str(comp_val.get("standardization") or "")
            elif isinstance(comp_val, str):
                cdef = comp_val
                cstd = ""
            else:
                continue
            if cdef:
                gaps = re.findall(r"\|[^|]{3,80}\|(?:\s*/\s*\d+)?", cdef)
                if not gaps:
                    gaps = re.findall(r"abs\s*\([^()]{3,80}-\s*[^()]{1,80}\)", cdef)
                if gaps:
                    locked_gap_counts.append((comp_name, len(gaps)))
                if re.search(r"(?i)(?:_or_|/|either\s+)[A-Za-z0-9_]*logit|clr_or_", cdef):
                    ambig_defs.append(f"{comp_name}:{cdef[:80]}")
            if re.search(r"(?i)within[-_ ]?(?:tp[-_ ]?)?(?:3m|timepoint|landmark|cohort)", cstd):
                locked_within_3m = True

        # Cross-check against discovery scripts under target_dir / proj
        scan_code_root = Path(target_dir).resolve() if target_dir is not None else proj
        disc_3gap_found = False
        disc_pooled_found = False
        if scan_code_root.exists():
            skip_dirs = {".git", "__pycache__", ".venv", "tests", "99_archive_superseded", "archive", "backup"}
            for cur_s, dnames, fnames in os.walk(str(scan_code_root)):
                dnames[:] = [
                    d for d in dnames
                    if d not in skip_dirs and not d.lower().startswith("99_archive") and not d.lower().startswith("archive_")
                ]
                for fn in fnames:
                    if not (fn.endswith(".py") or fn.endswith(".R") or fn.endswith(".r")):
                        continue
                    fp_sc = Path(cur_s) / fn
                    if legacy_archives and _is_in_legacy_archives(fp_sc, proj, legacy_archives):
                        continue
                    try:
                        sc_t = fp_sc.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    if re.search(r"abs\s*\([^)]*-\s*[^)]*\)\s*\+\s*abs\s*\([^)]*-\s*[^)]*\)\s*\+\s*abs\s*\([^)]*-\s*[^)]*\)", sc_t):
                        disc_3gap_found = True
                    if re.search(r"\bPooled\d+\b", sc_t):
                        disc_pooled_found = True
                    if disc_3gap_found and disc_pooled_found:
                        break
                if disc_3gap_found and disc_pooled_found:
                    break

        for cname, gcnt in locked_gap_counts:
            if gcnt == 2 and disc_3gap_found:
                defects.append(
                    {
                        "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                        "severity": "CRITICAL",
                        "file": lp.name,
                        "component": cname,
                        "detail": (
                            f"Locked component '{cname}' specifies {gcnt} pairwise gap term(s) while discovery "
                            "pipeline computes 3 pairwise gap terms (formula term-count divergence)."
                        ),
                    }
                )
        if locked_within_3m and disc_pooled_found and not obj.get("standardization_parity_reconciled"):
            defects.append(
                {
                    "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                    "severity": "CRITICAL",
                    "file": lp.name,
                    "detail": (
                        "Locked formula uses Within-timepoint/Within-3m standardization whereas primary discovery "
                        "pipeline uses Pooled standardization without reconciled parity receipt."
                    ),
                }
            )
        if ambig_defs:
            defects.append(
                {
                    "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                    "severity": "CRITICAL",
                    "file": lp.name,
                    "detail": (
                        f"Locked formula leaves transformation unresolved ('or' dual definition: {ambig_defs[0]}); "
                        "prospective assay lock must fix a single deterministic transform."
                    ),
                }
            )

        # Scan sensitivity/landmark TSVs under results_dir (or proj) for collapsed 3m landmark P > 0.05
        scan_res_root = Path(results_dir).resolve() if results_dir is not None else proj
        if scan_res_root.exists() and not lm_val:
            lm_collapse_hits: List[str] = []
            for rfp in sorted(scan_res_root.rglob("*standardization*sens*.tsv")) + sorted(scan_res_root.rglob("*landmark*.tsv")):
                if any(
                    part in {"99_archive_superseded", ".git", "tests"}
                    or part.lower().startswith("99_archive")
                    or part.lower().startswith("archive_")
                    for part in rfp.parts
                ):
                    continue
                try:
                    with open(rfp, "r", encoding="utf-8", errors="replace", newline="") as fh:
                        rdr = csv.DictReader(fh, delimiter="\t")
                        rfields = list(rdr.fieldnames or [])
                        rlow = {c.lower(): c for c in rfields}
                        p_col = next((rlow[k] for k in ("p_firth", "p_value", "p_cox", "pval") if k in rlow), None)
                        if not p_col:
                            continue
                        for dr in rdr:
                            row_blob = " ".join(str(v or "") for v in dr.values()).lower()
                            if ("landmark_3m" in row_blob or "3m_landmark" in row_blob) and (
                                "within" in row_blob or "efs" in row_blob
                            ):
                                try:
                                    pv = float(dr.get(p_col) or "")
                                except ValueError:
                                    continue
                                if not math.isnan(pv) and pv > 0.05:
                                    lm_collapse_hits.append(f"{rfp.name} ({p_col}={pv:.4g})")
                                    break
                except OSError:
                    continue
                if lm_collapse_hits:
                    break
            if lm_collapse_hits:
                defects.append(
                    {
                        "rule": "LOCKED_FORMULA_PARITY_OR_COLLAPSE",
                        "severity": "CRITICAL",
                        "file": lp.name,
                        "detail": (
                            f"Locked 3m landmark specification shows non-significant landmark collapse in discovery "
                            f"sensitivity table ({lm_collapse_hits[0]} > 0.05) with no landmark_validation receipt."
                        ),
                    }
                )
    return defects


def _extract_superseded_ids(items: Any) -> Tuple[List[str], List[Dict[str, Any]]]:
    defects: List[Dict[str, Any]] = []
    ids: List[str] = []
    if not isinstance(items, list):
        defects.append(
            {
                "rule": "INVALID_SUPERSEDED_IDENTIFIERS",
                "severity": "HIGH",
                "detail": "superseded_identifiers must be a JSON array",
            }
        )
        return ids, defects
    for idx, item in enumerate(items, start=1):
        if isinstance(item, str):
            val = item.strip()
        elif isinstance(item, dict):
            val = str(item.get("old_id") or item.get("identifier") or item.get("superseded_id") or "").strip()
        else:
            val = ""
        if not val:
            defects.append(
                {
                    "rule": "INVALID_SUPERSEDED_IDENTIFIERS",
                    "severity": "HIGH",
                    "detail": f"superseded_identifiers[{idx}] missing non-empty identifier",
                }
            )
            continue
        ids.append(val)
    return ids, defects


def _validate_domain_knowledge_context(obj: Any) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    defects: List[Dict[str, Any]] = []
    if not isinstance(obj, dict):
        defects.append(
            {
                "rule": "INVALID_DOMAIN_KNOWLEDGE_CONTEXT",
                "severity": "HIGH",
                "detail": "domain_knowledge_context must be a JSON object",
            }
        )
        return None, defects

    required_lists = (
        "domains_covered",
        "open_problems",
        "prior_insights",
        "falsified_priors",
        "verified_dois",
    )
    for key in required_lists:
        if key not in obj or not isinstance(obj.get(key), list):
            defects.append(
                {
                    "rule": "INVALID_DOMAIN_KNOWLEDGE_CONTEXT",
                    "severity": "HIGH",
                    "detail": f"domain_knowledge_context missing required list '{key}'",
                }
            )
    kb_sha = str(obj.get("kb_sha256") or "").strip().lower()
    if not kb_sha or not re.fullmatch(r"[0-9a-f]{64}", kb_sha):
        defects.append(
            {
                "rule": "INVALID_DOMAIN_KNOWLEDGE_CONTEXT",
                "severity": "HIGH",
                "detail": "domain_knowledge_context missing valid 64-hex kb_sha256",
            }
        )
    elif canonical_payload_sha256(obj, "kb_sha256") != kb_sha:
        defects.append(
            {
                "rule": "DOMAIN_KB_CONTEXT_SHA256_MISMATCH",
                "severity": "HIGH",
                "detail": "domain_knowledge_context failed canonical kb_sha256 verification",
            }
        )

    serialized_lines = json.dumps(obj, indent=2, ensure_ascii=False).splitlines()
    for jh in scan_public_jargon_lines(serialized_lines, "domain_knowledge_context"):
        defects.append(
            {
                "rule": "PUBLIC_INTERNAL_JARGON_LEAK",
                "severity": "HIGH",
                "file": "domain_knowledge_context",
                "line": jh["line"],
                "detail": f"Internal audit token '{jh['match']}' ({jh['token_tag']}) leaked into domain_knowledge_context",
            }
        )
    return dict(obj), defects


_NAMED_STAT_RE = re.compile(
    r"\b(?P<metric>perm_?p|mwu_?p|exact_?p|wilcox_?p|cox_?p|p_?val(?:ue)?|BH[- ]?FDR|FDR|padj|p_?adj|adj_?p|q[-_ ]?val(?:ue)?|"
    r"AUROC|ROC[- ]?AUC|AUC|AUPRC|HR|hazard\s+ratio|OR|odds\s+ratio|RR|Spearman(?:\s*(?:rho|r|ρ))?|Pearson\s*r|rho|"
    r"Hedges['’]?\s*g|NES)\b\s*(?P<op>=|:|<|>|<=|>=|≤|≥|≈|~)?\s*(?P<num>[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?%?)",
    re.IGNORECASE,
)
_SINGLE_STAT_RE = re.compile(
    r"(?:^|[\s(;,])(?P<metric>p|q|r|ρ)\s*(?P<op>=|:|<|>|<=|>=|≤|≥|≈)\s*(?P<num>[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)",
    re.IGNORECASE,
)
_CI_STAT_RE = re.compile(
    r"\b95%\s*CI\s*[:(\[]?\s*(?P<n1>[+-]?[0-9]+(?:\.[0-9]+)?)\s*(?:[-–,]|\bto\b)\s*(?P<n2>[+-]?[0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
_STAT_CUTOFF_CTX_RE = re.compile(
    r"\b(?:threshold|cutoff|alpha|criterion|defined\s+as|significant\s+at|significance\s+level|nominal|level|below|filter)\b|[α]|阈值|界值",
    re.IGNORECASE,
)
_STAT_REF_LINE_RE = re.compile(
    r"\b(?:reference|null\s+line|chance|random|baseline|diagonal|no\s+effect|dashed)\b",
    re.IGNORECASE,
)
_CITED_LIT_CTX_RE = re.compile(
    r"(?:\[@|\\cite\{|et\s+al\.?,?\s*\(?(?:19|20)\d{2}|PMID\s*[:#]?\s*\d+|doi\s*:)",
    re.IGNORECASE,
)


def _collect_verified_claim_floats(claims: Sequence[Dict[str, Any]], extra_vals: Sequence[float] = ()) -> List[float]:
    vals: List[float] = []
    for c in claims:
        if not isinstance(c, dict):
            continue
        for k in ("value", "expected_value", "exact_p", "adj_p", "ci_low", "ci_high"):
            raw = c.get(k)
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                vals.append(float(raw))
            elif isinstance(raw, str):
                try:
                    vals.append(float(raw))
                except ValueError:
                    pass
    for ev in extra_vals:
        vals.append(float(ev))
    return vals


def _num_matches_verified(raw_num: str, verified_floats: Sequence[float]) -> bool:
    s = raw_num.strip()
    is_pct = s.endswith("%")
    if is_pct:
        s = s[:-1].strip()
    try:
        val = float(s)
    except ValueError:
        return False
    if "." in s and "e" not in s.lower():
        dec = len(s.split(".", 1)[1])
        tol = max(1e-7, 0.5 * (10.0 ** (-dec)) + 1e-9)
    elif "e" in s.lower():
        tol = max(abs(val) * 0.05, 1e-9)
    else:
        tol = 1e-6
    for vf in verified_floats:
        if abs(val - vf) <= tol:
            return True
        if is_pct and abs((val / 100.0) - vf) <= (tol / 100.0 + 1e-7):
            return True
    return False


def scan_unbound_raw_statistics(
    blocks: Sequence[Tuple[str, str, bool]],
    claims: Sequence[Dict[str, Any]],
    extra_bound_values: Sequence[float] = (),
) -> List[Dict[str, Any]]:
    """Detect raw statistical claims lacking {{CLAIM:ID}} in templates or verified ledger match in compiled artifacts."""
    verified_floats = _collect_verified_claim_floats(claims, extra_bound_values)
    defects: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, int, str]] = set()

    for label, text, is_template in blocks:
        if not text:
            continue
        lines = text.splitlines()
        for line_no, line in enumerate(lines, start=1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if "{{CLAIM:" in line and is_template:
                # Only skip matches immediately tied to {{CLAIM:...}} on that subspan
                pass
            if _CITED_LIT_CTX_RE.search(line):
                continue

            matches: List[Tuple[int, int, str, str, List[str]]] = []
            for m in _NAMED_STAT_RE.finditer(line):
                matches.append((m.start(), m.end(), m.group("metric"), m.group("op") or "", [m.group("num")]))
            for m in _SINGLE_STAT_RE.finditer(line):
                # Avoid double-reporting spans already covered by _NAMED_STAT_RE
                if any(ms <= m.start() and m.end() <= me for ms, me, _, _, _ in matches):
                    continue
                matches.append((m.start(), m.end(), m.group("metric"), m.group("op") or "", [m.group("num")]))
            for m in _CI_STAT_RE.finditer(line):
                matches.append((m.start(), m.end(), "95% CI", "", [m.group("n1"), m.group("n2")]))

            for st_pos, end_pos, metric_nm, op_str, num_strs in matches:
                win = line[max(0, st_pos - 60) : min(len(line), end_pos + 60)]
                if _CITED_LIT_CTX_RE.search(win):
                    continue
                if "{{CLAIM:" in line[max(0, st_pos - 20) : min(len(line), end_pos + 32)]:
                    continue

                # Exempt methodological threshold definitions (e.g., FDR < 0.05)
                if len(num_strs) == 1:
                    raw_n = num_strs[0].rstrip("%")
                    try:
                        nv = float(raw_n)
                    except ValueError:
                        nv = None
                    if nv is not None:
                        if op_str in {"<", "<=", ">", ">=", "≤", "≥"} and (
                            nv in {0.05, 0.1, 0.25} or (_STAT_CUTOFF_CTX_RE.search(win) and nv in {0.01, 0.001, 0.0001, 0.05, 0.1, 0.25})
                        ):
                            continue
                        if _STAT_CUTOFF_CTX_RE.search(win) and nv in {0.05, 0.1, 0.25, 0.01}:
                            continue
                        # Exempt chance/reference baselines (HR = 1.0, AUC = 0.5, r = 0)
                        m_low = metric_nm.lower().strip()
                        if (
                            (m_low in {"hr", "hazard ratio", "or", "odds ratio", "rr"} and abs(nv - 1.0) <= 1e-9)
                            or (m_low in {"auc", "auroc", "roc-auc", "roc auc", "auprc"} and abs(nv - 0.5) <= 1e-9)
                            or (m_low in {"r", "rho", "ρ", "pearson r", "spearman r", "spearman rho", "spearman ρ", "nes", "hedges' g", "hedges g"} and abs(nv) <= 1e-9)
                            or (_STAT_REF_LINE_RE.search(win) and nv in {0.0, 0.5, 1.0})
                        ):
                            continue

                if is_template:
                    key = (label, line_no, metric_nm)
                    if key not in seen:
                        seen.add(key)
                        defects.append(
                            {
                                "rule": "UNBOUND_RAW_STATISTIC",
                                "severity": "CRITICAL",
                                "file": label,
                                "line": line_no,
                                "detail": f"Uncompiled template uses hardcoded {metric_nm}={','.join(num_strs)} instead of {{{{CLAIM:ID}}}}",
                            }
                        )
                else:
                    if not all(_num_matches_verified(ns, verified_floats) for ns in num_strs):
                        key = (label, line_no, metric_nm)
                        if key not in seen:
                            seen.add(key)
                            defects.append(
                                {
                                    "rule": "UNBOUND_RAW_STATISTIC",
                                    "severity": "CRITICAL",
                                    "file": label,
                                    "line": line_no,
                                    "detail": f"Empirical statistic {metric_nm} {op_str} {','.join(num_strs)} does not match any verified claim in evidence_bundle.json",
                                }
                            )
    return defects


def _extract_claim_handles_from_canvas(c_obj: Dict[str, Any]) -> Tuple[Set[str], List[Dict[str, Any]], List[float]]:
    cids: Set[str] = set()
    handles_out: List[Dict[str, Any]] = []
    bound_vals: List[float] = []
    raw_lists: List[Any] = [c_obj.get("claim_handles")]
    for ax in c_obj.get("axes_geometries") or []:
        if isinstance(ax, dict):
            raw_lists.append(ax.get("claim_handles"))
    for lst in raw_lists:
        if not isinstance(lst, list):
            continue
        for item in lst:
            if isinstance(item, str) and item.strip():
                cids.add(item.strip())
                handles_out.append({"claim_id": item.strip()})
            elif isinstance(item, dict):
                cid = str(item.get("claim_id") or "").strip()
                if cid:
                    cids.add(cid)
                    handles_out.append(item)
                for vk in ("value", "p_value"):
                    val = item.get(vk)
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        bound_vals.append(float(val))
    return cids, handles_out, bound_vals


def _extract_claim_ids_from_titles(obj: Any) -> Set[str]:
    out: Set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in {"claim_ids", "claims_used"} and isinstance(v, list):
                out.update(str(x).strip() for x in v if str(x).strip())
            elif k == "claim_id" and isinstance(v, str) and v.strip():
                out.add(v.strip())
            else:
                out.update(_extract_claim_ids_from_titles(v))
    elif isinstance(obj, list):
        for el in obj:
            out.update(_extract_claim_ids_from_titles(el))
    return out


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
        unfrozen = rep.get("unfrozen_active_scripts") or []
        if unfrozen:
            return False, manifest_sha, f"Frozen manifest provenance incomplete (unfrozen_active_scripts={len(unfrozen)}: {unfrozen[:5]})"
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


def validate_defect_tickets(ticket_path: Path) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Validate Contract E (`suite.defect_ticket.v1.1`) JSON bundle and blocking status."""
    defects: List[Dict[str, Any]] = []
    if not ticket_path.exists():
        defects.append({"rule": "DEFECT_TICKETS_MISSING", "detail": str(ticket_path.name)})
        return None, defects, ""
    raw_text = ticket_path.read_text(encoding="utf-8", errors="replace")
    try:
        obj = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        defects.append({"rule": "INVALID_DEFECT_TICKET_JSON", "detail": str(exc)})
        return None, defects, raw_text
    if not isinstance(obj, dict):
        defects.append({"rule": "INVALID_DEFECT_TICKET_SCHEMA", "detail": "Defect tickets payload must be a JSON object"})
        return None, defects, raw_text

    if obj.get("schema_version") != DEFECT_TICKET_SCHEMA:
        defects.append(
            {
                "rule": "INVALID_DEFECT_TICKET_SCHEMA",
                "detail": f"Expected '{DEFECT_TICKET_SCHEMA}', got '{obj.get('schema_version')}'",
            }
        )

    recorded_sha = str(obj.get("ticket_bundle_sha256") or "").strip().lower()
    computed_sha = canonical_payload_sha256(obj, "ticket_bundle_sha256")
    if not recorded_sha or recorded_sha != computed_sha:
        defects.append(
            {
                "rule": "DEFECT_TICKET_SHA256_MISMATCH",
                "detail": f"ticket_bundle_sha256 '{recorded_sha}' != computed '{computed_sha}'",
            }
        )

    tickets = obj.get("tickets")
    if not isinstance(tickets, list):
        defects.append({"rule": "INVALID_DEFECT_TICKET_SCHEMA", "detail": "'tickets' must be a JSON array"})
        return obj, defects, raw_text

    for idx, t in enumerate(tickets, start=1):
        if not isinstance(t, dict):
            defects.append({"rule": "INVALID_DEFECT_TICKET_ITEM", "detail": f"Ticket #{idx} must be a JSON object"})
            continue
        tid = str(t.get("ticket_id") or f"#{idx}")
        sp = str(t.get("source_pillar") or "").strip()
        tp = str(t.get("target_pillar") or "").strip()
        sev = str(t.get("severity") or "").strip()
        cat = str(t.get("category") or "").strip()
        st = str(t.get("status") or "").strip()
        ev_p = str(t.get("evidence_path") or "").strip()
        if sp not in _TICKET_SOURCE_PILLARS:
            defects.append({"rule": "INVALID_DEFECT_TICKET_ITEM", "detail": f"{tid}: invalid source_pillar '{sp}'"})
        if tp not in _TICKET_TARGET_PILLARS:
            defects.append({"rule": "INVALID_DEFECT_TICKET_ITEM", "detail": f"{tid}: invalid target_pillar '{tp}'"})
        if sev not in _TICKET_SEVERITIES:
            defects.append({"rule": "INVALID_DEFECT_TICKET_ITEM", "detail": f"{tid}: invalid severity '{sev}'"})
        if cat not in _TICKET_CATEGORIES:
            defects.append({"rule": "INVALID_DEFECT_TICKET_ITEM", "detail": f"{tid}: invalid category '{cat}'"})
        if st not in _TICKET_STATUSES:
            defects.append({"rule": "INVALID_DEFECT_TICKET_ITEM", "detail": f"{tid}: invalid status '{st}'"})
        if not ev_p:
            defects.append({"rule": "INVALID_DEFECT_TICKET_ITEM", "detail": f"{tid}: missing evidence_path"})
        if "rebuttal_spec" in t and t["rebuttal_spec"] is not None and not isinstance(t["rebuttal_spec"], dict):
            defects.append(
                {
                    "rule": "INVALID_DEFECT_TICKET_ITEM",
                    "severity": "CRITICAL",
                    "detail": f"{tid}: 'rebuttal_spec' must be a JSON object",
                }
            )
        if not isinstance(t.get("blocking"), bool):
            defects.append({"rule": "INVALID_DEFECT_TICKET_ITEM", "detail": f"{tid}: 'blocking' must be boolean"})
        elif t["blocking"] is True and st == "OPEN":
            defects.append(
                {
                    "rule": "BLOCKING_DEFECT_TICKET_OPEN",
                    "detail": f"Blocking defect ticket '{tid}' ({cat}, {sev}) is still OPEN",
                }
            )

    return obj, defects, raw_text


def _parse_recompute_report(
    report_path: Path, proj: Path
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    if not report_path.exists():
        raise FileNotFoundError(f"Recompute report missing: {report_path}")
    rr = json.loads(report_path.read_text(encoding="utf-8"))
    if not isinstance(rr, dict):
        raise ValueError("--recompute-report must contain a JSON object")

    recompute_block: Optional[Dict[str, Any]] = None
    if isinstance(rr.get("recompute_verification"), dict):
        rv = rr["recompute_verification"]
        recompute_block = {
            "dual_impl_verified": bool(rv.get("dual_impl_verified")),
            "clean_room_runner": str(rv.get("clean_room_runner") or "pure-stdlib-python"),
            "max_rel_diff": rv.get("max_rel_diff"),
            "n_claims_recomputed": int(rv["n_claims_recomputed"]) if "n_claims_recomputed" in rv else 1,
        }
    else:
        diffs = [
            float(rr[k])
            for k in ("max_rel_diff", "rel_diff", "cross_lang_rel_diff")
            if rr.get(k) is not None
        ]
        max_diff = round(max(diffs), 8) if diffs else None
        has_dual = bool(
            rr["dual_impl_verified"]
            if "dual_impl_verified" in rr
            else (
                rr.get("status") == "RECOMPUTE-VERIFIED"
                and (rr.get("cross_lang_r_effect") is not None or rr.get("reported_effect") is not None)
            )
        )
        runner = str(
            rr.get("clean_room_runner")
            or ("cross-language-py-vs-r" if rr.get("cross_lang_r_effect") is not None else "pure-stdlib-python")
        )
        recompute_block = {
            "dual_impl_verified": has_dual,
            "clean_room_runner": runner,
            "max_rel_diff": max_diff,
            "n_claims_recomputed": int(rr["n_claims_recomputed"]) if "n_claims_recomputed" in rr else 1,
        }

    multiverse_block: Optional[Dict[str, Any]] = None
    if isinstance(rr.get("multiverse_robustness"), dict):
        mr = rr["multiverse_robustness"]
        multiverse_block = {
            "n_specs_tested": int(mr["n_specs_tested"]) if "n_specs_tested" in mr else 0,
            "sign_flip_rate": float(mr["sign_flip_rate"]) if "sign_flip_rate" in mr else 0.0,
            "sensitivity_summary_path": str(mr.get("sensitivity_summary_path") or _rel_label(report_path, proj)),
        }
    else:
        mv = rr.get("multiverse") if isinstance(rr.get("multiverse"), dict) else rr
        if isinstance(mv, dict) and ("n_specs_tested" in mv or "sign_flip_rate" in mv):
            multiverse_block = {
                "n_specs_tested": int(mv["n_specs_tested"]) if "n_specs_tested" in mv else 0,
                "sign_flip_rate": float(mv["sign_flip_rate"]) if "sign_flip_rate" in mv else 0.0,
                "sensitivity_summary_path": str(mv.get("sensitivity_summary_path") or _rel_label(report_path, proj)),
            }

    return recompute_block, multiverse_block


def _parse_timestamp_anchor(anchor_raw: str) -> Dict[str, Any]:
    raw = anchor_raw.strip()
    p = Path(raw)
    if (raw.startswith("{") and raw.endswith("}")) or (p.exists() and p.is_file()):
        obj = json.loads(p.read_text(encoding="utf-8")) if (p.exists() and p.is_file()) else json.loads(raw)
        if isinstance(obj, dict):
            return {
                "method": str(obj.get("method") or "local_sha256_only"),
                "uri_or_hash": str(obj.get("uri_or_hash") or ""),
                "anchored_at_utc": str(obj.get("anchored_at_utc") or _utc_now_iso()),
            }
    if raw.startswith(("http://", "https://")):
        method = "osf_preregistration" if "osf.io" in raw.lower() else "external_url"
        uri_or_hash = raw
    elif ":" in raw and not raw.startswith("/"):
        prefix, rest = raw.split(":", 1)
        method = prefix.strip() or "local_sha256_only"
        uri_or_hash = rest.strip() or raw
    else:
        method = "local_sha256_only"
        uri_or_hash = raw
    return {
        "method": method,
        "uri_or_hash": uri_or_hash,
        "anchored_at_utc": _utc_now_iso(),
    }


def _export_ro_crate(
    ro_crate_out: str,
    *,
    proj: Path,
    bundle_path: Path,
    bundle_payload: Dict[str, Any],
    ledger_path: Path,
    frozen_path: Path,
    verdict_certs: Sequence[Dict[str, Any]],
    sha256_file: Callable[[Path], str],
    version: str,
) -> Tuple[Path, bool]:
    """Emit RO-Crate 1.1 / W3C PROV-O metadata JSON-LD (Contract F)."""
    raw_target = Path(ro_crate_out).resolve()
    crate_meta_p = raw_target if raw_target.suffix.lower() == ".json" else (raw_target / "ro-crate-metadata.json")
    crate_meta_p.parent.mkdir(parents=True, exist_ok=True)

    now_iso = str(bundle_payload.get("created_at_utc") or _utc_now_iso())
    schema_ver = str(bundle_payload.get("schema_version") or SCHEMA_VERSION)
    bundle_rel = _rel_label(bundle_path, proj)
    ledger_rel = _rel_label(ledger_path, proj)

    has_parts: List[Dict[str, str]] = []
    file_nodes: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    input_refs: List[Dict[str, str]] = []
    result_refs: List[Dict[str, str]] = []

    def _add_file_node(
        rel_id: str,
        *,
        encoding_fmt: str,
        sha256_val: str,
        extra: Optional[Dict[str, Any]] = None,
        is_input: bool = False,
        is_result: bool = False,
    ) -> None:
        if not rel_id or rel_id in seen_ids:
            return
        seen_ids.add(rel_id)
        has_parts.append({"@id": rel_id})
        node: Dict[str, Any] = {
            "@id": rel_id,
            "@type": "File",
            "name": Path(rel_id).name,
            "encodingFormat": encoding_fmt,
            "sha256": sha256_val,
        }
        if extra:
            node.update(extra)
        file_nodes.append(node)
        if is_input:
            input_refs.append({"@id": rel_id})
        if is_result:
            result_refs.append({"@id": rel_id})

    if frozen_path.exists():
        frz_rel = _rel_label(frozen_path, proj)
        _add_file_node(
            frz_rel,
            encoding_fmt="text/tab-separated-values",
            sha256_val=str(bundle_payload.get("frozen_manifest_sha256") or sha256_file(frozen_path)),
            extra={"description": "L0/L1 immutable input snapshot"},
            is_input=True,
        )

    _add_file_node(
        ledger_rel,
        encoding_fmt="text/tab-separated-values",
        sha256_val=str(bundle_payload.get("claims_ledger_sha256") or sha256_file(ledger_path)),
        extra={"prov:wasGeneratedBy": {"@id": "#gewu-export-action"}},
        is_input=True,
    )

    _add_file_node(
        bundle_rel,
        encoding_fmt="application/json",
        sha256_val=sha256_file(bundle_path),
        extra={
            "conformsTo": {"@id": f"https://gewu-os.org/schemas/{schema_ver}"},
            "prov:wasGeneratedBy": {"@id": "#gewu-export-action"},
        },
        is_result=True,
    )

    for vc in verdict_certs:
        kind = str(vc.get("kind") or "")
        vc_rel = str(vc.get("path") or "").strip()
        if not vc_rel:
            continue
        vc_disk = _resolve_under_root(vc_rel, proj)
        if kind == DANQING_CERT_SCHEMA:
            cert_sha = str(vc.get("certificate_sha256") or (sha256_file(vc_disk) if vc_disk.exists() else ""))
            _add_file_node(
                vc_rel,
                encoding_fmt="application/json",
                sha256_val=cert_sha,
                extra={"conformsTo": {"@id": f"https://danqing-os.org/schemas/{DANQING_CERT_SCHEMA}"}},
                is_input=True,
            )
        elif vc_disk.exists():
            _add_file_node(
                vc_rel,
                encoding_fmt="text/markdown",
                sha256_val=str(vc.get("sha256") or sha256_file(vc_disk)),
                is_input=True,
            )

    for fa in bundle_payload.get("figure_assets") or []:
        if not isinstance(fa, dict):
            continue
        fa_rel = str(fa.get("path") or "").strip()
        if fa_rel:
            fa_disk = _resolve_under_root(fa_rel, proj)
            if fa_disk.exists():
                enc = "application/pdf" if fa_disk.suffix.lower() == ".pdf" else "application/octet-stream"
                _add_file_node(
                    fa_rel,
                    encoding_fmt=enc,
                    sha256_val=str(fa.get("sha256") or sha256_file(fa_disk)),
                    is_input=True,
                )

    for wm_path in sorted(proj.rglob("*.wenshu_manifest.json")):
        if not wm_path.is_file():
            continue
        wm_rel = _rel_label(wm_path, proj)
        _add_file_node(
            wm_rel,
            encoding_fmt="application/json",
            sha256_val=sha256_file(wm_path),
            extra={
                "conformsTo": {"@id": f"https://wenshu-os.org/schemas/{WENSHU_MANIFEST_SCHEMA}"},
                "prov:wasDerivedFrom": {"@id": bundle_rel},
            },
            is_result=True,
        )

    graph: List[Dict[str, Any]] = [
        {
            "@id": "ro-crate-metadata.json",
            "@type": "CreativeWork",
            "conformsTo": {"@id": "https://w3id.org/ro/crate/1.1"},
            "about": {"@id": "./"},
        },
        {
            "@id": "./",
            "@type": "Dataset",
            "name": str(bundle_payload.get("project_id") or proj.name),
            "license": "MIT",
            "datePublished": now_iso,
            "hasPart": has_parts,
        },
        {
            "@id": "#software-gewu",
            "@type": "SoftwareApplication",
            "name": "gewu",
            "softwareVersion": version,
            "url": "https://github.com/gewu-os/gewu",
        },
        {
            "@id": "#gewu-export-action",
            "@type": "CreateAction",
            "name": "Gewu Empirical Evidence Pack Export",
            "instrument": {"@id": "#software-gewu"},
            "object": input_refs,
            "result": result_refs,
            "startTime": now_iso,
            "endTime": now_iso,
        },
    ]
    graph.extend(file_nodes)

    crate_doc = {
        "@context": ROCRATE_CONTEXT,
        "@graph": graph,
    }
    crate_meta_p.write_text(json.dumps(crate_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    rocrate_validated = False
    if _HAS_ROCRATE and ROCrate is not None:
        try:
            _crate = ROCrate(str(crate_meta_p.parent))
            rocrate_validated = _crate is not None
        except Exception:
            rocrate_validated = False

    return crate_meta_p, rocrate_validated


# ---------------------------------------------------------------------------
# v3.3.0: Active-Scope Resolution, Strict Monotonic DAG & Parity Audit
# ---------------------------------------------------------------------------

def _load_active_scope_config(
    scope_arg: Optional[str],
    bundle: Optional[Dict[str, Any]],
    root: Path,
) -> Dict[str, Any]:
    """Load optional active_scope + immutable_legacy_archives from CLI JSON or bundle."""
    out: Dict[str, Any] = {"active_scope": {}, "immutable_legacy_archives": []}
    if isinstance(bundle, dict):
        if isinstance(bundle.get("active_scope"), dict):
            out["active_scope"] = dict(bundle["active_scope"])
        if isinstance(bundle.get("immutable_legacy_archives"), list):
            out["immutable_legacy_archives"] = list(bundle["immutable_legacy_archives"])
    if scope_arg:
        sp = Path(scope_arg)
        if not sp.is_absolute():
            sp = (root / sp).resolve()
        if sp.is_file():
            try:
                raw = json.loads(sp.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    if isinstance(raw.get("active_scope"), dict):
                        out["active_scope"].update(raw["active_scope"])
                    if isinstance(raw.get("immutable_legacy_archives"), list):
                        out["immutable_legacy_archives"] = list(raw["immutable_legacy_archives"])
            except Exception:
                pass
    return out


def _is_in_legacy_archives(p: Path, root: Path, legacy_entries: Sequence[Any]) -> bool:
    if not legacy_entries:
        return False
    rp = p.resolve()
    for ent in legacy_entries:
        raw_p = ent.get("path") if isinstance(ent, dict) else ent
        if not raw_p:
            continue
        lp = Path(str(raw_p))
        if not lp.is_absolute():
            lp = (root / lp).resolve()
        else:
            lp = lp.resolve()
        if rp == lp:
            return True
        try:
            rp.relative_to(lp)
            return True
        except ValueError:
            continue
    return False


def _path_is_within_or_equal(child: Path, parent: Path) -> bool:
    c = child.resolve()
    p = parent.resolve()
    if c == p:
        return True
    try:
        c.relative_to(p)
        return True
    except ValueError:
        return False


def load_and_validate_active_scope_for_audit(
    scope_arg: Optional[str],
    root: Path,
    *,
    bundle: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Load active_scope_config and validate immutable_legacy_archives (overlap, SHA-256, mtime anti-cheat)."""
    root_r = Path(root).resolve()
    out: Dict[str, Any] = {
        "configured": False,
        "active_scope": {},
        "immutable_legacy_archives": [],
        "verified_legacy_archives": [],
        "archive_cutoff_utc": "",
    }
    findings: List[Dict[str, Any]] = []

    if isinstance(bundle, dict):
        if isinstance(bundle.get("active_scope"), dict):
            out["active_scope"] = dict(bundle["active_scope"])
            out["configured"] = True
        if isinstance(bundle.get("immutable_legacy_archives"), list):
            out["immutable_legacy_archives"] = list(bundle["immutable_legacy_archives"])
            out["configured"] = True
        if bundle.get("archive_cutoff_utc"):
            out["archive_cutoff_utc"] = str(bundle["archive_cutoff_utc"])

    if scope_arg:
        sp = Path(scope_arg)
        if not sp.is_absolute():
            sp = (root_r / sp).resolve()
        else:
            sp = sp.resolve()
        if not sp.is_file():
            findings.append(
                {
                    "rule": "INVALID_ACTIVE_SCOPE_CONFIG",
                    "severity": "CRITICAL",
                    "file": str(scope_arg),
                    "line": 1,
                    "detail": f"Active scope config not found: {scope_arg}",
                }
            )
            return out, findings
        try:
            raw = json.loads(sp.read_text(encoding="utf-8"))
        except Exception as exc:
            findings.append(
                {
                    "rule": "INVALID_ACTIVE_SCOPE_CONFIG",
                    "severity": "CRITICAL",
                    "file": sp.name,
                    "line": 1,
                    "detail": f"Invalid JSON in active scope config '{sp.name}': {exc}",
                }
            )
            return out, findings
        if isinstance(raw, dict):
            if isinstance(raw.get("active_scope"), dict):
                out["active_scope"].update(raw["active_scope"])
            if isinstance(raw.get("immutable_legacy_archives"), list):
                out["immutable_legacy_archives"] = list(raw["immutable_legacy_archives"])
            if raw.get("archive_cutoff_utc"):
                out["archive_cutoff_utc"] = str(raw["archive_cutoff_utc"])
            out["configured"] = True

    if not out["configured"]:
        return out, findings

    act = out["active_scope"]
    active_paths: List[Path] = []
    for k in ("code_dirs", "results_dirs"):
        for item in (act.get(k) or []):
            if item:
                active_paths.append(_resolve_under_root(str(item), root_r))
    for k in (
        "figures_dir",
        "notes_dir",
        "scripts_dir",
        "derived_tables_dir",
        "frozen_manifest",
        "assay_lock",
        "claims_ledger",
        "evidence_bundle",
    ):
        if act.get(k):
            active_paths.append(_resolve_under_root(str(act[k]), root_r))

    cutoff_ts: Optional[float] = None
    if out.get("archive_cutoff_utc"):
        try:
            cutoff_ts = _dt.datetime.fromisoformat(str(out["archive_cutoff_utc"]).replace("Z", "+00:00")).timestamp()
        except Exception:
            cutoff_ts = None

    def _sha256_local(fp: Path) -> str:
        h = hashlib.sha256()
        with open(fp, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    verified_entries: List[Any] = []
    for ent in out["immutable_legacy_archives"]:
        if isinstance(ent, dict):
            raw_p = str(ent.get("path") or "").strip()
            exp_sha = str(ent.get("sha256") or "").strip().lower()
        else:
            raw_p = str(ent or "").strip()
            exp_sha = ""
        if not raw_p:
            continue
        lp = _resolve_under_root(raw_p, root_r)
        entry_ok = True

        for ap in active_paths:
            if _path_is_within_or_equal(ap, lp) or _path_is_within_or_equal(lp, ap):
                entry_ok = False
                findings.append(
                    {
                        "rule": "ACTIVE_FILE_SMUGGLED_INTO_LEGACY_ARCHIVE",
                        "severity": "CRITICAL",
                        "file": raw_p,
                        "line": 1,
                        "detail": (
                            f"Active-scope path '{_rel_label(ap, root_r)}' overlaps immutable_legacy_archives "
                            f"entry '{raw_p}'; refusing audit exemption."
                        ),
                    }
                )
                break

        if exp_sha and lp.is_file():
            act_sha = _sha256_local(lp).lower()
            if act_sha != exp_sha:
                entry_ok = False
                findings.append(
                    {
                        "rule": "LEGACY_ARCHIVE_TAMPERED",
                        "severity": "CRITICAL",
                        "file": raw_p,
                        "line": 1,
                        "detail": (
                            f"Immutable legacy archive '{raw_p}' SHA-256 ({act_sha[:12]}..) "
                            f"diverges from declared baseline ({exp_sha[:12]}..)."
                        ),
                    }
                )

        if cutoff_ts is not None and lp.exists():
            check_files = [lp] if lp.is_file() else [f for f in lp.rglob("*") if f.is_file()][:200]
            for cf in check_files:
                if cf.stat().st_mtime > cutoff_ts + 5.0:
                    entry_ok = False
                    findings.append(
                        {
                            "rule": "ACTIVE_FILE_SMUGGLED_INTO_LEGACY_ARCHIVE",
                            "severity": "CRITICAL",
                            "file": _rel_label(cf, root_r),
                            "line": 1,
                            "detail": (
                                f"File '{_rel_label(cf, root_r)}' inside immutable_legacy_archives was modified "
                                "after archive_cutoff_utc (suspected post-hoc smuggling)."
                            ),
                        }
                    )
                    break

        if entry_ok:
            verified_entries.append(ent)

    out["verified_legacy_archives"] = verified_entries
    return out, findings


def audit_parity_tables(
    root: Path,
    *,
    manifest_path: Optional[Path] = None,
    active_scope: Optional[Dict[str, Any]] = None,
    sha256_file_fn: Optional[Callable[[Path], str]] = None,
) -> List[Dict[str, Any]]:
    """Verify all *_PARITY.tsv files referenced by manifest/00_governance have intact local SHA-256 assertions."""
    defects: List[Dict[str, Any]] = []
    if sha256_file_fn is None:
        def _default_sha(fp: Path) -> str:
            h = hashlib.sha256()
            with open(fp, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            return h.hexdigest()
        sha256_file_fn = _default_sha

    legacy_entries = (active_scope or {}).get("immutable_legacy_archives") or []
    parity_files: List[Path] = []
    manifest_rel_paths: List[str] = []
    seen_p: Set[Path] = set()

    if manifest_path is not None and manifest_path.is_file():
        try:
            with open(manifest_path, "r", encoding="utf-8", errors="replace", newline="") as fh:
                for r in csv.DictReader(fh, delimiter="\t"):
                    rel_s = str(r.get("rel_path") or "").strip()
                    if not rel_s:
                        continue
                    manifest_rel_paths.append(rel_s)
                    if rel_s.upper().endswith("_PARITY.TSV"):
                        cand = (root / rel_s).resolve()
                        if cand.is_file() and cand not in seen_p and not _is_in_legacy_archives(cand, root, legacy_entries):
                            seen_p.add(cand)
                            parity_files.append(cand)
        except OSError:
            pass

    gov_d = root / "00_governance"
    if gov_d.is_dir():
        for pf in sorted(gov_d.glob("*_PARITY.tsv")):
            rpf = pf.resolve()
            if rpf not in seen_p and not _is_in_legacy_archives(rpf, root, legacy_entries):
                seen_p.add(rpf)
                parity_files.append(rpf)

    if not parity_files:
        return defects

    # Build quick basename -> resolved candidate paths index from manifest + common results dirs
    by_name: Dict[str, List[Path]] = {}
    for rel_s in manifest_rel_paths:
        cand = (root / rel_s).resolve()
        if cand.is_file():
            by_name.setdefault(cand.name, []).append(cand)

    for pf in parity_files:
        try:
            with open(pf, "r", encoding="utf-8", errors="replace", newline="") as fh:
                reader = csv.DictReader(fh, delimiter="\t")
                cols = list(reader.fieldnames or [])
                rows = list(reader)
        except OSError:
            continue
        if not cols or not rows:
            continue
        low_map = {c.lower(): c for c in cols}
        status_col = next(
            (low_map[k] for k in ("parity_status", "sha256_match", "status", "match_status") if k in low_map),
            None,
        )
        local_path_col = next((low_map[k] for k in ("local_path", "rel_path", "path") if k in low_map), None)
        fname_col = next((low_map[k] for k in ("filename", "file", "file_name") if k in low_map), None)
        local_sha_cols = [c for c in cols if re.match(r"(?i)^local[a-z0-9_]*sha256$", c)]
        if not local_sha_cols:
            continue

        rel_pf = _rel_label(pf, root)
        for idx, r in enumerate(rows, start=2):
            st_val = str(r.get(status_col) or "").strip().upper() if status_col else "MATCH"
            if re.search(r"SUPERSEDED|ARCHIVED|RETIRED|WAIVED|MISMATCH|FAIL", st_val):
                continue
            if status_col and not re.search(r"(?:MATCH|PASS|TRUE|OK|VERIFIED|^1$)", st_val):
                continue

            fn_val = str(r.get(fname_col) or "").strip() if fname_col else ""
            lp_val = str(r.get(local_path_col) or "").strip() if local_path_col else ""
            for sha_c in local_sha_cols:
                exp_sha = str(r.get(sha_c) or "").strip().lower()
                if not _HEX64_RE.match(exp_sha):
                    continue
                target_disk: Optional[Path] = None
                if lp_val and sha_c.lower() == "local_sha256":
                    c_lp = Path(lp_val) if Path(lp_val).is_absolute() else (root / lp_val)
                    if c_lp.is_file():
                        target_disk = c_lp.resolve()
                if target_disk is None and fn_val:
                    cands = list(by_name.get(fn_val) or [])
                    if not cands:
                        # Fallback search in 05_trackB_cns_pipeline/results and 06_presentation_cns
                        for sub_root_nm in ("05_trackB_cns_pipeline/results", "06_presentation_cns", "results", "derived_tables"):
                            sr = root / sub_root_nm
                            if sr.is_dir():
                                for hit in sr.rglob(fn_val):
                                    if hit.is_file():
                                        cands.append(hit.resolve())
                    if cands:
                        low_sc = sha_c.lower()
                        if "derived" in low_sc:
                            pref = [c for c in cands if "derived" in c.as_posix().lower()]
                            target_disk = pref[0] if pref else cands[0]
                        elif "addon" in low_sc:
                            pref = [c for c in cands if "addon" in c.as_posix().lower()]
                            target_disk = pref[0] if pref else cands[0]
                        elif len(cands) == 1:
                            target_disk = cands[0]
                        else:
                            # Prefer exact match if any candidate matches; else first non-archive candidate
                            non_arch = [c for c in cands if "archive" not in c.as_posix().lower()]
                            target_disk = non_arch[0] if non_arch else cands[0]
                if target_disk is not None and target_disk.is_file():
                    actual_sha = sha256_file_fn(target_disk).lower()
                    if actual_sha != exp_sha:
                        defects.append(
                            {
                                "rule": "STALE_PARITY_ASSERTION",
                                "severity": "CRITICAL",
                                "file": rel_pf,
                                "row": idx,
                                "column": sha_c,
                                "target_file": _rel_label(target_disk, root),
                                "detail": (
                                    f"Parity table '{rel_pf}' row {idx} ({sha_c}) asserts status='{st_val}' "
                                    f"with SHA {exp_sha[:12]}.. but on-disk '{_rel_label(target_disk, root)}' "
                                    f"is {actual_sha[:12]}..; update parity hash or mark SUPERSEDED_BY_LOCAL_*."
                                ),
                            }
                        )
    return defects


def _artifact_timestamp(path: Path) -> float:
    """Return created_at_utc epoch for JSON governance artifacts if present, else file mtime."""
    if path.suffix.lower() == ".json":
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(obj, dict) and obj.get("created_at_utc"):
                ts = _parse_iso_utc_ts(str(obj.get("created_at_utc")))
                if ts is not None:
                    return ts
        except Exception:
            pass
    return path.stat().st_mtime


def _max_dir_mtime(d: Path, suffixes: Set[str]) -> Optional[Tuple[float, str]]:
    if not d.is_dir():
        return None
    best_ts: Optional[float] = None
    best_nm = ""
    for f in d.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in suffixes:
            continue
        mt = f.stat().st_mtime
        if best_ts is None or mt > best_ts:
            best_ts = mt
            best_nm = f.name
    return (best_ts, best_nm) if best_ts is not None else None


def audit_monotonic_dag(
    root: Path,
    *,
    bundle_path: Path,
    bundle_obj: Dict[str, Any],
    ledger_path: Optional[Path] = None,
    manifest_path: Optional[Path] = None,
    ship_gate_path: Optional[Path] = None,
    active_scope: Optional[Dict[str, Any]] = None,
    tol_sec: float = 5.0,
) -> List[Dict[str, Any]]:
    """Enforce strict monotonic build DAG timestamps across active pipeline/governance stages."""
    defects: List[Dict[str, Any]] = []
    scope = (active_scope or {}).get("active_scope") or {}
    if not isinstance(scope, dict):
        scope = {}

    # Stage order: 0 derived_tables -> 1 claims_ledger -> 2 plates -> 3 notes ->
    # 4 entailment_pairs -> 5 entailment_audit -> 6 audits -> 7 frozen_manifest -> 8 evidence_bundle -> 9 ship_gate
    stages: List[Tuple[int, str, float, str]] = []

    def _resolve_opt(val: Any) -> Optional[Path]:
        if not val:
            return None
        p = Path(str(val))
        return p.resolve() if p.is_absolute() else (root / p).resolve()

    # Only run full 10-stage directory discovery when active_scope explicitly declares stages
    # OR when version-matched governance artifacts exist alongside the bundle.
    if scope.get("derived_tables_dir"):
        dt_d = _resolve_opt(scope.get("derived_tables_dir"))
        if dt_d:
            mx = _max_dir_mtime(dt_d, {".tsv", ".csv"})
            if mx:
                stages.append((0, "derived_tables", mx[0], mx[1]))

    if ledger_path is not None and ledger_path.is_file():
        stages.append((1, "claims_ledger", ledger_path.stat().st_mtime, ledger_path.name))

    if scope.get("figures_dir"):
        fg_d = _resolve_opt(scope.get("figures_dir"))
        if fg_d:
            mx = _max_dir_mtime(fg_d, {".png", ".pdf"})
            if mx:
                stages.append((2, "plates", mx[0], mx[1]))

    if scope.get("notes_dir"):
        nt_d = _resolve_opt(scope.get("notes_dir"))
        if nt_d:
            mx = _max_dir_mtime(nt_d, {".txt", ".md"})
            if mx:
                stages.append((3, "notes", mx[0], mx[1]))

    if scope.get("entailment_pairs"):
        ep_p = _resolve_opt(scope.get("entailment_pairs"))
        if ep_p and ep_p.is_file():
            stages.append((4, "entailment_pairs", _artifact_timestamp(ep_p), ep_p.name))

    if scope.get("entailment_audit"):
        ea_p = _resolve_opt(scope.get("entailment_audit"))
        if ea_p and ea_p.is_file():
            stages.append((5, "entailment_audit", _artifact_timestamp(ea_p), ea_p.name))

    audit_paths = scope.get("audit_reports") or []
    if isinstance(audit_paths, list):
        audit_ts_items: List[Tuple[float, str]] = []
        for ap in audit_paths:
            ap_p = _resolve_opt(ap)
            if ap_p and ap_p.is_file():
                audit_ts_items.append((_artifact_timestamp(ap_p), ap_p.name))
        if audit_ts_items:
            # Check earliest audit report against upstream stages AND latest audit against downstream
            earliest_a = min(audit_ts_items, key=lambda x: x[0])
            stages.append((6, "audit_reports", earliest_a[0], earliest_a[1]))

    if manifest_path is not None and manifest_path.is_file():
        stages.append((7, "frozen_manifest", manifest_path.stat().st_mtime, manifest_path.name))

    if bundle_path.is_file():
        stages.append((8, "evidence_bundle", _artifact_timestamp(bundle_path), bundle_path.name))

    if ship_gate_path is not None and ship_gate_path.is_file():
        stages.append((9, "ship_gate", _artifact_timestamp(ship_gate_path), ship_gate_path.name))

    # Only check pairwise ordering when explicit active_scope is supplied OR for core governance chain
    # (claims_ledger <= frozen_manifest <= evidence_bundle <= ship_gate) when timestamps diverge > tol_sec
    check_full = bool(scope)
    for i in range(len(stages)):
        idx_i, nm_i, ts_i, file_i = stages[i]
        for j in range(i + 1, len(stages)):
            idx_j, nm_j, ts_j, file_j = stages[j]
            if not check_full:
                # Without explicit active_scope, still enforce audit/bundle/ship_gate monotonicity
                if (nm_i, nm_j) not in {
                    ("claims_ledger", "evidence_bundle"),
                    ("frozen_manifest", "evidence_bundle"),
                    ("evidence_bundle", "ship_gate"),
                    ("claims_ledger", "ship_gate"),
                }:
                    continue
            if ts_j < ts_i - float(tol_sec):
                defects.append(
                    {
                        "rule": "STALE_AUDIT_BEFORE_ARTIFACT",
                        "severity": "CRITICAL",
                        "file": file_j,
                        "upstream_stage": nm_i,
                        "downstream_stage": nm_j,
                        "upstream_file": file_i,
                        "delta_seconds": round(ts_i - ts_j, 2),
                        "detail": (
                            f"Monotonic DAG violation: downstream '{nm_j}' ({file_j}) predates upstream "
                            f"'{nm_i}' ({file_i}) by {ts_i - ts_j:.1f}s (> {tol_sec:.1f}s tolerance)."
                        ),
                    }
                )
    return defects


def cmd_export_evidence_pack(
    args: argparse.Namespace,
    *,
    read_table_rows: Callable[[Path], Tuple[List[str], List[Dict[str, str]]]],
    filter_rows: Callable[[List[Dict[str, str]], str], List[Dict[str, str]]],
    aggregate_metric: Callable[[List[Dict[str, str]], str, str], float],
    to_float: Callable[[Any], Optional[float]],
    sha256_file: Callable[[Path], str],
    verify_freeze_manifest: Callable[[Path, Path], Dict[str, Any]],
    version: str = "3.4.0",
) -> int:
    proj = Path(args.project_dir).resolve()
    ledger_p = Path(args.ledger).resolve() if args.ledger else (proj / "00_governance" / "CLAIMS_LEDGER.tsv").resolve()
    out_p = Path(args.output).resolve()
    wf_mode_raw = str(getattr(args, "workflow_mode", "freeze") or "freeze").strip().lower()
    if wf_mode_raw == "exploration" and bool(getattr(args, "strict_frozen", False)):
        _write_json_out(
            {
                "status": "EXPORT-FAILED",
                "rule": "EXPLORATION_UNSEALED_CANNOT_SEAL",
                "error": "EXPLORATION_UNSEALED_CANNOT_SEAL: --strict-frozen is forbidden under --workflow-mode exploration",
            },
            None,
        )
        return 1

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
        if "post_hoc_rebuttal" in extra and extra["post_hoc_rebuttal"] is not None:
            if not isinstance(extra["post_hoc_rebuttal"], bool):
                claim_errors.append({"claim_id": cid, "error": "claim_meta post_hoc_rebuttal must be boolean"})
                continue
            rec["post_hoc_rebuttal"] = extra["post_hoc_rebuttal"]
        if extra.get("rebuttal_ticket_id"):
            rec["rebuttal_ticket_id"] = str(extra["rebuttal_ticket_id"]).strip()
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

    # Contract E: Optional Defect Ticket validation & World Model persistence
    defect_tickets_obj: Optional[Dict[str, Any]] = None
    defect_tickets_arg = getattr(args, "defect_tickets", None)
    if defect_tickets_arg:
        dt_p = Path(defect_tickets_arg).resolve()
        defect_tickets_obj, dt_defects, _ = validate_defect_tickets(dt_p)
        if dt_defects:
            _write_json_out(
                {
                    "status": "REJECTED",
                    "error": dt_defects[0]["detail"],
                    "defect_count": len(dt_defects),
                    "defects": dt_defects,
                },
                None,
            )
            return 1
        db_p = proj / "00_governance" / "research_world.sqlite"
        if defect_tickets_obj is not None and db_p.exists():
            world_model.ingest_defect_tickets(db_p, defect_tickets_obj)

    # Contract G: Optional v1.1 / v2.0 extensions
    recompute_arg = getattr(args, "recompute_report", None)
    anchor_arg = getattr(args, "timestamp_anchor", None)
    curated_mod_arg = getattr(args, "curated_modules_json", None)
    superseded_arg = getattr(args, "superseded_identifiers_json", None)
    domain_kb_arg = getattr(args, "domain_kb_json", None)
    visual_intent_arg = getattr(args, "visual_intent_json", None)
    unit_table_arg = getattr(args, "unit_table", None)
    confounder_cols_arg = getattr(args, "confounder_cols", None)
    outcome_col_arg = getattr(args, "outcome_col", None)
    schema_req = getattr(args, "schema_version", None)
    has_v1_1 = bool(recompute_arg or anchor_arg or curated_mod_arg or superseded_arg or domain_kb_arg)
    has_v2_0 = bool(unit_table_arg or confounder_cols_arg or outcome_col_arg or schema_req == "v2.0")
    schema_ver = SCHEMA_VERSION_V2_0 if has_v2_0 else (SCHEMA_VERSION_V1_1 if has_v1_1 else SCHEMA_VERSION)

    domain_kb_block: Optional[Dict[str, Any]] = None
    if domain_kb_arg:
        dk_p = Path(domain_kb_arg).resolve()
        if not dk_p.exists():
            _write_json_out({"status": "EXPORT-FAILED", "error": f"domain_knowledge_context missing: {domain_kb_arg}"}, None)
            return 1
        dk_raw = json.loads(dk_p.read_text(encoding="utf-8"))
        domain_kb_block, dk_defects = _validate_domain_knowledge_context(dk_raw)
        if dk_defects:
            _write_json_out({"status": "EXPORT-FAILED", "error": dk_defects[0]["detail"], "defects": dk_defects}, None)
            return 1

    visual_intent_block: Optional[List[Dict[str, Any]]] = None
    if visual_intent_arg:
        vi_p = Path(visual_intent_arg).resolve()
        if not vi_p.exists():
            _write_json_out({"status": "EXPORT-FAILED", "error": f"visual_intent_hints missing: {visual_intent_arg}"}, None)
            return 1
        vi_raw = json.loads(vi_p.read_text(encoding="utf-8"))
        if isinstance(vi_raw, dict) and isinstance(vi_raw.get("visual_intent_hints"), list):
            vi_raw = vi_raw["visual_intent_hints"]
        visual_intent_block, vi_defects = _validate_visual_intent_hints(vi_raw)
        if vi_defects:
            _write_json_out({"status": "EXPORT-FAILED", "error": vi_defects[0]["detail"], "defects": vi_defects}, None)
            return 1

    curated_modules_block: Optional[List[Dict[str, Any]]] = None
    if curated_mod_arg:
        cm_raw = json.loads(Path(curated_mod_arg).read_text(encoding="utf-8"))
        if isinstance(cm_raw, dict) and isinstance(cm_raw.get("curated_modules_provenance"), list):
            cm_raw = cm_raw["curated_modules_provenance"]
        curated_modules_block, cm_defects = _validate_curated_modules_provenance(cm_raw)
        if cm_defects:
            _write_json_out({"status": "EXPORT-FAILED", "error": cm_defects[0]["detail"], "defects": cm_defects}, None)
            return 1

    superseded_block: Optional[List[Any]] = None
    if superseded_arg:
        sup_raw = json.loads(Path(superseded_arg).read_text(encoding="utf-8"))
        if isinstance(sup_raw, dict) and isinstance(sup_raw.get("superseded_identifiers"), list):
            sup_raw = sup_raw["superseded_identifiers"]
        _, sup_defects = _extract_superseded_ids(sup_raw)
        if sup_defects:
            _write_json_out({"status": "EXPORT-FAILED", "error": sup_defects[0]["detail"], "defects": sup_defects}, None)
            return 1
        superseded_block = list(sup_raw)

    recompute_block: Optional[Dict[str, Any]] = None
    multiverse_block: Optional[Dict[str, Any]] = None
    if recompute_arg:
        try:
            recompute_block, multiverse_block = _parse_recompute_report(Path(recompute_arg).resolve(), proj)
        except Exception as exc:
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Invalid --recompute-report: {exc}"}, None)
            return 1

    anchor_block: Optional[Dict[str, Any]] = None
    if anchor_arg:
        try:
            anchor_block = _parse_timestamp_anchor(str(anchor_arg))
        except Exception as exc:
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Invalid --timestamp-anchor: {exc}"}, None)
            return 1

    confounder_stress_block: Optional[Dict[str, Any]] = None
    if unit_table_arg:
        ut_p = Path(unit_table_arg).resolve()
        if not ut_p.exists():
            _write_json_out({"status": "EXPORT-FAILED", "error": f"--unit-table missing: {unit_table_arg}"}, None)
            return 1
        stress_confs = [c.strip() for c in str(confounder_cols_arg or "").split(",") if c.strip()] or list(confounders)
        try:
            confounder_stress_block = recompute_oracle.run_auto_confounder_stress_gate(
                unit_table=ut_p,
                confounder_cols=stress_confs,
                outcome_col=outcome_col_arg,
            )
        except Exception as exc:
            _write_json_out({"status": "EXPORT-FAILED", "error": f"Auto-confounder stress gate failed: {exc}"}, None)
            return 1
        if confounder_stress_block.get("confounder_fragile"):
            target_out = str(confounder_stress_block.get("outcome_col") or "").lower()
            for c_rec in claims_out:
                if c_rec.get("mandatory_disclosure") or c_rec.get("direction") == "null":
                    continue
                src_col_l = str(c_rec.get("source_row_col") or "").lower()
                if not target_out or target_out in src_col_l or len(claims_out) == 1 or len([x for x in claims_out if not x.get("mandatory_disclosure")]) == 1:
                    c_rec["confounder_fragile"] = True
                    c_rec["confounder_stress"] = {
                        "unadjusted_p": confounder_stress_block.get("unadjusted_p"),
                        "adjusted_p": confounder_stress_block.get("adjusted_p"),
                        "attenuation_pct": confounder_stress_block.get("attenuation_pct"),
                        "batch_arm_separation": confounder_stress_block.get("batch_arm_separation"),
                    }

    rt_cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    rt_pcid = os.environ.get("ANTIGRAVITY_PARENT_CONVERSATION_ID", "").strip()
    producer_obj: Dict[str, Any] = {
        "tool": "gewu",
        "version": version,
        "project_root": proj.name,
    }
    if rt_cid:
        producer_obj["author_session_fp"] = session_fp(rt_cid)
        producer_obj["author_fp_source"] = "runtime_env"
    else:
        locked_dc_p = proj / "00_governance" / "FORMULA_AND_DESIGN_CARD.json"
        if locked_dc_p.is_file():
            try:
                locked_dc_obj = json.loads(locked_dc_p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                locked_dc_obj = None
            if isinstance(locked_dc_obj, dict):
                dc_afp = str(locked_dc_obj.get("author_session_fp") or "").strip()
                if _HEX64_RE.match(dc_afp):
                    producer_obj["author_session_fp"] = dc_afp
                    producer_obj["author_fp_source"] = "design_card_locked"
    if rt_pcid:
        producer_obj["author_parent_session_fp"] = session_fp(rt_pcid)

    payload: Dict[str, Any] = {
        "schema_version": schema_ver,
        "created_at_utc": _utc_now_iso(),
        "producer": producer_obj,
        "project_id": str(args.project_id or proj.name),
        "workflow_mode": "EXPLORATION_UNSEALED" if wf_mode_raw == "exploration" else "FREEZE",
        "seal_eligible": wf_mode_raw != "exploration",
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
    if frozen_manifest_sha256 and frozen_p.exists():
        payload["frozen_manifest_path"] = _rel_label(frozen_p, proj)

    if confounder_stress_block is not None:
        payload["confounder_stress"] = confounder_stress_block

    if args.figure_assets_json:
        fa_raw = json.loads(Path(args.figure_assets_json).read_text(encoding="utf-8"))
        if not isinstance(fa_raw, list):
            _write_json_out({"status": "EXPORT-FAILED", "error": "--figure-assets-json must contain a JSON array"}, None)
            return 1
        payload["figure_assets"] = fa_raw

    if defect_tickets_obj is not None:
        payload["defect_tickets_sha256"] = str(defect_tickets_obj.get("ticket_bundle_sha256") or "").lower()

    if visual_intent_block is not None:
        payload["visual_intent_hints"] = visual_intent_block

    if has_v1_1 or has_v2_0:
        if recompute_block is not None:
            payload["recompute_verification"] = recompute_block
        if multiverse_block is not None:
            payload["multiverse_robustness"] = multiverse_block
        if anchor_block is not None:
            payload["external_timestamp_anchor"] = anchor_block
        if curated_modules_block is not None:
            payload["curated_modules_provenance"] = curated_modules_block
        if superseded_block is not None:
            payload["superseded_identifiers"] = superseded_block
        if domain_kb_block is not None:
            payload["domain_knowledge_context"] = domain_kb_block

    payload["bundle_sha256"] = canonical_payload_sha256(payload, "bundle_sha256")
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Contract F: Optional RO-Crate 1.1 JSON-LD export
    ro_crate_path_str: Optional[str] = None
    ro_crate_validated: Optional[bool] = None
    ro_crate_arg = getattr(args, "ro_crate_out", None)
    if ro_crate_arg:
        crate_meta_p, roc_ok = _export_ro_crate(
            ro_crate_arg,
            proj=proj,
            bundle_path=out_p,
            bundle_payload=payload,
            ledger_path=ledger_p,
            frozen_path=frozen_p,
            verdict_certs=verdict_certs,
            sha256_file=sha256_file,
            version=version,
        )
        ro_crate_path_str = str(crate_meta_p)
        ro_crate_validated = roc_ok

    summary: Dict[str, Any] = {
        "status": "EVIDENCE-PACK-EXPORTED",
        "schema_version": schema_ver,
        "project_id": payload["project_id"],
        "allowed_claim_scope": scope,
        "claims_count": len(claims_out),
        "mandatory_nulls_count": sum(1 for n in null_findings if n.get("mandatory_disclosure")),
        "verdict_certificates_count": len(verdict_certs),
        "frozen_manifest_sha256": frozen_manifest_sha256,
        "bundle_sha256": payload["bundle_sha256"],
        "output": str(out_p),
    }
    if ro_crate_path_str is not None:
        summary["ro_crate_metadata"] = ro_crate_path_str
        summary["rocrate_adapter_validated"] = ro_crate_validated
    if domain_kb_block is not None:
        summary["domain_knowledge_domains_count"] = len(domain_kb_block.get("domains_covered") or [])
    if confounder_stress_block is not None:
        summary["confounder_fragile"] = bool(confounder_stress_block.get("confounder_fragile"))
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
    bundle_schema = bundle.get("schema_version")
    if bundle_schema not in SUPPORTED_BUNDLE_SCHEMAS:
        defects.append(
            {
                "rule": "INVALID_BUNDLE_SCHEMA",
                "detail": f"Expected one of {SUPPORTED_BUNDLE_SCHEMAS}, got {bundle_schema}",
            }
        )

    expected_b_sha = str(bundle.get("bundle_sha256") or "").lower()
    if canonical_payload_sha256(bundle, "bundle_sha256") != expected_b_sha:
        defects.append({"rule": "BUNDLE_SHA256_MISMATCH", "detail": "evidence_bundle.json failed canonical SHA-256 verification"})

    wf_mode_cli = str(getattr(args, "workflow_mode", "freeze") or "freeze").strip().lower()
    wf_mode_bundle = str(bundle.get("workflow_mode") or "FREEZE").strip().upper()
    if wf_mode_cli == "exploration" or wf_mode_bundle == "EXPLORATION_UNSEALED" or bundle.get("seal_eligible") is False:
        defects.append(
            {
                "rule": "EXPLORATION_UNSEALED_CANNOT_SEAL",
                "severity": "CRITICAL",
                "detail": (
                    f"Exploration artifacts (workflow_mode={wf_mode_bundle}, cli={wf_mode_cli}) "
                    "cannot be bound or release-sealed; re-export under --workflow-mode freeze."
                ),
            }
        )

    if bundle_schema in {SCHEMA_VERSION_V1_1, SCHEMA_VERSION_V2_0}:
        rv = bundle.get("recompute_verification")
        if rv is not None and not isinstance(rv, dict):
            defects.append({"rule": "INVALID_V1_1_RECOMPUTE_BLOCK", "detail": "recompute_verification must be an object"})
        mr = bundle.get("multiverse_robustness")
        if mr is not None:
            if not isinstance(mr, dict):
                defects.append({"rule": "INVALID_V1_1_MULTIVERSE_BLOCK", "detail": "multiverse_robustness must be an object"})
            else:
                sfr = mr.get("sign_flip_rate")
                if sfr is not None and (not isinstance(sfr, (int, float)) or not (0.0 <= float(sfr) <= 1.0)):
                    defects.append({"rule": "INVALID_V1_1_MULTIVERSE_BLOCK", "detail": f"sign_flip_rate must lie in [0, 1], got {sfr}"})
        eta = bundle.get("external_timestamp_anchor")
        if eta is not None and not isinstance(eta, dict):
            defects.append({"rule": "INVALID_V1_1_ANCHOR_BLOCK", "detail": "external_timestamp_anchor must be an object"})

    curated_mods = bundle.get("curated_modules_provenance")
    if curated_mods is not None:
        _, cm_defects = _validate_curated_modules_provenance(curated_mods)
        defects.extend(cm_defects)

    superseded_ids: List[str] = []
    if bundle.get("superseded_identifiers") is not None:
        superseded_ids, sup_defects = _extract_superseded_ids(bundle.get("superseded_identifiers"))
        defects.extend(sup_defects)

    domain_kb = bundle.get("domain_knowledge_context")
    if domain_kb is not None:
        _, dk_defects = _validate_domain_knowledge_context(domain_kb)
        defects.extend(dk_defects)
        dk_lines = json.dumps(domain_kb, indent=2, ensure_ascii=False).splitlines()
        for ph in scan_privacy_lines(dk_lines, "bundle.domain_knowledge_context", None):
            defects.append(
                {
                    "rule": "PRIVACY_LEAK_IN_DOMAIN_KB_CONTEXT",
                    "file": "bundle.domain_knowledge_context",
                    "line": ph["line"],
                    "detail": f"{ph['rule']}: {ph['match']}",
                }
            )

    visual_hints = bundle.get("visual_intent_hints")
    if visual_hints is not None:
        _, vi_defects = _validate_visual_intent_hints(visual_hints)
        defects.extend(vi_defects)

    defect_tickets_text = ""
    defect_tickets_arg = getattr(args, "defect_tickets", None)
    if defect_tickets_arg:
        dt_p = Path(defect_tickets_arg).resolve()
        dt_obj, dt_defects, defect_tickets_text = validate_defect_tickets(dt_p)
        defects.extend(dt_defects)
        if dt_obj is not None and not any(
            d["rule"] in {"INVALID_DEFECT_TICKET_JSON", "INVALID_DEFECT_TICKET_SCHEMA", "DEFECT_TICKET_SHA256_MISMATCH"}
            for d in dt_defects
        ):
            db_p = root / "00_governance" / "research_world.sqlite"
            if db_p.exists():
                world_model.ingest_defect_tickets(db_p, dt_obj)

    scope_cfg_obj = _load_active_scope_config(getattr(args, "active_scope_config", None), bundle, root)
    legacy_archives = scope_cfg_obj.get("immutable_legacy_archives") or []

    ledger_p = Path(args.ledger).resolve() if args.ledger else (root / "00_governance" / "CLAIMS_LEDGER.tsv").resolve()
    if not ledger_p.exists():
        defects.append({"rule": "CLAIMS_LEDGER_MISSING", "detail": _rel_label(ledger_p, root)})
    else:
        if sha256_file(ledger_p).lower() != str(bundle.get("claims_ledger_sha256") or "").lower():
            defects.append({"rule": "CLAIMS_LEDGER_SHA256_MISMATCH", "detail": "On-disk CLAIMS_LEDGER.tsv diverges from signed evidence bundle"})
        # v3.3.0: Enforce ledger SUPPORTED/FDR/dual-scale/P05-P95 invariants on verified ledger
        try:
            import bio_oracles as _bo_v33
            l_fields, l_rows = _bo_v33._read_delimited(ledger_p)
            if l_fields and l_rows:
                defects.extend(
                    _bo_v33.audit_ledger_and_separation_invariants(
                        l_rows, l_fields, _rel_label(ledger_p, root), path=ledger_p, project_dir=root
                    )
                )
        except Exception:
            pass

    frz_p: Optional[Path] = None
    frz_sha = str(bundle.get("frozen_manifest_sha256") or "").strip().lower()
    if frz_sha:
        # v3.3.0: Resolve frozen manifest cleanly via --frozen-manifest > (.tsv --manifest) > bundle.frozen_manifest_path > active_scope > default > SHA match
        cli_frz = getattr(args, "frozen_manifest", None)
        cli_man_raw = getattr(args, "manifest", None)
        if not cli_frz and cli_man_raw and str(cli_man_raw).lower().endswith(".tsv"):
            cli_frz = cli_man_raw
        if cli_frz:
            frz_p = Path(cli_frz).resolve() if Path(cli_frz).is_absolute() else (root / cli_frz).resolve()
        elif bundle.get("frozen_manifest_path"):
            frz_p = _resolve_under_root(str(bundle["frozen_manifest_path"]), root)
        elif (scope_cfg_obj.get("active_scope") or {}).get("frozen_manifest"):
            frz_p = _resolve_under_root(str(scope_cfg_obj["active_scope"]["frozen_manifest"]), root)
        else:
            frz_p = (root / "00_governance" / "FROZEN_MANIFEST.tsv").resolve()
            if (not frz_p.exists()) or sha256_file(frz_p).lower() != frz_sha:
                gov_d_m = root / "00_governance"
                if gov_d_m.is_dir():
                    for cand_m in sorted(gov_d_m.glob("FROZEN_MANIFEST*.tsv")):
                        if cand_m.is_file() and sha256_file(cand_m).lower() == frz_sha:
                            frz_p = cand_m.resolve()
                            break
        if frz_p is None or not frz_p.exists() or sha256_file(frz_p).lower() != frz_sha:
            defects.append({
                "rule": "FROZEN_MANIFEST_SHA256_MISMATCH",
                "detail": f"On-disk frozen manifest ({_rel_label(frz_p, root) if frz_p else 'FROZEN_MANIFEST.tsv'}) missing or diverges from signed bundle",
            })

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

    prose_to_scan = compiled_text if compiled_text else tmpl_text
    body_prose = _strip_references_section(prose_to_scan)

    deck_files: List[Tuple[str, str]] = []
    canvas_manifests: List[Tuple[str, Dict[str, Any]]] = []
    canvas_bound_vals: List[float] = []
    seen_canvas_paths: Set[Path] = set()

    def _ingest_canvas_file(fp: Path, rel_lbl: str) -> str:
        raw_txt = fp.read_text(encoding="utf-8", errors="replace")
        try:
            c_obj = json.loads(raw_txt)
        except Exception:
            return raw_txt
        if not isinstance(c_obj, dict):
            return raw_txt
        if fp not in seen_canvas_paths:
            seen_canvas_paths.add(fp)
            canvas_manifests.append((rel_lbl, c_obj))
        c_ids, c_handles, c_vals = _extract_claim_handles_from_canvas(c_obj)
        claims_used.update(c_ids)
        canvas_bound_vals.extend(c_vals)
        # Validate ClaimHandle numeric consistency if claim_id is in bundle
        claim_by_id = {str(c.get("claim_id") or "").strip(): c for c in (bundle.get("claims") or [])}
        for ch in c_handles:
            ch_id = str(ch.get("claim_id") or "").strip()
            if ch_id in claim_by_id and ch.get("value") is not None:
                try:
                    hv = float(ch["value"])
                    bv = float(claim_by_id[ch_id]["value"])
                    tol = max(1e-4, float(claim_by_id[ch_id].get("tolerance") or 1e-4))
                    if abs(hv - bv) > tol:
                        defects.append(
                            {
                                "rule": "CANVAS_CLAIM_HANDLE_MISMATCH",
                                "severity": "CRITICAL",
                                "file": rel_lbl,
                                "detail": f"ClaimHandle {ch_id} value {hv} diverges from bundle claim {bv} (tol={tol})",
                            }
                        )
                except (TypeError, ValueError):
                    pass
        strs: List[str] = []
        if isinstance(c_obj.get("canvas_strings"), list):
            strs.extend(str(x) for x in c_obj["canvas_strings"] if x is not None)
        for ax in c_obj.get("axes_geometries") or []:
            if isinstance(ax, dict):
                for s_item in (ax.get("ax_strings") or ax.get("texts") or []):
                    if s_item is not None and str(s_item) not in strs:
                        strs.append(str(s_item))
        claims_used.update(_CLAIM_TOKEN_RE.findall("\n".join(strs)))
        return "\n".join(strs) if strs else raw_txt

    for raw_ddir in getattr(args, "deck_dirs", None) or []:
        ddir = Path(raw_ddir).expanduser().resolve()
        if not ddir.exists():
            defects.append({"rule": "DECK_DIR_MISSING", "severity": "HIGH", "detail": str(ddir)})
            continue
        for fp in sorted(ddir.rglob("*")):
            if not fp.is_file():
                continue
            nm = fp.name
            is_deck_doc = (
                bool(re.match(r"^slide_?\d+_notes\.txt$", nm, re.IGNORECASE))
                or nm.endswith(".canvas.json")
                or (nm.startswith("slide_titles") and nm.endswith(".json"))
            )
            if not is_deck_doc:
                continue
            try:
                rel_lbl = f"deck/{fp.relative_to(ddir)}"
            except ValueError:
                rel_lbl = f"deck/{fp.name}"
            if nm.endswith(".canvas.json"):
                txt = _ingest_canvas_file(fp, rel_lbl)
            else:
                txt = fp.read_text(encoding="utf-8", errors="replace")
                claims_used.update(_CLAIM_TOKEN_RE.findall(txt))
                if nm.startswith("slide_titles") and nm.endswith(".json"):
                    try:
                        t_obj = json.loads(txt)
                        claims_used.update(_extract_claim_ids_from_titles(t_obj))
                    except (json.JSONDecodeError, ValueError):
                        pass
            deck_files.append((rel_lbl, txt))

    for raw_fdir in getattr(args, "figures_dir", None) or []:
        fdir = Path(raw_fdir).expanduser().resolve()
        if not fdir.exists():
            defects.append({"rule": "FIGURES_DIR_MISSING", "severity": "HIGH", "detail": str(fdir)})
            continue
        for fp in sorted(fdir.rglob("*.canvas.json")):
            if not fp.is_file() or fp in seen_canvas_paths:
                continue
            try:
                rel_lbl = f"figures/{fp.relative_to(fdir)}"
            except ValueError:
                rel_lbl = f"figures/{fp.name}"
            txt = _ingest_canvas_file(fp, rel_lbl)
            deck_files.append((rel_lbl, txt))

    unknown_used = sorted(cid for cid in claims_used if cid not in bundle_claim_ids)
    if unknown_used:
        defects.append({"rule": "UNKNOWN_CLAIMS_REFERENCED", "detail": f"Claims absent from evidence bundle: {unknown_used}"})

    # P10 Vacuous Evidence Binding Gate
    has_deliverable = bool(
        args.template
        or args.compiled
        or args.manifest
        or (getattr(args, "deck_dirs", None) or [])
        or (getattr(args, "figures_dir", None) or [])
    )
    if has_deliverable and len(bundle_claim_ids) >= 1 and len(claims_used) == 0:
        defects.append(
            {
                "rule": "VACUOUS_EVIDENCE_BINDING",
                "severity": "CRITICAL",
                "detail": (
                    f"Audited deliverable(s) bound 0 of {len(bundle_claim_ids)} bundle claim(s) "
                    "(claims_used_count == 0); fail-closed against vacuous binding"
                ),
            }
        )

    # P10 SAP Contract & Scorecard Gate
    sap_contract_arg = getattr(args, "sap_contract", None)
    scorecard_arg = getattr(args, "scorecard_table", None)
    if sap_contract_arg or scorecard_arg:
        if not (sap_contract_arg and scorecard_arg):
            defects.append(
                {
                    "rule": "SAP_CONTRACT_INPUT_MISSING",
                    "severity": "CRITICAL",
                    "detail": "Both --sap-contract and --scorecard-table are required together for SAP contract verification",
                }
            )
        else:
            sap_res = recompute_oracle.evaluate_sap_contract(
                Path(sap_contract_arg).resolve(),
                Path(scorecard_arg).resolve(),
            )
            defects.extend(sap_res.get("findings") or [])

    # P10 Replication Baseline Parity Gate
    rep_table_arg = getattr(args, "replication_table", None)
    if rep_table_arg:
        rep_res = recompute_oracle.verify_replication_baseline_parity(Path(rep_table_arg).resolve())
        defects.extend(rep_res.get("findings") or [])

    # P11 Full-Scope Code Audit Gate (blocks release seal on partial-scope or non-STATIC-CLEAN code audit)
    code_audit_arg = getattr(args, "code_audit_json", None)
    if code_audit_arg:
        ca_p = Path(code_audit_arg).resolve()
        if not ca_p.exists():
            defects.append(
                {
                    "rule": "PARTIAL_SCOPE_SEAL_FORBIDDEN",
                    "severity": "CRITICAL",
                    "detail": f"Code audit JSON missing: {ca_p.name}",
                }
            )
        else:
            try:
                ca_obj = json.loads(ca_p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                ca_obj = None
                defects.append(
                    {
                        "rule": "PARTIAL_SCOPE_SEAL_FORBIDDEN",
                        "severity": "CRITICAL",
                        "detail": f"Invalid JSON in code audit report '{ca_p.name}': {exc}",
                    }
                )
            if isinstance(ca_obj, dict):
                ca_status = str(ca_obj.get("status") or "").strip()
                ca_partial = bool(ca_obj.get("partial_scope") or ca_obj.get("allow_partial_scope"))
                ca_uncovered = ca_obj.get("uncovered_active_dirs") or []
                if ca_partial or ca_status == "PARTIAL-SCOPE-UNVERIFIED" or ca_status != "STATIC-CLEAN":
                    defects.append(
                        {
                            "rule": "PARTIAL_SCOPE_SEAL_FORBIDDEN",
                            "severity": "CRITICAL",
                            "detail": (
                                f"Code audit report '{ca_p.name}' is not full-scope STATIC-CLEAN "
                                f"(status='{ca_status or 'MISSING'}', partial_scope={ca_partial}, "
                                f"uncovered_active_dirs={ca_uncovered}); release seal blocked"
                            ),
                        }
                    )
            elif ca_obj is not None:
                defects.append(
                    {
                        "rule": "PARTIAL_SCOPE_SEAL_FORBIDDEN",
                        "severity": "CRITICAL",
                        "detail": f"Code audit report '{ca_p.name}' must be a JSON object",
                    }
                )

    # v3.2.0 Hard Ship-Gate Interlock: RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS
    emit_seal_pre = getattr(args, "emit_release_seal", None)
    ship_gate_arg = getattr(args, "ship_gate_json", None)
    verified_ship_gate_meta: Dict[str, str] = {}
    if emit_seal_pre or ship_gate_arg:
        sg_p: Optional[Path] = None
        if ship_gate_arg:
            sg_p = Path(ship_gate_arg).resolve()
        else:
            cand_dirs = [
                root / "00_governance",
                bundle_p.parent,
                bundle_p.parent.parent / "00_governance",
            ]
            sg_matches: List[Path] = []
            seen_sg: Set[Path] = set()
            for cd in cand_dirs:
                if cd.exists() and cd.is_dir():
                    for p_hit in sorted(cd.glob("WENSHU_*_SHIP_GATE.json")):
                        rp = p_hit.resolve()
                        if rp not in seen_sg:
                            seen_sg.add(rp)
                            sg_matches.append(rp)
            if sg_matches:
                sg_matches.sort(key=lambda p_it: p_it.stat().st_mtime, reverse=True)
                sg_p = sg_matches[0]

        if sg_p is None or not sg_p.exists():
            defects.append(
                {
                    "rule": "RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS",
                    "severity": "CRITICAL",
                    "detail": (
                        "Refusing gewu.release_seal.v2.0: no WENSHU_*_SHIP_GATE.json found "
                        "(run `wenshu ship-gate` and pass --ship-gate-json or place in 00_governance/)."
                    ),
                }
            )
        else:
            try:
                sg_obj = json.loads(sg_p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                sg_obj = None
                defects.append(
                    {
                        "rule": "RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS",
                        "severity": "CRITICAL",
                        "detail": f"Invalid JSON in Ship-Gate report '{sg_p.name}': {exc}",
                    }
                )
            if isinstance(sg_obj, dict):
                sg_status = str(sg_obj.get("status") or "").strip()
                sg_verdict = str(sg_obj.get("verdict") or "").strip()
                sg_passed = sg_obj.get("passed")
                sg_unsafe = bool(sg_obj.get("unsafe_draft"))
                sg_crit = int(sg_obj.get("critical_count") or 0)
                sg_high = int(sg_obj.get("high_count") or 0)
                status_ok = (sg_status == "SHIP-GATE-PASSED") or (sg_verdict in {"SHIP-GATE-PASSED", "SHIP-GATE-VERIFIED"})
                passed_ok = (sg_passed is True) if ("passed" in sg_obj) else status_ok
                hash_ok = True
                if sg_obj.get("report_sha256"):
                    exp_sg_sha = canonical_payload_sha256(sg_obj, "report_sha256")
                    if str(sg_obj.get("report_sha256")) != exp_sg_sha:
                        hash_ok = False
                # Monotonic timestamp check: ship-gate must not predate evidence_bundle by >5s
                ts_ok = True
                ts_detail = ""
                sg_iso = _parse_iso_utc_ts(str(sg_obj.get("created_at_utc") or ""))
                b_iso = _parse_iso_utc_ts(str(bundle.get("created_at_utc") or ""))
                if sg_iso is not None and b_iso is not None and sg_iso < (b_iso - 5.0):
                    ts_ok = False
                    ts_detail = f"ship-gate created_at_utc ({sg_obj.get('created_at_utc')}) predates bundle ({bundle.get('created_at_utc')})"
                elif sg_p.stat().st_mtime < (bundle_p.stat().st_mtime - 5.0):
                    ts_ok = False
                    ts_detail = f"ship-gate file mtime predates {bundle_p.name} by >5s"

                if not (status_ok and passed_ok and not sg_unsafe and sg_crit == 0 and sg_high == 0 and hash_ok and ts_ok):
                    defects.append(
                        {
                            "rule": "RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS",
                            "severity": "CRITICAL",
                            "file": sg_p.name,
                            "detail": (
                                f"Refusing gewu.release_seal.v2.0: Ship-Gate '{sg_p.name}' failed hard interlock "
                                f"(status='{sg_status}', verdict='{sg_verdict}', passed={sg_passed}, "
                                f"unsafe_draft={sg_unsafe}, crit={sg_crit}, high={sg_high}, hash_ok={hash_ok}, "
                                f"monotonic_ts={ts_ok}{'; ' + ts_detail if ts_detail else ''})."
                            ),
                        }
                    )
                else:
                    verified_ship_gate_meta = {
                        "ship_gate_path": _rel_label(sg_p, root),
                        "ship_gate_status": sg_status or sg_verdict,
                        "ship_gate_sha256": str(sg_obj.get("report_sha256") or sha256_file(sg_p)),
                    }
            elif sg_obj is not None:
                defects.append(
                    {
                        "rule": "RELEASE_SEAL_WITHOUT_SHIP_GATE_PASS",
                        "severity": "CRITICAL",
                        "detail": f"Ship-Gate report '{sg_p.name}' must be a JSON object.",
                    }
                )

    # v3.2.0 / v3.3.0: Auto-check active *ASSAY_LOCK*.json in 00_governance/ (isolating immutable legacy archives)
    gov_lock_dir = root / "00_governance"
    active_lock_spec = (scope_cfg_obj.get("active_scope") or {}).get("assay_lock")
    bundle_lock_file_sha = str(bundle.get("assay_lock_file_sha256") or bundle.get("assay_lock_sha256") or "").strip().lower()
    if gov_lock_dir.exists():
        lock_cands: List[Path] = []
        if active_lock_spec:
            alp = _resolve_under_root(str(active_lock_spec), root)
            if alp.is_file():
                lock_cands = [alp]
        else:
            all_locks = [
                lp_c for lp_c in sorted(gov_lock_dir.glob("*ASSAY_LOCK*.json"))
                if not re.search(r"(?i)(?:receipt|verify)\.json$", lp_c.name)
                and not _is_in_legacy_archives(lp_c, root, legacy_archives)
            ]
            if bundle_lock_file_sha and len(all_locks) > 1:
                matched_locks = [lp_c for lp_c in all_locks if sha256_file(lp_c).lower() == bundle_lock_file_sha]
                lock_cands = matched_locks if matched_locks else all_locks
            else:
                lock_cands = all_locks
        for lp_cand in lock_cands:
            defects.extend(
                audit_locked_formula_parity(
                    root,
                    lp_cand,
                    target_dir=root,
                    results_dir=root,
                    legacy_archives=legacy_archives,
                )
            )

    # v3.3.0: STRICT_MONOTONIC_DAG_AND_PARITY_VERIFY
    sg_for_dag: Optional[Path] = None
    if ship_gate_arg:
        sg_for_dag = Path(ship_gate_arg).resolve()
    elif verified_ship_gate_meta.get("ship_gate_path"):
        sg_for_dag = _resolve_under_root(verified_ship_gate_meta["ship_gate_path"], root)
    defects.extend(
        audit_parity_tables(root, manifest_path=frz_p, active_scope=scope_cfg_obj, sha256_file_fn=sha256_file)
    )
    defects.extend(
        audit_monotonic_dag(
            root,
            bundle_path=bundle_p,
            bundle_obj=bundle,
            ledger_path=ledger_p if ledger_p.exists() else None,
            manifest_path=frz_p,
            ship_gate_path=sg_for_dag,
            active_scope=scope_cfg_obj,
        )
    )

    # P10 Pre-Compute FORMULA_AND_DESIGN_CARD.json Gate
    design_card_author_fp = ""
    design_card_reviewer_fp = ""
    design_card_arg = getattr(args, "design_card", None)
    if design_card_arg:
        dc_p = Path(design_card_arg).resolve()
        if not dc_p.exists():
            defects.append(
                {
                    "rule": "MISSING_OR_INVALID_DESIGN_CARD",
                    "severity": "CRITICAL",
                    "detail": f"Pre-compute design card missing: {dc_p.name}",
                }
            )
        else:
            try:
                dc_obj = json.loads(dc_p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                dc_obj = None
                defects.append(
                    {
                        "rule": "MISSING_OR_INVALID_DESIGN_CARD",
                        "severity": "CRITICAL",
                        "detail": f"Invalid JSON in design card '{dc_p.name}': {exc}",
                    }
                )
            if isinstance(dc_obj, dict):
                missing_dc_fields: List[str] = []
                for req_k in DESIGN_CARD_REQUIRED_FIELDS:
                    val = dc_obj.get(req_k)
                    if val is None or (isinstance(val, (str, list, dict)) and len(val) == 0):
                        missing_dc_fields.append(req_k)
                if missing_dc_fields:
                    defects.append(
                        {
                            "rule": "MISSING_OR_INVALID_DESIGN_CARD",
                            "severity": "CRITICAL",
                            "detail": f"Design card '{dc_p.name}' missing required non-empty field(s): {missing_dc_fields}",
                        }
                    )
                else:
                    design_card_author_fp = str(dc_obj.get("author_session_fp") or "").strip()
                    design_card_reviewer_fp = str(dc_obj.get("reviewer_session_fp") or "").strip()
                    if design_card_author_fp == design_card_reviewer_fp:
                        defects.append(
                            {
                                "rule": "DESIGN_CARD_SELF_SIGNED",
                                "severity": "CRITICAL",
                                "detail": "FORMULA_AND_DESIGN_CARD.json author_session_fp equals reviewer_session_fp",
                            }
                        )
            elif dc_obj is not None:
                defects.append(
                    {
                        "rule": "MISSING_OR_INVALID_DESIGN_CARD",
                        "severity": "CRITICAL",
                        "detail": f"Design card '{dc_p.name}' must be a JSON object",
                    }
                )
    else:
        auto_dc_p = (root / "00_governance" / "FORMULA_AND_DESIGN_CARD.json").resolve()
        if auto_dc_p.is_file():
            try:
                auto_dc_obj = json.loads(auto_dc_p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                auto_dc_obj = None
            if isinstance(auto_dc_obj, dict):
                design_card_author_fp = str(auto_dc_obj.get("author_session_fp") or "").strip()
                design_card_reviewer_fp = str(auto_dc_obj.get("reviewer_session_fp") or "").strip()

    # Live Canvas-Vector Geometry Oracle across all .canvas.json manifests
    for c_lbl, c_obj in canvas_manifests:
        defects.extend(recompute_oracle.audit_canvas_manifest_vectors(c_obj, c_lbl))

    prose_blocks: List[Tuple[str, str]] = []
    if body_prose:
        prose_blocks.append(("manuscript", body_prose))
    for dlbl, dtxt in deck_files:
        prose_blocks.append((dlbl, _strip_references_section(dtxt)))

    # Zero-Unbound-Statistic Firewall across templates, compiled prose, and deck artifacts
    stat_scan_blocks: List[Tuple[str, str, bool]] = []
    if tmpl_text:
        stat_scan_blocks.append(("manuscript_template.md", _strip_references_section(tmpl_text), True))
    if compiled_text:
        stat_scan_blocks.append(("manuscript_compiled.md", _strip_references_section(compiled_text), False))
    for dlbl, dtxt in deck_files:
        stat_scan_blocks.append((dlbl, _strip_references_section(dtxt), False))
    if stat_scan_blocks:
        defects.extend(scan_unbound_raw_statistics(stat_scan_blocks, bundle.get("claims") or [], canvas_bound_vals))

    forbidden_terms = [str(t).strip() for t in (dc.get("forbidden_overclaim_terms") or []) if str(t).strip()]
    if forbidden_terms and prose_blocks:
        for blk_label, blk_text in prose_blocks:
            for term in forbidden_terms:
                rx = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])", flags=re.IGNORECASE)
                for m in rx.finditer(blk_text):
                    prefix = blk_text[max(0, m.start() - 48) : m.start()]
                    if _NEGATION_PREFIX_RE.search(prefix):
                        continue
                    line_no = blk_text[: m.start()].count("\n") + 1
                    defects.append(
                        {
                            "rule": "SCOPE_OVERCLAIM_VIOLATION",
                            "file": blk_label,
                            "line": line_no,
                            "detail": f"[{blk_label}] Term '{m.group(0)}' violates allowed_claim_scope='{scope}'",
                        }
                    )

    # Confounder fragility disclosure check
    fragile_claims = [c for c in (bundle.get("claims") or []) if isinstance(c, dict) and bool(c.get("confounder_fragile"))]
    bundle_fragile = bool((bundle.get("confounder_stress") or {}).get("confounder_fragile")) or bool(fragile_claims)
    if bundle_fragile and prose_blocks:
        combined_pub = "\n".join(blk_t for _, blk_t in prose_blocks)
        indep_rx = re.compile(
            r"\b(?:confounder[- ]independent|independent\s+of\s+confounders|robust\s+to\s+confounders|"
            r"unconfounded|robust\s+after\s+adjustment)\b",
            re.IGNORECASE,
        )
        disclose_rx = re.compile(
            r"(?:\b(?:confound\w*|attenuat\w*|fragil\w*|batch\s+separation|collinear\w*|adjusted\s+p|"
            r"covariate|sensitivity|limitation)\b|混杂|衰减|共线性)",
            re.IGNORECASE,
        )
        asserts_indep = False
        for m in indep_rx.finditer(combined_pub):
            pfx = combined_pub[max(0, m.start() - 48) : m.start()]
            if not _NEGATION_PREFIX_RE.search(pfx):
                asserts_indep = True
                break
        if asserts_indep or not disclose_rx.search(combined_pub):
            defects.append(
                {
                    "rule": "UNDISCLOSED_CONFOUNDER_FRAGILITY",
                    "severity": "CRITICAL",
                    "detail": "Confounder-fragile claim/bundle lacks caveat disclosure or asserts confounder independence in public artifacts",
                }
            )

    defects.extend(_check_post_hoc_rebuttal_disguise(bundle.get("claims") or [], tmpl_text, compiled_text))

    # Check 3: Mandatory Null / Negative-Result Non-Omission
    nulls = bundle.get("negative_and_null_findings") or []
    check_binding_presence = bool(tmpl_text or manifest is not None or deck_files)
    combined_prose_for_nulls = "\n".join([t for _, t in prose_blocks])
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
                    "detail": f"Mandatory null finding {fid} (CLAIM:{cid_ref}) omitted from manuscript template/manifest/deck",
                }
            )
        req_kw = [str(k).strip() for k in (nf.get("required_keywords") or []) if str(k).strip()]
        if combined_prose_for_nulls and req_kw:
            body_low = combined_prose_for_nulls.lower()
            missing_kw = [k for k in req_kw if k.lower() not in body_low]
            if missing_kw:
                defects.append(
                    {
                        "rule": "MANDATORY_NULL_KEYWORD_OMITTED",
                        "detail": f"Mandatory null finding {fid} missing required keywords in prose/deck: {missing_kw}",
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
    if defect_tickets_text:
        privacy_targets.append(("defect_tickets.json", defect_tickets_text))
    privacy_targets.extend(deck_files)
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

    # Check 5: Public Display Vocabulary Firewall & Superseded Identifier Guard
    public_targets: List[Tuple[str, str]] = []
    if manifest_text:
        public_targets.append(("wenshu_manifest.json", manifest_text))
    if tmpl_text:
        public_targets.append(("manuscript_template.md", tmpl_text))
    if compiled_text:
        public_targets.append(("manuscript_compiled.md", compiled_text))
    fig_assets = bundle.get("figure_assets") or []
    if isinstance(fig_assets, list) and fig_assets:
        public_targets.append(("bundle.figure_assets", json.dumps(fig_assets, ensure_ascii=False)))
    if isinstance(curated_mods, list) and curated_mods:
        pub_mod_lines = [
            " ".join(
                str(m.get(k) or "")
                for k in ("module_name", "display_label", "omission_reason", "absent_genes_reason", "biological_omission_reason")
                if isinstance(m, dict)
            )
            for m in curated_mods
        ]
        public_targets.append(("bundle.curated_modules_provenance", "\n".join(pub_mod_lines)))
    public_targets.extend(deck_files)

    for label, content in public_targets:
        for jh in scan_public_jargon_lines(content.splitlines(), label):
            defects.append(
                {
                    "rule": "PUBLIC_INTERNAL_JARGON_LEAK",
                    "severity": "HIGH",
                    "file": label,
                    "line": jh["line"],
                    "detail": f"Internal audit token '{jh['match']}' ({jh['token_tag']}) leaked into public artifact",
                }
            )
        if superseded_ids:
            for sid in superseded_ids:
                srx = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(sid)}(?![A-Za-z0-9_])")
                for m in srx.finditer(content):
                    prefix = content[max(0, m.start() - 48) : m.start()]
                    if _SUPERSEDED_CONTEXT_RE.search(prefix) or _NEGATION_PREFIX_RE.search(prefix):
                        continue
                    line_no = content[: m.start()].count("\n") + 1
                    defects.append(
                        {
                            "rule": "SUPERSEDED_IDENTIFIER_LEAK",
                            "severity": "HIGH",
                            "file": label,
                            "line": line_no,
                            "detail": f"Superseded identifier '{sid}' referenced in active public artifact",
                        }
                    )

    emit_seal_arg = getattr(args, "emit_release_seal", None)
    allow_same_sess = bool(getattr(args, "allow_same_session_preflight", False))
    sealer_cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    sealer_pcid = os.environ.get("ANTIGRAVITY_PARENT_CONVERSATION_ID", "").strip()
    if emit_seal_arg and not allow_same_sess:
        author_fp = str((bundle.get("producer") or {}).get("author_session_fp") or "").strip()
        author_parent_fp = str((bundle.get("producer") or {}).get("author_parent_session_fp") or "").strip()
        valid_author_fp = bool(author_fp and _HEX64_RE.match(author_fp))
        if not valid_author_fp:
            defects.append(
                {
                    "rule": "MISSING_BUNDLE_AUTHOR_SESSION_FP",
                    "severity": "CRITICAL",
                    "detail": "Bundle producer.author_session_fp is empty or not a 64-char lowercase hex SHA-256 fingerprint; refusing to issue gewu.release_seal.v2.0",
                }
            )
        valid_dc_author_fp = bool(design_card_author_fp and _HEX64_RE.match(design_card_author_fp))
        if valid_dc_author_fp and valid_author_fp and author_fp != design_card_author_fp:
            defects.append(
                {
                    "rule": "DESIGN_CARD_AUTHOR_FP_MISMATCH",
                    "severity": "CRITICAL",
                    "detail": "Bundle producer.author_session_fp diverges from locked FORMULA_AND_DESIGN_CARD.json author_session_fp",
                }
            )
        if not sealer_cid:
            defects.append(
                {
                    "rule": "MISSING_RUNTIME_CONVERSATION_ID",
                    "severity": "CRITICAL",
                    "detail": "ANTIGRAVITY_CONVERSATION_ID environment variable is required to issue gewu.release_seal.v2.0",
                }
            )
        else:
            sealer_fp = session_fp(sealer_cid)
            sealer_parent_fp = session_fp(sealer_pcid) if sealer_pcid else ""
            agent_role = (os.environ.get("GEWU_AGENT_ROLE") or os.environ.get("ANTIGRAVITY_AGENT_NAME") or "").strip().lower()
            is_auditor_role = any(k in agent_role for k in ("inquisitor", "prosecutor", "steward", "auditor", "reviewer"))
            forbidden_sealer_fps = {
                fp for fp in (author_fp, design_card_author_fp, design_card_reviewer_fp) if fp
            }
            forbidden_parent_fps = {
                fp for fp in (author_fp, author_parent_fp, design_card_author_fp) if fp
            }
            if sealer_fp in forbidden_sealer_fps:
                defects.append(
                    {
                        "rule": "SAME_SESSION_SELF_CERTIFICATION",
                        "severity": "CRITICAL",
                        "detail": "COSPLAY_VERDICT_FORBIDDEN: sealer ANTIGRAVITY_CONVERSATION_ID matches bundle author or locked design-card author/reviewer session fingerprint",
                    }
                )
            elif sealer_parent_fp and not is_auditor_role and sealer_parent_fp in forbidden_parent_fps:
                defects.append(
                    {
                        "rule": "SAME_SESSION_SELF_CERTIFICATION",
                        "severity": "CRITICAL",
                        "detail": "COSPLAY_VERDICT_FORBIDDEN: non-auditor child worker shares parent conversation tree with bundle/design-card author",
                    }
                )

    # P10 Fresh-Eyes Multi-Round Reviewer Fatigue Cap (reviewer_round > 3)
    reviewer_round = int(getattr(args, "reviewer_round", 1) or 1)
    logic_verdict_arg = getattr(args, "logic_audit_verdict", None)
    if reviewer_round > 3:
        author_fps = {
            x for x in (
                str((bundle.get("producer") or {}).get("author_session_fp") or "").strip(),
                design_card_author_fp,
            )
            if x
        }
        prior_reviewer_fps = {
            x for x in (
                session_fp(sealer_cid) if sealer_cid else "",
                design_card_reviewer_fp,
            )
            if x
        }
        if not logic_verdict_arg:
            defects.append(
                {
                    "rule": "REVIEWER_FATIGUE_FRESH_EYES_REQUIRED",
                    "severity": "CRITICAL",
                    "detail": (
                        f"reviewer_round={reviewer_round} > 3 requires an independent --logic-audit-verdict "
                        "from a fresh session distinct from author and iterative reviewer"
                    ),
                }
            )
        else:
            lv_p = Path(logic_verdict_arg).resolve()
            if not lv_p.exists():
                defects.append(
                    {
                        "rule": "REVIEWER_FATIGUE_FRESH_EYES_REQUIRED",
                        "severity": "CRITICAL",
                        "detail": f"Logic audit verdict file missing: {lv_p.name}",
                    }
                )
            else:
                lv_raw = lv_p.read_text(encoding="utf-8", errors="replace").strip()
                lv_fp = ""
                lv_status = ""
                lv_iter_fp = ""
                if lv_p.suffix.lower() == ".json" or lv_raw.startswith("{"):
                    try:
                        lv_obj = json.loads(lv_raw)
                        if isinstance(lv_obj, dict):
                            lv_fp = str(lv_obj.get("logic_audit_session_fp") or "").strip()
                            lv_status = str(lv_obj.get("status") or lv_obj.get("verdict") or lv_obj.get("tier") or "").strip()
                            lv_iter_fp = str(lv_obj.get("iterative_reviewer_session_fp") or lv_obj.get("reviewer_session_fp") or "").strip()
                    except json.JSONDecodeError:
                        lv_fp = ""
                else:
                    m_lfp = re.search(r"logic_audit_session_fp\s*[:=]\s*`?([A-Za-z0-9._-]+)`?", lv_raw, re.IGNORECASE)
                    if m_lfp:
                        lv_fp = m_lfp.group(1).strip()
                    m_irfp = re.search(r"iterative_reviewer_session_fp\s*[:=]\s*`?([A-Za-z0-9._-]+)`?", lv_raw, re.IGNORECASE)
                    if m_irfp:
                        lv_iter_fp = m_irfp.group(1).strip()
                    v_sec = _extract_verdict_section(lv_raw)
                    for cand_st in ("REJECTED", "INADMISSIBLE", "ADMISSIBLE", "CLEAN", "LOGIC-AUDIT-CLEAN", "STATIC-CLEAN", "CLAIMS-VERIFIED"):
                        if re.search(rf"\b{re.escape(cand_st)}\b", v_sec, re.IGNORECASE):
                            lv_status = cand_st
                            break
                if lv_iter_fp:
                    prior_reviewer_fps.add(lv_iter_fp)
                ok_statuses = {"CLEAN", "ADMISSIBLE", "LOGIC-AUDIT-CLEAN", "STATIC-CLEAN", "CLAIMS-VERIFIED"}
                if not lv_fp or lv_status.upper() not in ok_statuses:
                    defects.append(
                        {
                            "rule": "REVIEWER_FATIGUE_FRESH_EYES_REQUIRED",
                            "severity": "CRITICAL",
                            "detail": (
                                f"Logic audit verdict '{lv_p.name}' must provide a valid logic_audit_session_fp "
                                f"and CLEAN/ADMISSIBLE status (got status='{lv_status or 'MISSING'}')"
                            ),
                        }
                    )
                elif lv_fp in author_fps or lv_fp in prior_reviewer_fps:
                    defects.append(
                        {
                            "rule": "REVIEWER_FATIGUE_FRESH_EYES_REQUIRED",
                            "severity": "CRITICAL",
                            "detail": (
                                "Logic audit verdict logic_audit_session_fp is not distinct from "
                                "author_session_fp and reviewer_session_fp"
                            ),
                        }
                    )

    # P12-9(b) Premature Defect Ticket Closure Check (ticket closure timestamp vs final verdict mtime)
    gov_dir_p12 = (root / "00_governance").resolve()
    if gov_dir_p12.is_dir():
        ticket_tsvs = sorted(
            p for p in gov_dir_p12.iterdir()
            if p.is_file() and "defect_tickets" in p.name.lower() and p.suffix.lower() == ".tsv"
        )
        verdict_mtimes: List[float] = []
        if logic_verdict_arg:
            lv_p_chk = Path(logic_verdict_arg).resolve()
            if lv_p_chk.is_file():
                verdict_mtimes.append(lv_p_chk.stat().st_mtime)
        for vc in bundle.get("verdict_certificates") or []:
            if isinstance(vc, dict):
                vc_rel = str(vc.get("path") or "").strip()
                if vc_rel:
                    vp_disk = _resolve_under_root(vc_rel, root)
                    if vp_disk.is_file():
                        verdict_mtimes.append(vp_disk.stat().st_mtime)
        if ticket_tsvs and verdict_mtimes:
            verdict_mtime = max(verdict_mtimes)
            closed_states = {"CLOSED", "RESOLVED", "FIXED", "VERIFIED", "DONE", "CLOSED_VERIFIED", "RESOLVED_VERIFIED"}
            ts_priority = ("closed_at", "closed_at_utc", "resolved_at", "resolved_at_utc", "updated_at", "updated_at_utc")
            for tsv_p in ticket_tsvs:
                try:
                    raw_lines = [
                        ln for ln in tsv_p.read_text(encoding="utf-8", errors="replace").splitlines()
                        if ln.strip() and not ln.lstrip().startswith("#")
                    ]
                except OSError:
                    raw_lines = []
                if not raw_lines:
                    continue
                reader = csv.DictReader(raw_lines, delimiter="\t")
                cols = list(reader.fieldnames or [])
                rows_t = list(reader)
                if not cols or not rows_t:
                    continue
                col_by_low = {c.strip().lower(): c for c in cols if c}
                status_col = col_by_low.get("status") or col_by_low.get("ticket_status")
                if not status_col:
                    continue
                round_col = col_by_low.get("round") or col_by_low.get("review_round") or col_by_low.get("audit_round")
                ts_cols = [col_by_low[k] for k in ts_priority if k in col_by_low]
                if round_col:
                    parsed_rounds = [(r, _parse_round_num(str(r.get(round_col) or ""))) for r in rows_t]
                    valid_rnums = [rn for _, rn in parsed_rounds if rn is not None]
                    if valid_rnums:
                        max_r = max(valid_rnums)
                        target_rows = [r for r, rn in parsed_rounds if rn == max_r]
                        round_lbl = f"round={max_r}"
                    else:
                        target_rows = rows_t
                        round_lbl = "all rows"
                else:
                    target_rows = rows_t
                    round_lbl = "all rows"
                closed_rows = [
                    r for r in target_rows
                    if str(r.get(status_col) or "").strip().upper() in closed_states
                ]
                if not closed_rows:
                    continue
                tsv_mtime = tsv_p.stat().st_mtime
                closed_ts_vals: List[float] = []
                for cr in closed_rows:
                    row_ts: Optional[float] = None
                    for tc in ts_cols:
                        row_ts = _parse_iso_ts_utc(str(cr.get(tc) or ""))
                        if row_ts is not None:
                            break
                    closed_ts_vals.append(row_ts if row_ts is not None else tsv_mtime)
                latest_closed_ts = max(closed_ts_vals)
                if latest_closed_ts < verdict_mtime - 1.0:
                    defects.append(
                        {
                            "rule": "PREMATURE_DEFECT_TICKET_CLOSURE",
                            "severity": "HIGH",
                            "file": _rel_label(tsv_p, root),
                            "detail": (
                                f"Defect tickets in '{tsv_p.name}' ({round_lbl}) were marked closed "
                                f"(ts={latest_closed_ts:.1f}) prior to final tribunal/logic verdict "
                                f"finalization (verdict_mtime={verdict_mtime:.1f})"
                            ),
                        }
                    )

    emit_tickets_arg = getattr(args, "emit_defect_tickets", None)
    if emit_tickets_arg and defects:
        et_p = Path(emit_tickets_arg).resolve()
        tickets_out: List[Dict[str, Any]] = []
        now_utc = _utc_now_iso()
        for idx, d in enumerate(defects, start=1):
            rule_nm = str(d.get("rule") or "")
            if "OVERCLAIM" in rule_nm or str(d.get("category") or "") == "OVERCLAIM" or "DISGUISED" in rule_nm or "CONFOUNDER_FRAGILITY" in rule_nm:
                cat = "OVERCLAIM"
            elif "CITATION" in rule_nm or "RETRACTION" in rule_nm:
                cat = "CITATION_ENTAILMENT"
            else:
                cat = "SOURCE_DATA_MISMATCH"
            tickets_out.append(
                {
                    "ticket_id": f"TKT-{idx:03d}",
                    "source_pillar": "gewu",
                    "target_pillar": "wenshu",
                    "severity": str(d.get("severity") or "HIGH"),
                    "category": cat,
                    "claim_id": d.get("claim_id"),
                    "evidence_path": str(d.get("file") or _rel_label(bundle_p, root)),
                    "blocking": True,
                    "status": "OPEN",
                    "created_at_utc": now_utc,
                    "detail": str(d.get("detail") or rule_nm),
                }
            )
        ticket_bundle: Dict[str, Any] = {
            "schema_version": DEFECT_TICKET_SCHEMA,
            "created_at_utc": now_utc,
            "project_id": str(bundle.get("project_id") or root.name),
            "tickets": tickets_out,
        }
        ticket_bundle["ticket_bundle_sha256"] = canonical_payload_sha256(ticket_bundle, "ticket_bundle_sha256")
        et_p.parent.mkdir(parents=True, exist_ok=True)
        et_p.write_text(json.dumps(ticket_bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    passed = len(defects) == 0
    report: Dict[str, Any] = {
        "status": "EVIDENCE-BOUND" if passed else "REJECTED",
        "tier": "CLAIMS-VERIFIED" if passed else "REJECTED",
        "allowed_claim_scope": scope,
        "claims_total": len(bundle_claim_ids),
        "claims_used_count": len(claims_used),
        "mandatory_nulls_checked": sum(1 for n in nulls if n.get("mandatory_disclosure")),
        "canvas_manifests_verified": len(canvas_manifests),
        "defect_count": len(defects),
        "defects": defects,
    }
    if emit_seal_arg and passed:
        seal_p = Path(emit_seal_arg).resolve()
        seal_obj: Dict[str, Any] = {
            "schema_version": RELEASE_SEAL_SCHEMA,
            "status": "RELEASE-SEALED",
            "created_at_utc": _utc_now_iso(),
            "project_id": str(bundle.get("project_id") or root.name),
            "bundle_sha256": expected_b_sha,
            "claims_ledger_sha256": str(bundle.get("claims_ledger_sha256") or ""),
            "author_session_fp": str((bundle.get("producer") or {}).get("author_session_fp") or ""),
            "sealer_session_fp": session_fp(sealer_cid) if sealer_cid else "",
            "same_session_preflight_override": allow_same_sess,
            "claims_total": len(bundle_claim_ids),
            "claims_used_count": len(claims_used),
            "canvas_manifests_verified": len(canvas_manifests),
            "ship_gate_status": verified_ship_gate_meta.get("ship_gate_status", ""),
            "ship_gate_sha256": verified_ship_gate_meta.get("ship_gate_sha256", ""),
            "ship_gate_path": verified_ship_gate_meta.get("ship_gate_path", ""),
            "static_clean_disclaimer": STATIC_CLEAN_DISCLAIMER,
        }
        seal_obj["seal_sha256"] = canonical_payload_sha256(seal_obj, "seal_sha256")
        seal_p.parent.mkdir(parents=True, exist_ok=True)
        seal_p.write_text(json.dumps(seal_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        report["release_seal_path"] = str(seal_p)
        report["release_seal_sha256"] = seal_obj["seal_sha256"]
        report["release_status"] = "RELEASE-SEALED"
    _write_json_out(report, args.output)
    return 0 if passed else 1
