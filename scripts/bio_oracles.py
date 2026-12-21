#!/usr/bin/env python3
"""
bio_oracles.py — Biology-Aware Statistical, Mechanistic & Cross-Round Forensics
for Gewu (格物) v3.0 (100% Python 3.9+ standard library).

Catches real biological and statistical failure modes observed in wet-lab /
computational collaborations:
  Table Oracles:
    - SINGLE_SUBJECT_DOMINATED
    - LOW_STRATUM_CELL_COLLAPSE
    - SMALL_DENOMINATOR_RATIO
    - LABEL_MARKER_CONTRADICTION
    - MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK
  Code Oracles:
    - TRANS_LIGAND_SAME_CELL_MISINTERPRETATION
    - PSEUDO_DETERMINISTIC_NMF_STABILITY
    - SILENT_COXPHF_FALLBACK
    - ASSAY_PANEL_COVERAGE_UNCHECKED
  Cross-Round Anti-Shrinkage Diff:
    - SILENT_COHORT_N_SHRINKAGE
    - SILENT_ENDPOINT_SHRINKAGE
    - SILENT_METHOD_SWITCH
  Visual Intent Auto-Inference:
    - infer_visual_intent_hints() -> Danqing recipe_id recommendations
"""
from __future__ import annotations

import csv
import math
from pathlib import Path
import re
import statistics
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


_SKIP_DIR_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "00_governance",
    "venv",
    ".venv",
}
_ARCHIVED_DIR_RE = re.compile(
    r"^(?:99_archive_superseded|99_archive(?:_.*)?|archive_.*|SUPERSEDED_ARCHIVED.*)$",
    re.IGNORECASE,
)

_DEFAULT_TRANS_LIGANDS = {
    "EFNB1",
    "EFNB2",
    "EFNB3",
    "EFNA1",
    "EFNA5",
    "DLL1",
    "DLL4",
    "JAG1",
    "JAG2",
    "CD274",
    "PDCD1LG2",
    "CD80",
    "CD86",
    "LGALS9",
    "FASLG",
}


def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in {"na", "nan", "none", "null", "inf", "-inf", "not_evaluable"}:
        return None
    try:
        x = float(s)
        return None if (math.isnan(x) or math.isinf(x)) else x
    except ValueError:
        return None


def _read_delimited(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    delim = "\t" if path.suffix.lower() in {".tsv", ".txt"} else ","
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            fields = [str(f).strip() for f in (reader.fieldnames or []) if f is not None]
            rows = list(reader)
            return fields, rows
    except Exception:
        return [], []


def _iter_files(root: Path, suffixes: Set[str]) -> List[Path]:
    out: List[Path] = []
    if not root.exists():
        return out
    if root.is_file():
        return [root] if root.suffix.lower() in suffixes else []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(
            part in _SKIP_DIR_NAMES or part.startswith(".") or _ARCHIVED_DIR_RE.match(part)
            for part in p.relative_to(root).parts[:-1]
        ):
            continue
        if p.suffix.lower() in suffixes:
            out.append(p)
    return out


def _bh_adjust(pvals: Sequence[float]) -> List[float]:
    """Exact stdlib Benjamini-Hochberg step-up FDR adjustment."""
    n = len(pvals)
    if n == 0:
        return []
    indexed = sorted(enumerate(pvals), key=lambda x: x[1])
    out = [1.0] * n
    running = 1.0
    for rank_rev in range(n, 0, -1):
        orig_i, p = indexed[rank_rev - 1]
        adj = min(running, p * n / float(rank_rev))
        running = min(1.0, max(0.0, adj))
        out[orig_i] = running
    return out


_NON_GENE_NAME_TOKENS = {
    "MEM", "MEMB", "CELL", "CELLS", "ALL", "HIGH", "LOW", "POST", "PRE", "TME", "HCC",
    "PBMC", "AXIS", "SIG", "SCORE", "PURE", "MIXED", "UNSWITCHED", "SWITCHED", "NAIVE",
    "MATURE", "STRESS", "PROLIF", "INFLAM", "CLASSIC", "CLASSICAL", "EFFECTOR", "MEMORY",
    "TUMOR", "NORMAL", "BLOOD", "LINEAGE", "PANEL", "MOD", "MODULE", "PATHWAY", "GROUP",
    "ARM", "CTRL", "CONTROL", "RATIO", "INDEX", "DELTA", "DIFF", "GLOBAL", "LOCAL", "TOTAL",
    "MEAN", "MEDIAN", "SBRT", "ICB", "OS", "EFS", "PFS", "DFS", "RFS", "TFS", "TRB", "TCR",
    "BCR", "RNA", "DNA", "UMI", "QC", "CLR", "FDR", "AUC", "ROC", "HR", "OR", "SD", "SE",
    "NK", "NK1", "NK2", "NK3", "NKT", "DC", "CDC", "PDC", "MONO", "MACRO", "MAC", "TAM",
    "TREG", "TFH", "TH1", "TH2", "TH17", "DN1", "DN2", "ABC", "ASC", "PLASMA", "MYELOID",
    "LYMPHOID", "IMMUNE", "STROMA", "EPITHELIAL", "ENDOTHELIAL", "FIBROBLAST", "BCELL",
    "TCELL", "CD4", "CD8", "INT", "NON", "SUB", "CLUSTER", "STATE", "TYPE", "SUBTYPE",
    "COHORT", "PUBLIC", "EXTERNAL", "DISCOVERY", "VALIDATION", "PRIMARY", "SECONDARY",
    "EXPLORATORY", "TARGET", "PROGRAM", "SIGNATURE", "RESCUE", "SHIELD", "WAVE", "COUP",
    "DISC", "COUPLED", "DECOUPLED", "COUP18", "DISC8", "TWO", "HIT", "GAP", "POOL", "BATCH",
    "ISG", "IFN", "IFNA", "IFNB", "IFNG", "PAN", "CYTOX", "EXHAUST", "QUIESCENT", "ADAPTIVE",
    "ACTIVATED", "TRANSITIONAL", "FOLLICULAR", "EXTRAFOLLICULAR", "MARGINAL", "ZONE", "LIKE",
    "VISIUM", "CODEX", "XENIUM", "COSMX", "FLEX", "NANOSTRING", "BULK", "SCRNA", "SNRNA",
    "TLS", "DUAL", "BURST", "CHEMOKINE", "PANLEUK", "WHOLEPBMC", "COMP", "PLAN", "PLANA", "PLANB",
}

_EPONYMOUS_GENE_ALIAS_MAP = {
    "igmd": {"IGHD", "IGHM"},
    "igm": {"IGHM"},
    "igd": {"IGHD"},
    "igg": {"IGHG1"},
    "iga": {"IGHA1"},
    "pdl1": {"CD274"},
    "pd1": {"PDCD1"},
    "tim3": {"HAVCR2"},
    "mhcii": {"HLA-DRA", "HLA-DRB1", "HLA-DQA1", "HLA-DQB1", "HLA-DPA1", "HLA-DPB1"},
    "mhc-ii": {"HLA-DRA", "HLA-DRB1", "HLA-DQA1", "HLA-DQB1", "HLA-DPA1", "HLA-DPB1"},
}

_EPONYMOUS_FAMILY_ALIASES = {"mhcii", "mhc-ii"}


def _extract_eponymous_genes_detailed(feature_name: str) -> Tuple[Set[str], Set[str]]:
    """Return (exact_eponymous_genes, family_alias_genes) embedded in a signature name."""
    exact_genes: Set[str] = set()
    family_genes: Set[str] = set()
    raw = str(feature_name or "").strip()
    if not raw:
        return exact_genes, family_genes
    # v3.3.0: Composite gene-count signatures (e.g. ISG9_9g, CD8_Burst_6g) are not single HGNC gene symbols
    composite_count_code: Optional[str] = None
    m_comp = re.match(r"(?i)^([A-Za-z]+)(\d+)[_-](\d+)g\b", raw)
    if m_comp and m_comp.group(2) == m_comp.group(3):
        composite_count_code = (m_comp.group(1) + m_comp.group(2)).upper()
    for tok in re.split(r"[^A-Za-z0-9-]+", raw):
        if not tok:
            continue
        low = tok.lower()
        if low in _EPONYMOUS_GENE_ALIAS_MAP:
            if low in _EPONYMOUS_FAMILY_ALIASES:
                family_genes.update(_EPONYMOUS_GENE_ALIAS_MAP[low])
            else:
                exact_genes.update(_EPONYMOUS_GENE_ALIAS_MAP[low])
            continue
        if re.match(r"(?i)^igmd$", tok):
            exact_genes.update({"IGHD", "IGHM"})
            continue
        up = tok.upper()
        if up in _NON_GENE_NAME_TOKENS:
            continue
        if composite_count_code and up == composite_count_code:
            continue
        if re.match(r"^\d+G$", up):
            continue
        if re.match(r"^[A-Z][A-Z0-9-]{2,11}$", tok) and (any(ch.isdigit() for ch in tok) or len(tok) <= 6):
            if re.match(r"^(?:GSE\d+|TCGA|ZENODO\d+|HRA\d+|PRJNA\d+|FAM[A-Z0-9]+|AXIS\d+|TIER\d+|FACTOR\d+|GEP\d+|CL\d+|C\d+D\d+|ZAK\d+)$", up):
                continue
            exact_genes.add(up)
    return exact_genes, family_genes


def _extract_eponymous_genes(feature_name: str) -> Set[str]:
    """Parse explicit gene symbols embedded in a signature/feature name (e.g. GPR183_IgMD_MemB)."""
    exact_g, fam_g = _extract_eponymous_genes_detailed(feature_name)
    return exact_g | fam_g


def _gene_matches_set(gene: str, gene_set: Set[str]) -> bool:
    """Exact match or gene-family prefix match (e.g. NR4A -> NR4A1/NR4A2)."""
    if gene in gene_set:
        return True
    if len(gene) >= 3 and gene[-1].isalpha():
        for cand in gene_set:
            if cand.startswith(gene) and len(cand) > len(gene) and cand[len(gene)].isdigit():
                return True
    return False


_CONDEMNED_TAG_RE = re.compile(
    r"(?i)(?:^|_|\b)(?:exclude_[a-z0-9_]*|excluded|qc_artifact|qc_fail(?:ed)?|low_?umi|doublet|damaged|"
    r"filtered_residual|condemned|swapped|quarantine|artifact_cluster|debris)(?:$|_|\b)"
)
_EXCLUDED_ROW_STATUS_RE = re.compile(
    r"(?i)\b(?:excluded|dropped|filtered|quarantined|condemned|removed|not_evaluable|sparse_not_evaluable|exploratory_sparse|fail|failed|reject|rejected)\b"
)
_SPARSE_DECLARED_STATUS_RE = re.compile(
    r"(?i)(?:^|_|\b)(?:sparse_not_evaluable[a-z0-9_]*|not_evaluable[a-z0-9_]*|exploratory_sparse[a-z0-9_]*|"
    r"residual[a-z0-9_]*|filtered[a-z0-9_]*|excluded[a-z0-9_]*|dropped|quarantined|condemned|removed|fail|failed|reject|rejected)(?:$|_|\b)"
)

# Orthogonal lineage contamination pairs: (pure_target_regex, forbidden_source_regex)
_ORTHOGONAL_COMPARTMENT_RULES: Sequence[Tuple[re.Pattern[str], re.Pattern[str], str]] = (
    (
        re.compile(r"(?i)^(?:mono(?:cyte)?_?classical|classical_?mono|cd14_?mono)$"),
        re.compile(r"(?i)(?:^|_|\b)(?:cdc[12]?|pdc|dc[123]?|dendritic|mk|megakaryo|platelet|nkt|nk\d*|b_cell|t_cell|plasma|int(?:ermediate)?_?mono|non_?classical|cd16_?mono|epithelial)(?:$|_|\b)"),
        "Mono_Classical",
    ),
    (
        re.compile(r"(?i)^(?:cd8_?effector|conv(?:entional)?_?cd8|ab_?cd8|cd8_?t_?only|cd8_?alpha_?beta)$"),
        re.compile(r"(?i)(?:^|_|\b)(?:nkt|nk_?cell|nk\d|gdt|gamma_?delta|cd4|mono|myeloid|b_cell|dc|plasma|mk)(?:$|_|\b)"),
        "CD8_Effector",
    ),
    (
        re.compile(r"(?i)^(?:b_?naive(?:_?transitional)?|naive_?b|unswitched_?b)$"),
        re.compile(r"(?i)(?:^|_|\b)(?:swmem|switched_?mem|class_?switched|plasma|asc|plasmablast|t_cell|nk|mono|myeloid|dc)(?:$|_|\b)"),
        "B_Naive",
    ),
    (
        re.compile(r"(?i)^(?:dc_?all|dendritic_?all|myeloid_?dc)$"),
        re.compile(r"(?i)(?:^|_|\b)(?:t_cell|nk|b_cell|plasma|mk|platelet|epithelial|fibroblast)(?:$|_|\b)"),
        "DC_All",
    ),
    (
        re.compile(r"(?i)^(?:epithelial_?only|hepatocyte_?only|tumor_?only)$"),
        re.compile(r"(?i)(?:^|_|\b)(?:pbmc|blood|plasma|immune|cd45|t_cell|b_cell|nk|mono|macrophage|dc)(?:$|_|\b)"),
        "Epithelial_Only",
    ),
    (
        re.compile(r"(?i)^(?:pbmc_?only|blood_?only|immune_?only)$"),
        re.compile(r"(?i)(?:^|_|\b)(?:tumor_?tissue|normal_?liver|epithelial|hepatocyte|fibroblast|endothelial|cholangiocyte)(?:$|_|\b)"),
        "Immune_Only",
    ),
)


# ---------------------------------------------------------------------------
# v3.3.0: Small-N Asymptotic Zero-P & Ledger/Separation Invariants
# ---------------------------------------------------------------------------

_SMALL_N_COL_CANDS = (
    "n_paired_patients", "n_patients", "n_subjects", "n_samples", "n_paired", "n_valid", "sample_size", "n",
)
_CORR_P_COL_RE = re.compile(r"(?i)^(?:p_?spearman|spearman_?p|p_?kendall|kendall_?p|p_?corr|corr_?p|p_?rank)$")
_GEN_P_COL_RE = re.compile(r"(?i)^(?:p_?value|pval|p_?raw|p_?wilcoxon(?:_paired)?)$")
_CORR_STAT_COL_RE = re.compile(r"(?i)(?:spearman|kendall|\brho\b|tau_b|corr)")


def audit_small_n_asymptotic_zero_p(
    rows: Sequence[Dict[str, Any]],
    cols: Sequence[str],
    rel: str,
) -> List[Dict[str, Any]]:
    """Flag N <= 10 rows with P == 0.0 or correlation P < 2 / N! exact two-sided permutation bound."""
    defects: List[Dict[str, Any]] = []
    if not rows or not cols:
        return defects
    low_map = {c.lower(): c for c in cols}
    n_col = next((low_map[k] for k in _SMALL_N_COL_CANDS if k in low_map), None)
    if not n_col:
        return defects
    has_corr_stat = any(_CORR_STAT_COL_RE.search(c) for c in cols)
    p_cols = [c for c in cols if _CORR_P_COL_RE.match(c) or _GEN_P_COL_RE.match(c)]
    if not p_cols:
        return defects
    for idx, r in enumerate(rows, start=2):
        nv = _to_float(r.get(n_col))
        if nv is None or nv < 2 or nv > 10 or abs(nv - round(nv)) > 1e-6:
            continue
        n_int = int(round(nv))
        exact_lb = 2.0 / float(math.factorial(n_int))
        for pc in p_cols:
            pv = _to_float(r.get(pc))
            if pv is None or pv < 0.0:
                continue
            is_corr_p = bool(_CORR_P_COL_RE.match(pc)) or (has_corr_stat and bool(_GEN_P_COL_RE.match(pc)))
            if pv == 0.0 or (is_corr_p and pv < exact_lb * 0.995):
                defects.append(
                    {
                        "rule": "SMALL_N_ASYMPTOTIC_ZERO_P",
                        "severity": "CRITICAL",
                        "file": rel,
                        "row": idx,
                        "column": pc,
                        "n_units": n_int,
                        "p_value": pv,
                        "exact_perm_lower_bound": round(exact_lb, 6),
                        "detail": (
                            f"Row {idx} in '{rel}' has {n_col}={n_int} (<=10) with {pc}={pv:.6g} "
                            f"below exact two-sided permutation lower bound 2/{n_int}! = {exact_lb:.6g} "
                            "(asymptotic zero-P artifact corrupts downstream BH-FDR)."
                        ),
                    }
                )
    return defects


_SCALE_TOKEN_RE = re.compile(
    r"(?i)(?:^|_|\b)(pooled_?60|pooled|within_?pb2_?n?26|within_?pb2|within_?tp(?:_?3m)?|raw_?scale|unit_?sd|z_?score|zscore|rank_?norm)(?:$|_|\b)"
)
_ENDPOINT_TOKEN_RE = re.compile(
    r"(?i)(?:^|_|\b)(efs|os|pfs|rfs|dfs|cscf|cf|cancer_?fail|non_?cancer|nonc|non_?pd)(?:$|_|\b)"
)
_ALIAS_SUFFIX_RE = re.compile(r"(?i)_(?:unitsd|unit_sd|zscore|z|scaled|std|standardized|norm)$")


def audit_ledger_and_separation_invariants(
    rows: Sequence[Dict[str, Any]],
    cols: Sequence[str],
    rel: str,
    *,
    path: Optional[Path] = None,
    project_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Enforce v3.3.0 ledger SUPPORTED/FDR/dual-scale/P05-P95 and BH separation/duplicate-predictor invariants."""
    defects: List[Dict[str, Any]] = []
    if not rows or not cols:
        return defects
    low_map = {c.lower(): c for c in cols}

    # --- Part 1: Claims Ledger checks (claim_id + status) ---
    cid_col = low_map.get("claim_id")
    status_col = low_map.get("status")
    if cid_col and status_col:
        fdr_col = next((low_map[k] for k in ("bh_fdr", "fdr", "q_value", "padj", "adj_p") if k in low_map), None)
        ci_lo_col = next((low_map[k] for k in ("ci_lo95", "ci_low95", "ci_lower_95") if k in low_map), None)
        ci_hi_col = next((low_map[k] for k in ("ci_hi95", "ci_high95", "ci_upper_95") if k in low_map), None)
        metric_col = next((low_map[k] for k in ("metric", "metric_col", "feature") if k in low_map), None)
        note_col = next((low_map[k] for k in ("note", "notes", "comment", "description") if k in low_map), None)
        src_col = next((low_map[k] for k in ("source_table", "source_file", "table") if k in low_map), None)

        dual_scale_buckets: Dict[Tuple[str, str], Dict[str, Tuple[int, str]]] = {}

        for idx, r in enumerate(rows, start=2):
            cid = str(r.get(cid_col) or "").strip()
            st = str(r.get(status_col) or "").strip().upper()
            if not cid:
                continue

            # (a) SUPPORTED_CLAIM_FAILS_FDR
            if st == "SUPPORTED" and fdr_col:
                qv = _to_float(r.get(fdr_col))
                if qv is not None and qv >= 0.05 - 1e-12:
                    defects.append(
                        {
                            "rule": "SUPPORTED_CLAIM_FAILS_FDR",
                            "severity": "CRITICAL",
                            "file": rel,
                            "row": idx,
                            "claim_id": cid,
                            "bh_fdr": qv,
                            "detail": (
                                f"Ledger claim '{cid}' (row {idx}) is marked status='SUPPORTED' "
                                f"despite {fdr_col}={qv:.6g} >= 0.05."
                            ),
                        }
                    )

            # (b) DUAL_SCALE_SUPPORTED_CONFLICT
            if st == "SUPPORTED":
                m_sc = _SCALE_TOKEN_RE.search(cid)
                if not m_sc and metric_col:
                    m_sc = _SCALE_TOKEN_RE.search(str(r.get(metric_col) or ""))
                if m_sc:
                    scale_tok = re.sub(r"[^a-z0-9]+", "", m_sc.group(1).lower())
                    ep_m = _ENDPOINT_TOKEN_RE.search(cid) or (
                        _ENDPOINT_TOKEN_RE.search(str(r.get(metric_col) or "")) if metric_col else None
                    )
                    ep_tok = ep_m.group(1).lower() if ep_m else "generic"
                    root_stem = _SCALE_TOKEN_RE.sub("_", cid)
                    root_stem = re.sub(r"_+", "_", root_stem).strip("_").lower()
                    if root_stem:
                        dual_scale_buckets.setdefault((ep_tok, root_stem), {})[scale_tok] = (idx, cid)

            # (d) P05_P95_MAPPED_TO_CI95
            if ci_lo_col and ci_hi_col:
                lo_v = _to_float(r.get(ci_lo_col))
                hi_v = _to_float(r.get(ci_hi_col))
                if lo_v is not None and hi_v is not None:
                    note_s = str(r.get(note_col) or "") if note_col else ""
                    met_s = str(r.get(metric_col) or "") if metric_col else ""
                    if re.search(r"(?i)(?:\bP05\b|\bP95\b|5th[-–/ ]*95th|90%\s*(?:CI|interval|range|percentile))", note_s + " " + met_s):
                        if not re.search(r"(?i)(?:ci_lo95\s*=\s*NA|95%\s*CI\s*(?:from|via|exact|profile))", note_s):
                            defects.append(
                                {
                                    "rule": "P05_P95_MAPPED_TO_CI95",
                                    "severity": "CRITICAL",
                                    "file": rel,
                                    "row": idx,
                                    "claim_id": cid,
                                    "detail": (
                                        f"Ledger claim '{cid}' (row {idx}) populates ci_lo95/ci_hi95 ({lo_v:.4g}, {hi_v:.4g}) "
                                        "from P05/P95 (90% interval) instead of a true 95% CI or NA."
                                    ),
                                }
                            )
                    elif src_col and project_dir is not None:
                        src_rel = str(r.get(src_col) or "").strip()
                        if src_rel:
                            src_p = Path(src_rel) if Path(src_rel).is_absolute() else (Path(project_dir) / src_rel)
                            if src_p.is_file() and src_p.suffix.lower() in {".tsv", ".csv"}:
                                sfields, srows = _read_delimited(src_p)
                                p05_cs = [c for c in sfields if re.search(r"(?i)(?:^|_)p05$", c)]
                                p95_cs = [c for c in sfields if re.search(r"(?i)(?:^|_)p95$", c)]
                                has_ci95_src = any(re.search(r"(?i)ci_(?:lo|hi)95", c) for c in sfields)
                                if p05_cs and p95_cs and not has_ci95_src:
                                    for sr in srows[:500]:
                                        matched_p05 = any(
                                            (_to_float(sr.get(c)) is not None and abs(float(_to_float(sr.get(c))) - lo_v) < 1e-4)
                                            for c in p05_cs
                                        )
                                        matched_p95 = any(
                                            (_to_float(sr.get(c)) is not None and abs(float(_to_float(sr.get(c))) - hi_v) < 1e-4)
                                            for c in p95_cs
                                        )
                                        if matched_p05 and matched_p95:
                                            defects.append(
                                                {
                                                    "rule": "P05_P95_MAPPED_TO_CI95",
                                                    "severity": "CRITICAL",
                                                    "file": rel,
                                                    "row": idx,
                                                    "claim_id": cid,
                                                    "detail": (
                                                        f"Ledger claim '{cid}' (row {idx}) maps source '{src_p.name}' "
                                                        f"P05/P95 columns ({lo_v:.4g}, {hi_v:.4g}) into ci_lo95/ci_hi95."
                                                    ),
                                                }
                                            )
                                            break

        for (ep_tok, root_stem), sc_map in sorted(dual_scale_buckets.items()):
            if len(sc_map) >= 2:
                scales = sorted(sc_map.keys())
                cids = [sc_map[s][1] for s in scales]
                first_row = min(sc_map[s][0] for s in scales)
                defects.append(
                    {
                        "rule": "DUAL_SCALE_SUPPORTED_CONFLICT",
                        "severity": "CRITICAL",
                        "file": rel,
                        "row": first_row,
                        "claims": cids,
                        "detail": (
                            f"Multiple standardization scales ({scales}) for '{root_stem}' ({ep_tok}) are "
                            f"simultaneously marked SUPPORTED in '{rel}' ({cids}); only one primary scale may be SUPPORTED."
                        ),
                    }
                )

    # --- Part 2: Survival / BH Separation & Duplicate Equivalent Predictors ---
    hr_col = next((low_map[k] for k in ("hr_firth", "hr", "hazard_ratio", "hr_cox") if k in low_map), None)
    ci_hi_s = next((low_map[k] for k in ("ci_hi95", "ci_high95", "ci_upper", "ci_hi", "upper95") if k in low_map), None)
    ci_lo_s = next((low_map[k] for k in ("ci_lo95", "ci_low95", "ci_lower", "ci_lo", "lower95") if k in low_map), None)
    bh_cols = [
        c for c in cols
        if re.match(r"(?i)^(?:bh_fdr(?:_global|_byendpoint|_local)?|fdr(?:_global)?|q_value|padj)$", c)
    ]
    in_pool_col = next((low_map[k] for k in ("in_bh_pool", "bh_pool_included", "in_fdr_pool") if k in low_map), None)
    pred_col = next((low_map[k] for k in ("predictor", "feature", "marker", "biomarker", "signature", "variable") if k in low_map), None)
    p_surv_col = next((low_map[k] for k in ("p_firth", "p_value", "p_cox", "p_raw", "pval", "p") if k in low_map), None)

    def _row_in_bh_pool(r: Dict[str, Any]) -> bool:
        if in_pool_col:
            v = str(r.get(in_pool_col) or "").strip().upper()
            if v in {"FALSE", "F", "0", "NO", "N"}:
                return False
            if v in {"TRUE", "T", "1", "YES", "Y"}:
                return True
        for bc in bh_cols:
            bv = _to_float(r.get(bc))
            if bv is not None and 0.0 <= bv <= 1.0:
                return True
        return False

    # (c) UNCONVERGED_SEPARATION_IN_BH_POOL
    if hr_col and bh_cols and not cid_col:
        for idx, r in enumerate(rows, start=2):
            if not _row_in_bh_pool(r):
                continue
            hr_v = _to_float(r.get(hr_col))
            if hr_v is None:
                continue
            lo_raw = str(r.get(ci_lo_s) or "").strip() if ci_lo_s else ""
            hi_raw = str(r.get(ci_hi_s) or "").strip() if ci_hi_s else ""
            lo_na = bool(ci_lo_s and (_to_float(lo_raw) is None or lo_raw.upper() in {"NA", "NAN", "INF", "-INF", ""}))
            hi_na = bool(ci_hi_s and (_to_float(hi_raw) is None or hi_raw.upper() in {"NA", "NAN", "INF", "-INF", ""}))
            if hr_v > 100.0 or lo_na or hi_na:
                # Only trigger if BH_FDR is actually populated (or In_BH_Pool explicitly TRUE)
                bh_vals = [(_to_float(r.get(bc)), bc) for bc in bh_cols if _to_float(r.get(bc)) is not None]
                explicit_true = bool(in_pool_col and str(r.get(in_pool_col) or "").strip().upper() in {"TRUE", "T", "1", "YES"})
                if explicit_true or bh_vals:
                    pred_nm = str(r.get(pred_col) or f"row_{idx}").strip() if pred_col else f"row_{idx}"
                    defects.append(
                        {
                            "rule": "UNCONVERGED_SEPARATION_IN_BH_POOL",
                            "severity": "CRITICAL",
                            "file": rel,
                            "row": idx,
                            "predictor": pred_nm,
                            "detail": (
                                f"Unconverged/separated model '{pred_nm}' (row {idx} in '{rel}': "
                                f"{hr_col}={hr_v:.4g}, CI=[{lo_raw or '?'}, {hi_raw or '?'}]) "
                                "remains inside the BH-FDR pool instead of being excluded (In_BH_Pool=FALSE / BH_FDR=NA)."
                            ),
                        }
                    )

    # (e) DUPLICATE_EQUIVALENT_PREDICTOR_IN_BH
    if pred_col and p_surv_col and bh_cols and not cid_col:
        grp_cols = [
            low_map[k]
            for k in ("cohort", "endpoint", "adjustment", "model", "model_spec", "stratum", "timepoint", "contrast", "specification", "stress_spec")
            if k in low_map
        ]
        n_col_s = next((low_map[k] for k in ("n", "n_patients", "n_valid", "n_subjects") if k in low_map), None)
        ev_col_s = next((low_map[k] for k in ("events", "n_events", "event_count") if k in low_map), None)
        buckets: Dict[Tuple[str, ...], List[Tuple[int, str, float, str, str]]] = {}
        for idx, r in enumerate(rows, start=2):
            if not _row_in_bh_pool(r):
                continue
            pv = _to_float(r.get(p_surv_col))
            if pv is None:
                continue
            pred_nm = str(r.get(pred_col) or "").strip()
            if not pred_nm:
                continue
            # Also require explicit finite BH_FDR on this row
            if not any(_to_float(r.get(bc)) is not None for bc in bh_cols):
                continue
            gkey = tuple(str(r.get(gc) or "").strip() for gc in grp_cols)
            ns = str(r.get(n_col_s) or "").strip() if n_col_s else ""
            es = str(r.get(ev_col_s) or "").strip() if ev_col_s else ""
            buckets.setdefault(gkey, []).append((idx, pred_nm, pv, ns, es))

        seen_alias_pairs: Set[Tuple[str, str]] = set()
        for gkey, items in buckets.items():
            if len(items) < 2:
                continue
            by_stem: Dict[str, List[Tuple[int, str, float, str, str]]] = {}
            for item in items:
                stem = _ALIAS_SUFFIX_RE.sub("", item[1]).lower()
                by_stem.setdefault(stem, []).append(item)
            for stem, grp in by_stem.items():
                if len(grp) < 2:
                    continue
                names = sorted({x[1] for x in grp})
                if len(names) < 2:
                    continue
                # Verify P-values match (within 1e-6) and N/Events match -> mathematically equivalent linear-scale predictors
                p0 = grp[0][2]
                if all(abs(x[2] - p0) <= 1e-6 and x[3] == grp[0][3] and x[4] == grp[0][4] for x in grp):
                    pair_k = (names[0], names[1])
                    if pair_k not in seen_alias_pairs:
                        seen_alias_pairs.add(pair_k)
                        defects.append(
                            {
                                "rule": "DUPLICATE_EQUIVALENT_PREDICTOR_IN_BH",
                                "severity": "CRITICAL",
                                "file": rel,
                                "row": grp[0][0],
                                "predictors": names,
                                "detail": (
                                    f"Linearly equivalent predictor aliases {names} (identical P={p0:.6g}) "
                                    f"both enter the same BH-FDR pool in '{rel}' (inflating m and distorting q-values)."
                                ),
                            }
                        )

    return defects


# ---------------------------------------------------------------------------
# v3.3.1: Power/MDE Direction Contradiction & IFN-Inducible HKG (B2M) on ISG Assay
# ---------------------------------------------------------------------------

_POWER_VAL_COL_RE = re.compile(
    r"(?i)^(?:achievable_?power|achieved_?power|estimated_?power|stat(?:istical)?_?power|"
    r"power(?:_at_target|_obs|_est|_pct)?)$"
)
_MDE80_COL_RE = re.compile(
    r"(?i)^(?:mde_?at_?80(?:pct|%)?_?power|mde_?80(?:pct)?|mde_?at_?80|"
    r"min_?detectable_?(?:effect|g|d|hr|log_?hr)(?:_?80(?:pct)?)?)$"
)
_TARGET_EFF_NON_HR_COL_RE = re.compile(
    r"(?i)^(?:hedges_?g|target_?g|target_?effect(?:_?size)?|effect_?size|cohens?_?d|"
    r"assumed_?g|assumed_?d|expected_?g|expected_?effect|true_?g|observed_?g|log_?hr|target_?log_?hr)$"
)
_TARGET_HR_COL_RE = re.compile(r"(?i)^(?:target_?hr|assumed_?hr|expected_?hr|hr_?target|hazard_?ratio)$")


def audit_power_mde_direction(
    rows: Sequence[Dict[str, Any]],
    cols: Sequence[str],
    rel: str,
) -> List[Dict[str, Any]]:
    """Flag mathematically contradictory Power vs 80%-Power MDE vs Target Effect rows."""
    defects: List[Dict[str, Any]] = []
    if not rows or not cols:
        return defects
    power_col = next((c for c in cols if _POWER_VAL_COL_RE.match(c)), None)
    mde_col = next((c for c in cols if _MDE80_COL_RE.match(c)), None)
    if not power_col or not mde_col:
        return defects

    mde_is_hr = bool(re.search(r"(?i)(?:^|_)hr(?:_|$)", mde_col) and "log" not in mde_col.lower())
    if mde_is_hr:
        targ_col = next((c for c in cols if _TARGET_HR_COL_RE.match(c)), None)
    else:
        targ_col = next((c for c in cols if _TARGET_EFF_NON_HR_COL_RE.match(c)), None)
    if not targ_col:
        return defects

    power_is_pct = bool(re.search(r"(?i)(?:pct|percent|%)", power_col))
    for idx, r in enumerate(rows, start=2):
        pv = _to_float(r.get(power_col))
        tv = _to_float(r.get(targ_col))
        mv = _to_float(r.get(mde_col))
        if pv is None or tv is None or mv is None:
            continue
        if power_is_pct and 1.0 < pv <= 100.0:
            pv = pv / 100.0
        if not (0.0 <= pv <= 1.0):
            continue

        if mde_is_hr:
            if tv <= 0.0 or mv <= 0.0 or abs(tv - 1.0) <= 1e-9 or abs(mv - 1.0) <= 1e-9:
                continue
            abs_t = abs(math.log(tv))
            abs_m = abs(math.log(mv))
        else:
            abs_t = abs(tv)
            abs_m = abs(mv)
            if abs_t <= 1e-9 or abs_m <= 1e-9:
                continue

        if pv >= 0.80 and abs_m > abs_t * 1.05:
            defects.append(
                {
                    "rule": "POWER_MDE_DIRECTION_CONTRADICTION",
                    "severity": "CRITICAL",
                    "file": rel,
                    "row": idx,
                    "power": round(pv, 4),
                    "target_effect": tv,
                    "mde_80": mv,
                    "detail": (
                        f"Row {idx} in '{rel}' reports {power_col}={pv:.3f} (>=0.80) yet "
                        f"{mde_col}={mv:.4g} > 1.05 * |{targ_col}| ({abs_t:.4g}); "
                        "at >=80% power the 80%-power MDE cannot exceed the target effect size."
                    ),
                }
            )
        elif pv < 0.78 and abs_m < abs_t * 0.95:
            defects.append(
                {
                    "rule": "POWER_MDE_DIRECTION_CONTRADICTION",
                    "severity": "CRITICAL",
                    "file": rel,
                    "row": idx,
                    "power": round(pv, 4),
                    "target_effect": tv,
                    "mde_80": mv,
                    "detail": (
                        f"Row {idx} in '{rel}' reports {power_col}={pv:.3f} (<0.78) yet "
                        f"{mde_col}={mv:.4g} < 0.95 * |{targ_col}| ({abs_t:.4g}); "
                        "when achieved power is below 80%, the 80%-power MDE must exceed the target effect size."
                    ),
                }
            )
    return defects


_ISG_ASSAY_TARGET_RE = re.compile(
    r"\b(?:ISG9|ISG15|ISG20|MX1|MX2|IFIT1|IFIT2|IFIT3|IFITM1|IFITM3|IFI44|IFI44L|IFI6|"
    r"OAS1|OAS2|OAS3|IFNG|IFN[- ]?(?:alpha|beta|gamma|I|II|type\s*I)|STAT1|STAT2|IRF7|IRF9|GBP1|CXCL10|RSAD2)\b",
    re.IGNORECASE,
)
_HKG_KEY_RE = re.compile(
    r"(?i)(?:housekeeping|hkg|reference_?genes?|ref_?genes?|normaliz(?:ation|er)_?genes?|"
    r"endogenous_?controls?|internal_?controls?|control_?genes?)"
)
_HKG_EXCL_KEY_RE = re.compile(r"(?i)(?:excluded|removed|rejected|deprecated|forbidden|replaced|banned|dropped)")
_B2M_NEGATED_RE = re.compile(
    r"(?i)(?:(?:exclude|excluded|remove|removed|replace|replaced|avoid|avoided|do\s+not\s+use|not\s+use|"
    r"drop|dropped|ban|banned|forbid|forbidden|prohibit|prohibited|reject|rejected|排除|剔除|替换|避免|禁止|不得)"
    r"[^.\n;]{0,60}\bB2M\b|"
    r"\bB2M\b[^.\n;]{0,45}(?:excluded|removed|replaced|dropped|avoided|prohibited|rejected|banned|已排除|已剔除|已替换|不可作为内参|不得作为内参))"
)


def _walk_json_isg_and_hkg(obj: Any) -> Tuple[List[str], List[Tuple[str, str]]]:
    """Return (non_hkg_text_blobs, [(hkg_key_path, hkg_text_value)]) from a JSON object."""
    non_hkg: List[str] = []
    hkg_vals: List[Tuple[str, str]] = []

    def _rec(node: Any, key_path: str, in_hkg: bool, in_excl: bool) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                ks = str(k)
                sub_path = f"{key_path}.{ks}" if key_path else ks
                sub_excl = in_excl or bool(_HKG_EXCL_KEY_RE.search(ks))
                sub_hkg = (in_hkg or bool(_HKG_KEY_RE.search(ks))) and not sub_excl
                _rec(v, sub_path, sub_hkg, sub_excl)
        elif isinstance(node, list):
            for it in node:
                _rec(it, key_path, in_hkg, in_excl)
        elif isinstance(node, str):
            s = node.strip()
            if not s:
                return
            if in_hkg and not in_excl:
                hkg_vals.append((key_path, s))
            elif not in_excl:
                non_hkg.append(s)

    _rec(obj, "", False, False)
    return non_hkg, hkg_vals


def audit_ifn_inducible_hkg_on_isg_assay(
    path: Path,
    obj_or_text: Any,
) -> List[Dict[str, Any]]:
    """Block using IFN-inducible B2M as housekeeping/reference gene on an IFN/ISG assay."""
    defects: List[Dict[str, Any]] = []
    fname = Path(path).name
    if isinstance(obj_or_text, dict):
        non_hkg, hkg_vals = _walk_json_isg_and_hkg(obj_or_text)
        target_blob = "\n".join(non_hkg)
        m_isg = _ISG_ASSAY_TARGET_RE.search(target_blob)
        if not m_isg:
            return defects
        for kpath, hval in hkg_vals:
            if re.search(r"\bB2M\b", hval, re.IGNORECASE) and not _B2M_NEGATED_RE.search(hval):
                defects.append(
                    {
                        "rule": "IFN_INDUCIBLE_HKG_ON_ISG_ASSAY",
                        "severity": "CRITICAL",
                        "file": fname,
                        "field": kpath,
                        "isg_target": m_isg.group(0),
                        "detail": (
                            f"Assay specification '{fname}' targets IFN/ISG program ('{m_isg.group(0)}') "
                            f"while listing IFN-inducible 'B2M' as a housekeeping/reference gene in '{kpath}'; "
                            "B2M co-induces with IFN signaling and cancels numerator/denominator signal "
                            "(use IFN-invariant HKGs such as RPLP0, HPRT1, TBP, or ACTB)."
                        ),
                    }
                )
                break
        return defects

    txt = str(obj_or_text or "")
    if not txt:
        return defects
    m_isg = _ISG_ASSAY_TARGET_RE.search(txt)
    if not m_isg:
        return defects
    hkg_line_re = re.compile(
        r"(?i)(?:housekeeping|\bhkg\b|reference\s+genes?|normaliz(?:ation|er)\s+genes?|endogenous\s+controls?|internal\s+controls?|内参)"
    )
    for ln_no, line in enumerate(txt.splitlines(), start=1):
        if hkg_line_re.search(line) and re.search(r"\bB2M\b", line, re.IGNORECASE):
            if _B2M_NEGATED_RE.search(line):
                continue
            defects.append(
                {
                    "rule": "IFN_INDUCIBLE_HKG_ON_ISG_ASSAY",
                    "severity": "CRITICAL",
                    "file": fname,
                    "line": ln_no,
                    "isg_target": m_isg.group(0),
                    "detail": (
                        f"Line {ln_no} of '{fname}' specifies IFN-inducible 'B2M' as a housekeeping/reference gene "
                        f"on an IFN/ISG assay ('{m_isg.group(0)}'); replace B2M with IFN-invariant HKGs."
                    ),
                }
            )
            break
    return defects


def audit_ifn_inducible_hkg_on_isg_assay_table(
    rows: Sequence[Dict[str, Any]],
    cols: Sequence[str],
    rel: str,
) -> List[Dict[str, Any]]:
    """Block TSV/CSV assay panel tables combining ISG targets with B2M as a housekeeping/reference gene."""
    defects: List[Dict[str, Any]] = []
    if not rows or not cols:
        return defects
    low_map = {c.lower(): c for c in cols}
    gene_col = next((low_map[k] for k in ("gene", "gene_symbol", "symbol", "target", "probe", "assay_gene") if k in low_map), None)
    role_col = next((low_map[k] for k in ("role", "panel_role", "category", "gene_role", "assay_role", "type", "class", "module") if k in low_map), None)
    if not gene_col or not role_col:
        return defects
    status_col = next((low_map[k] for k in ("status", "decision", "action", "include", "included") if k in low_map), None)

    isg_found = ""
    b2m_hkg_row: Optional[Tuple[int, str]] = None
    for idx, r in enumerate(rows, start=2):
        g = str(r.get(gene_col) or "").strip()
        role = str(r.get(role_col) or "").strip()
        st = str(r.get(status_col) or "").strip() if status_col else ""
        if st and re.search(r"(?i)\b(?:excluded|removed|dropped|false|0|no|deprecated|replaced)\b", st):
            continue
        if _HKG_EXCL_KEY_RE.search(role):
            continue
        is_hkg = bool(_HKG_KEY_RE.search(role) or re.search(r"(?i)(?:housekeeping|\bhkg\b|reference|normaliz|内参)", role))
        if is_hkg and g.upper() == "B2M":
            b2m_hkg_row = (idx, role)
        elif not is_hkg and not isg_found:
            m = _ISG_ASSAY_TARGET_RE.search(f"{g} {role}")
            if m:
                isg_found = m.group(0)
    if isg_found and b2m_hkg_row is not None:
        defects.append(
            {
                "rule": "IFN_INDUCIBLE_HKG_ON_ISG_ASSAY",
                "severity": "CRITICAL",
                "file": rel,
                "row": b2m_hkg_row[0],
                "isg_target": isg_found,
                "detail": (
                    f"Assay panel '{rel}' row {b2m_hkg_row[0]} assigns IFN-inducible 'B2M' to role "
                    f"'{b2m_hkg_row[1]}' alongside IFN/ISG target '{isg_found}'."
                ),
            }
        )
    return defects


def _is_legacy_archive_path(fp: Path, proj: Optional[Path], legacy_archives: Optional[Sequence[Any]]) -> bool:
    if not legacy_archives:
        return False
    rfp = fp.resolve()
    base = Path(proj).resolve() if proj is not None else rfp.parent
    for ent in legacy_archives:
        raw_p = ent.get("path") if isinstance(ent, dict) else ent
        if not raw_p:
            continue
        lp = Path(str(raw_p))
        lp = lp.resolve() if lp.is_absolute() else (base / lp).resolve()
        if rfp == lp:
            return True
        try:
            rfp.relative_to(lp)
            return True
        except ValueError:
            continue
    return False


# ---------------------------------------------------------------------------
# 1. Biology Table Oracles
# ---------------------------------------------------------------------------
def audit_bio_tables(
    results_dir: Path,
    causal_dag: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    project_dir: Optional[Path] = None,
    legacy_archives: Optional[Sequence[Any]] = None,
    active_code_dirs: Optional[Sequence[Path]] = None,
) -> Dict[str, Any]:
    """Run biology-aware table forensics oracles across all TSV/CSV outputs."""
    root = Path(results_dir).resolve()
    scope_base = Path(project_dir).resolve() if project_dir is not None else root
    files = [
        p for p in _iter_files(root, {".tsv", ".csv"})
        if not _is_legacy_archive_path(p, scope_base, legacy_archives)
    ]
    defects: List[Dict[str, Any]] = []
    calibration_failed_engines: Set[str] = set()
    forbidden_unadjusted_headlines: List[Dict[str, Any]] = []
    local_global_fdr_drifts: List[Dict[str, Any]] = []

    import forensics_ext

    # Pre-pass: harvest condemned QC artifact IDs/clusters from QC/audit tables
    condemned_entities: Set[str] = set()
    condemned_source_files: Set[Path] = set()
    scan_qc_files = list(files)
    gov_clinical_files: List[Path] = []
    if project_dir is not None:
        gov_dir = Path(project_dir).resolve() / "00_governance"
        if gov_dir.exists():
            gov_clinical_files = [
                p for p in (sorted(gov_dir.glob("*.tsv")) + sorted(gov_dir.glob("*.csv")))
                if not _is_legacy_archive_path(p, scope_base, legacy_archives)
            ]
            scan_qc_files.extend(gov_clinical_files)
    for qfp in scan_qc_files:
        qfields, qrows = _read_delimited(qfp)
        if not qfields or not qrows:
            continue
        qlow = {f.lower(): f for f in qfields}
        ent_col = next(
            (qlow[k] for k in ("cluster", "subcluster", "cell_type", "celltype", "subtype", "state", "modern_nk_state", "modern_b_state", "posthoc_state", "feature", "sample_id", "sample", "entity", "name", "id") if k in qlow),
            None,
        )
        if ent_col is None:
            ent_col = next(
                (f for f in qfields if re.search(r"(?i)(?:_state$|_cluster$|_subcluster$|_subtype$|^subpopulation)", f)),
                None,
            )
        stat_col = next(
            (qlow[k] for k in ("qc_audit_verdict", "qc_status", "qc_flag", "qc_verdict", "audit_status", "evaluable_status", "decision", "action", "status", "verdict", "role") if k in qlow),
            None,
        )
        if stat_col is None:
            stat_col = next(
                (f for f in qfields if re.search(r"(?i)(?:qc.*(?:verdict|status|flag)|audit_verdict)", f)),
                None,
            )
        is_qc_file = bool(re.search(r"(?i)(?:qc|audit|condemned|exclude|quarantine|harmonization|artifact)", qfp.name))
        if ent_col:
            for qr in qrows:
                ev = str(qr.get(ent_col) or "").strip()
                sv = str(qr.get(stat_col) or "").strip() if stat_col else ""
                if not ev:
                    continue
                if (sv and _CONDEMNED_TAG_RE.search(sv)) or (is_qc_file and _CONDEMNED_TAG_RE.search(ev) and not re.search(r"(?i)\bpass\b", sv)):
                    condemned_entities.add(ev)
                    condemned_source_files.add(qfp.resolve())

    # Cross-table universe conservation accumulators
    purified_comp_totals: Dict[str, Tuple[float, str]] = {}
    unified_comp_totals: Dict[str, Tuple[float, str]] = {}

    # L0 Excel XML comment check when project_dir supplied or workbooks sit under results_dir
    xl_root = Path(project_dir).resolve() if project_dir is not None else root
    defects.extend(
        forensics_ext.scan_excel_comments_and_intake(
            xl_root,
            legacy_archives=legacy_archives,
            active_code_dirs=active_code_dirs,
        )
    )

    mediators: Set[str] = set()
    for edge in causal_dag or []:
        etype = str(edge.get("edge_type", "")).strip().lower()
        if etype == "mediator":
            for k in ("source_node", "target_node", "mediator_node", "node"):
                v = str(edge.get(k, "")).strip()
                if v:
                    mediators.add(v.lower())

    for fp in files:
        rel = str(fp.relative_to(root)) if root.is_dir() else fp.name
        fields, rows = _read_delimited(fp)
        if not fields or not rows:
            continue
        low_map = {f.lower(): f for f in fields}

        # --- Oracle 1: SINGLE_SUBJECT_DOMINATED ---
        share_cols = [
            f
            for f in fields
            if re.search(
                r"(?:^|_)(?:top_donor|max_donor|top1|max_subject|max_sample|dominant_donor)_(?:frac|share|prop|pct)$"
                r"|(?:^|_)(?:donor|subject|patient)_share$",
                f.lower(),
            )
        ]
        for sc in share_cols:
            for idx, r in enumerate(rows, start=2):
                v = _to_float(r.get(sc))
                if v is None:
                    continue
                thresh = 50.0 if ("pct" in sc.lower() or v > 1.0) else 0.50
                if v > thresh and (v <= 1.0 or "pct" in sc.lower() or v <= 100.0):
                    defects.append(
                        {
                            "rule": "SINGLE_SUBJECT_DOMINATED",
                            "severity": "HIGH",
                            "file": rel,
                            "row": idx,
                            "column": sc,
                            "value": v,
                            "detail": (
                                f"Single subject contributes {v:.3g} (> {thresh}) in '{sc}'; "
                                "cluster/stratum effect may be a 1-donor artifact."
                            ),
                        }
                    )

        # Also detect donor-by-count wide tables where one donor dominates >65% or a stratum collapses
        donor_col = next(
            (f for f in fields if re.search(r"^(?:donor|patient|subject|mouse|sample)(?:_id)?$", f.lower())),
            None,
        )
        cohort_col = next(
            (f for f in fields if re.search(r"^(?:cohort|dataset|study|chemistry_group|batch)$", f.lower())),
            None,
        )
        _qc_counter_rx = re.compile(
            r"(?i)(?:^|_)(?:"
            r"cross_donor|disconnect|missing|failed|error|warn|skipped|dropped|outlier|invalid|zero|na|null|conflict|violation|mismatch|orphan|"
            r"purged|removed|filtered|excluded|doublet|doublets|retained|input|raw|pre_qc|post_qc|"
            r"islands?|slides?|samples?|patients?|cohorts?|donors?|subjects?|mice|mouse|wells?|batches?|plates?|lanes?|runs?|studies|datasets?|centers?|sites?|"
            r"rois?|nodules?|fovs?|sections?|slices?|genes?|features?|probes?|umi|umis|reads?|events?|visits?|timepoints?|draws?|cycles?"
            r")(?:$|_)"
        )
        if donor_col and len(rows) >= 3:
            unit_keys = {
                (str(r.get(cohort_col, "")).strip() if cohort_col else "", str(r.get(donor_col, "")).strip())
                for r in rows
                if str(r.get(donor_col, "")).strip()
            }
            is_wide_subject_table = len(unit_keys) >= 3 and (len(unit_keys) / len(rows)) >= 0.50
            count_cols = (
                [
                    f
                    for f in fields
                    if f != donor_col
                    and re.search(r"^(?:n|count|cells|n_cells)(?:_[A-Za-z0-9_]+)?$", f.lower())
                    and not re.search(r"(?:total|all|sum)", f.lower())
                    and not _qc_counter_rx.search(f)
                ]
                if is_wide_subject_table
                else []
            )
            # --- Oracle 2: LOW_STRATUM_CELL_COLLAPSE ---
            stratum_medians: Dict[str, Tuple[float, int, int]] = {}
            for cc in count_cols:
                vals = [_to_float(r.get(cc)) for r in rows]
                nums = [v for v in vals if v is not None and v >= 0]
                if len(nums) < 3:
                    continue
                med = statistics.median(nums)
                lt5 = sum(1 for v in nums if v < 5)
                stratum_medians[cc] = (med, lt5, len(nums))
                tot = sum(nums)
                if tot >= 50:
                    mx = max(nums)
                    if mx / tot > 0.65:
                        defects.append(
                            {
                                "rule": "SINGLE_SUBJECT_DOMINATED",
                                "severity": "HIGH",
                                "file": rel,
                                "column": cc,
                                "value": round(mx / tot, 4),
                                "detail": (
                                    f"Top donor holds {mx:.0f}/{tot:.0f} ({mx / tot:.1%}) cells in '{cc}' "
                                    f"across {len(nums)} subjects."
                                ),
                            }
                        )
            if len(stratum_medians) >= 2:
                max_med = max(v[0] for v in stratum_medians.values())
                if max_med >= 20:
                    for cc, (med, lt5, n_sub) in stratum_medians.items():
                        if med < 5 or (lt5 / max(1, n_sub)) >= 0.50:
                            defects.append(
                                {
                                    "rule": "LOW_STRATUM_CELL_COLLAPSE",
                                    "severity": "CRITICAL",
                                    "file": rel,
                                    "column": cc,
                                    "detail": (
                                        f"Stratum '{cc}' collapses to median={med:.1f} cells/subject "
                                        f"({lt5}/{n_sub} subjects have <5 cells) vs max stratum median={max_med:.1f}. "
                                        "Donor-level differential testing on this stratum is underpowered / fragile."
                                    ),
                                }
                            )

        # --- Oracle 3: SMALL_DENOMINATOR_RATIO ---
        ratio_cols = [
            f
            for f in fields
            if re.search(r"(?:^|_)(?:ratio|frac|fraction|prop|proportion|pct|percent|rate)$", f.lower())
        ]
        denom_cols = [
            f
            for f in fields
            if re.search(
                r"(?:^|_)(?:n_total|total_cells|n_denom|denom|denominator|n_cells|n_events|n_b)$",
                f.lower(),
            )
        ]
        flag_col = next(
            (f for f in fields if re.search(r"(?:low_support|evaluable|qc_flag|status|warning)", f.lower())),
            None,
        )
        if ratio_cols and denom_cols:
            dcol = denom_cols[0]
            rcol = ratio_cols[0]
            small_rows = 0
            for idx, r in enumerate(rows, start=2):
                dv = _to_float(r.get(dcol))
                rv = _to_float(r.get(rcol))
                flagged = bool(flag_col and re.search(r"(?:low|fail|not_eval|fragile|warn)", str(r.get(flag_col, "")), re.I))
                if dv is not None and rv is not None and 0 < dv < 10 and not flagged:
                    small_rows += 1
            if small_rows > 0:
                defects.append(
                    {
                        "rule": "SMALL_DENOMINATOR_RATIO",
                        "severity": "HIGH",
                        "file": rel,
                        "column": f"{rcol}/{dcol}",
                        "detail": (
                            f"{small_rows} row(s) report '{rcol}' with denominator '{dcol}' < 10 "
                            "without a low-support disclosure flag."
                        ),
                    }
                )

        # --- Oracle 4: LABEL_MARKER_CONTRADICTION ---
        label_col = next(
            (f for f in fields if re.search(r"^(?:cluster|cell_?type|state|label|annotation|subcluster)$", f.lower())),
            None,
        )
        if label_col:
            marker_rules = [
                (re.compile(r"(?:prolif|cycling|mitot|mki67\+?|top2a\+?)", re.I), ["mki67", "top2a"]),
                (re.compile(r"(?:treg|foxp3\+?)", re.I), ["foxp3"]),
                (re.compile(r"(?:exhaust|pdcd1\+?)", re.I), ["pdcd1", "havcr2", "lag3"]),
            ]
            for rx, markers in marker_rules:
                matched_marker_cols = [
                    low_map[m]
                    for m in low_map
                    if any(m == mk or m.endswith(f"_{mk}") or m.startswith(f"{mk}_") for mk in markers)
                ]
                if not matched_marker_cols:
                    continue
                pos_vals: List[float] = []
                neg_vals: List[float] = []
                for r in rows:
                    lbl = str(r.get(label_col, ""))
                    mvs = [_to_float(r.get(mc)) for mc in matched_marker_cols]
                    mvs = [v for v in mvs if v is not None]
                    if not mvs:
                        continue
                    mv = max(mvs)
                    if rx.search(lbl):
                        pos_vals.append(mv)
                    else:
                        neg_vals.append(mv)
                if pos_vals and (max(pos_vals) <= 0.05 or (neg_vals and statistics.median(pos_vals) < statistics.median(neg_vals) * 0.5)):
                    defects.append(
                        {
                            "rule": "LABEL_MARKER_CONTRADICTION",
                            "severity": "CRITICAL",
                            "file": rel,
                            "column": ",".join(matched_marker_cols),
                            "detail": (
                                f"Rows labeled by '{rx.pattern}' in '{label_col}' have contradicting canonical marker "
                                f"level (median={statistics.median(pos_vals):.3g}) vs background "
                                f"({statistics.median(neg_vals):.3g} if present)."
                                if neg_vals
                                else f"Rows labeled by '{rx.pattern}' in '{label_col}' have zero/near-zero canonical marker ({max(pos_vals):.3g})."
                            ),
                        }
                    )

        # --- Oracle 5: MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK ---
        # Scan ALL rows (zero truncation), inspect covariate/model/track columns ONLY (never outcome columns),
        # and recognize full dual-track naming conventions (TrackA_NoMitotic / NoMitotic / without_* / unadjusted).
        if mediators:
            outcome_col_rx = re.compile(
                r"^(?:outcome|response|endpoint|target|target_name|dependent|y_var|feature_b|gene|dependency_gene)$",
                re.I,
            )
            cov_model_col_rx = re.compile(
                r"(?:^|_)(?:track|model|model_type|covariate|covariates|adjustment|formula|spec|model_track[ab])(?:_|$)",
                re.I,
            )
            cov_model_cols = [
                f for f in fields if cov_model_col_rx.search(f) and not outcome_col_rx.match(f)
            ]
            dual_track_rx = re.compile(
                r"(?i)(?:unadjust|total_effect|crude|marginal|dual_track|without_mediator|without_mitotic|"
                r"without_[a-z0-9]+|base_model|no_mitotic|nomitotic|track_?a_?no[a-z0-9_]*|_no_mitotic|_nomitotic)"
            )
            med_stems: Set[str] = set(mediators)
            for m in list(mediators):
                parts = [p for p in re.split(r"[_-]+", m) if len(p) >= 4]
                if parts:
                    med_stems.add(parts[0])
            cov_unique_vals: Set[str] = set()
            for col in cov_model_cols:
                for r in rows:
                    v = str(r.get(col, "")).strip().lower()
                    if v:
                        cov_unique_vals.add(v)
            non_outcome_headers = " ".join(f.lower() for f in fields if not outcome_col_rx.match(f))
            cov_blob = (non_outcome_headers + " " + " ".join(sorted(cov_unique_vals))).lower()
            hit_meds = [
                m
                for m in sorted(mediators)
                if (m in cov_blob)
                or any(
                    re.search(rf"(?:with_?|adj_?|adjust\w*_?|covariate.*|\+){re.escape(st)}", cov_blob)
                    for st in med_stems
                    if st == m or m.startswith(st)
                )
            ]
            if hit_meds and re.search(r"(?:adjust|covariate|model|multivar|cox|ols|lmm|beta|hr|track)", cov_blob):
                has_dual = bool(dual_track_rx.search(cov_blob))
                if not has_dual:
                    defects.append(
                        {
                            "rule": "MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK",
                            "severity": "CRITICAL",
                            "file": rel,
                            "detail": (
                                f"Table adjusts for registered DAG mediator(s) {hit_meds} in covariate/model columns "
                                "without reporting a paired unadjusted / no-mediator track (risk of overadjustment bias)."
                            ),
                        }
                    )

        # --- Oracle 6 (v3.1): POSITIVE_CONTROL_SIGN_INVERSION ---
        pos_ctrl_rx = re.compile(
            r"(?i)(?:^|_)(?:possync\d*|pos_?ctrl\w*|positive_?control|gcm1|ervw-?1|ervfrd-?1|cad[_-]umps|cad[_-]dhodh)(?:$|_)"
        )
        entity_col = next(
            (
                f
                for f in fields
                if re.search(
                    r"^(?:target_name|target|gene|dependency_gene|marker|feature|contrast|control|pathway|pair)$",
                    f.lower(),
                )
            ),
            None,
        )
        group_col = next(
            (f for f in fields if re.search(r"^(?:target_group|group|category|control_type|role)$", f.lower())),
            None,
        )
        # Detect engine-specific (effect, p, fdr) triples such as *_velovi, *_dpt, *_stoch, *_dyn, *_no_murk
        engine_triples: List[Tuple[str, str, Optional[str], Optional[str]]] = []
        for f in fields:
            m_eng = re.match(r"^(?:donor_mean_excess|mean_excess|mean_diff|effect|beta|est)_([a-z0-9_]+)$", f.lower())
            if m_eng:
                eng = m_eng.group(1)
                if eng in {"low", "high", "sd", "se", "vs"} or eng.startswith("vs_"):
                    continue
                p_c = next(
                    (
                        c
                        for c in fields
                        if c.lower().endswith(f"_{eng}")
                        and re.search(r"(?:^|_)(?:t_p|p_val|pval|p)(?:_|$)", c.lower())
                        and "signflip" not in c.lower()
                        and "fdr" not in c.lower()
                    ),
                    None,
                )
                fdr_c = next(
                    (
                        c
                        for c in fields
                        if c.lower().endswith(f"_{eng}")
                        and ("fdr" in c.lower() or "padj" in c.lower())
                        and "sf_" not in c.lower()
                    ),
                    None,
                )
                if p_c or fdr_c:
                    engine_triples.append((eng, f, p_c, fdr_c))
        if not engine_triples:
            gen_eff = next(
                (f for f in fields if re.search(r"^(?:donor_mean_excess|mean_excess|mean_diff|effect|beta|adj_beta\w*)$", f.lower())),
                None,
            )
            gen_p = next((f for f in fields if re.search(r"^(?:p_value|pval|p|t_p|donor_t_p)$", f.lower())), None)
            gen_fdr = next((f for f in fields if re.search(r"^(?:bh_fdr|fdr|padj|qval)$", f.lower())), None)
            if gen_eff and (gen_p or gen_fdr):
                engine_triples.append(("primary", gen_eff, gen_p, gen_fdr))

        if (entity_col or group_col) and engine_triples:
            n_donors_col = next((f for f in fields if f.lower() in {"n_donors", "n_units", "n_subjects"}), None)
            for idx, r in enumerate(rows, start=2):
                ent_val = str(r.get(entity_col, "")).strip() if entity_col else ""
                grp_val = str(r.get(group_col, "")).strip() if group_col else ""
                is_pos = bool(
                    pos_ctrl_rx.search(ent_val)
                    or re.search(r"(?i)positive[_ -]?control|pos[_ -]?ctrl", grp_val)
                )
                if not is_pos:
                    continue
                if n_donors_col:
                    nd_v = _to_float(r.get(n_donors_col))
                    if nd_v is not None and nd_v < 2:
                        continue
                for eng, eff_c, p_c, fdr_c in engine_triples:
                    ev = _to_float(r.get(eff_c))
                    pv = _to_float(r.get(p_c)) if p_c else None
                    fv = _to_float(r.get(fdr_c)) if fdr_c else None
                    if ev is None or ev >= 0.0:
                        continue
                    sig_inv = (fv is not None and fv < 0.05) or (fv is None and pv is not None and pv < 0.05)
                    if sig_inv:
                        calibration_failed_engines.add(eng)
                        defects.append(
                            {
                                "rule": "POSITIVE_CONTROL_SIGN_INVERSION",
                                "severity": "CRITICAL",
                                "status_tag": "CALIBRATION_FAILED",
                                "engine": eng,
                                "file": rel,
                                "row": idx,
                                "target": ent_val or grp_val,
                                "effect": round(ev, 6),
                                "p_value": pv,
                                "fdr": fv,
                                "detail": (
                                    f"Positive control '{ent_val or grp_val}' significantly inverted in engine '{eng}' "
                                    f"(effect={ev:.4g}, p={pv}, fdr={fv}); engine marked CALIBRATION_FAILED."
                                ),
                            }
                        )

        # --- Oracle 7 (v3.1): UNADJUSTED_VS_ADJUSTED_CHERRY_PICK ---
        raw_p_col = next(
            (f for f in fields if f.lower() in {"welch_p", "raw_p", "unadj_p", "unadjusted_p", "mw_p"}),
            None,
        )
        has_adj_beta = any(f.lower().startswith("adj_beta") or f.lower().startswith("adj_or") or f.lower().startswith("adj_hr") for f in fields)
        adj_p_col = next(
            (
                f
                for f in fields
                if f != raw_p_col
                and (
                    f.lower() in {"adj_p", "p_adj", "adjusted_p", "multivar_p"}
                    or (has_adj_beta and f.lower() in {"p_value", "pval"})
                )
            ),
            None,
        )
        adj_fdr_col = next(
            (f for f in fields if f.lower() in {"bh_fdr", "fdr", "padj", "adj_fdr", "global_bh_fdr"}),
            None,
        )
        if raw_p_col and (adj_p_col or adj_fdr_col):
            for idx, r in enumerate(rows, start=2):
                rp = _to_float(r.get(raw_p_col))
                ap = _to_float(r.get(adj_p_col)) if adj_p_col else None
                af = _to_float(r.get(adj_fdr_col)) if adj_fdr_col else None
                if rp is None or rp >= 0.05:
                    continue
                adj_null = (ap is not None and ap >= 0.10) or (af is not None and af >= 0.10)
                if adj_null:
                    ent_lbl = str(r.get(entity_col, "")).strip() if entity_col else f"row_{idx}"
                    trk_lbl = str(r.get(low_map.get("track", ""), "")).strip() if "track" in low_map else ""
                    entry = {
                        "file": rel,
                        "row": idx,
                        "entity": ent_lbl,
                        "track": trk_lbl,
                        "raw_p_col": raw_p_col,
                        "raw_p": rp,
                        "adj_p": ap,
                        "bh_fdr": af,
                        "warning_tag": "FORBIDDEN_UNADJUSTED_HEADLINE",
                    }
                    forbidden_unadjusted_headlines.append(entry)
                    defects.append(
                        {
                            "rule": "UNADJUSTED_VS_ADJUSTED_CHERRY_PICK",
                            "severity": "HIGH",
                            "warning_tag": "FORBIDDEN_UNADJUSTED_HEADLINE",
                            "file": rel,
                            "row": idx,
                            "entity": ent_lbl,
                            "raw_p": rp,
                            "adj_p": ap,
                            "bh_fdr": af,
                            "detail": (
                                f"Unadjusted {raw_p_col}={rp:.4g} (<0.05) collapses after adjustment "
                                f"(adj_p={ap}, fdr={af} >= 0.10) for '{ent_lbl}' ({trk_lbl}); "
                                "FORBIDDEN_UNADJUSTED_HEADLINE — do not headline unadjusted difference."
                            ),
                        }
                    )

        # --- Oracle 8 (v3.1): LOCAL_VS_GLOBAL_FDR_DRIFT ---
        local_fdr_col = next(
            (f for f in fields if f.lower() in {"bh_fdr", "local_bh_fdr", "local_fdr", "subgroup_fdr"}),
            None,
        )
        global_fdr_col = next(
            (f for f in fields if f.lower() in {"global_bh_fdr", "global_fdr", "overall_fdr"}),
            None,
        )
        if local_fdr_col and global_fdr_col:
            for idx, r in enumerate(rows, start=2):
                lf = _to_float(r.get(local_fdr_col))
                gf = _to_float(r.get(global_fdr_col))
                if lf is not None and gf is not None and lf < 0.05 and gf >= 0.05:
                    ent_lbl = str(r.get(entity_col, "")).strip() if entity_col else f"row_{idx}"
                    extra_lbl = str(r.get(low_map.get("g2m_score", ""), "")).strip() if "g2m_score" in low_map else ""
                    drift_entry = {
                        "file": rel,
                        "row": idx,
                        "entity": ent_lbl,
                        "score": extra_lbl,
                        "local_bh_fdr": lf,
                        "global_bh_fdr": gf,
                    }
                    local_global_fdr_drifts.append(drift_entry)
                    defects.append(
                        {
                            "rule": "LOCAL_VS_GLOBAL_FDR_DRIFT",
                            "severity": "HIGH",
                            "file": rel,
                            "row": idx,
                            "entity": ent_lbl,
                            "score": extra_lbl,
                            "local_bh_fdr": lf,
                            "global_bh_fdr": gf,
                            "detail": (
                                f"Local {local_fdr_col}={lf:.4g} (<0.05) diverges from {global_fdr_col}={gf:.4g} (>=0.05) "
                                f"for '{ent_lbl}' {extra_lbl}; dual-denominator FDR disclosure required."
                            ),
                        }
                    )

        # --- Oracle v3.2-A: CHRONOLOGICAL_TUBE_DATE_ANOMALY (HIGH) ---
        defects.extend(forensics_ext.audit_chronological_tube_dates(fp, fields, rows))

        # --- Oracle v3.2-B: CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM (CRITICAL) ---
        is_qc_audit_tbl = bool(re.search(r"(?i)(?:qc_audit|qc_summary|forensic_qc|condemned|excluded_list|quarantine_manifest)", fp.name)) or (fp.resolve() in condemned_source_files)
        if is_qc_audit_tbl:
            inc_col = next((low_map[k] for k in ("included_in_main", "in_main_analysis", "retained_in_main", "kept_in_main") if k in low_map), None)
            verd_c_qc = next((low_map[k] for k in ("qc_audit_verdict", "qc_status", "verdict", "status", "evaluable_status") if k in low_map), None)
            ent_c_qc = next((low_map[k] for k in ("modern_nk_state", "state", "cluster", "subcluster", "cell_type", "feature", "entity") if k in low_map), None)
            if inc_col and verd_c_qc:
                for idx, row in enumerate(rows, start=2):
                    v_txt = str(row.get(verd_c_qc) or "")
                    if str(row.get(inc_col) or "").strip().lower() in {"true", "1", "yes", "t"} and (
                        _CONDEMNED_TAG_RE.search(v_txt) or _EXCLUDED_ROW_STATUS_RE.search(v_txt)
                    ):
                        ent_lbl = str(row.get(ent_c_qc) or "").strip() if ent_c_qc else f"row_{idx}"
                        defects.append(
                            {
                                "rule": "CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM",
                                "severity": "CRITICAL",
                                "file": rel,
                                "row": idx,
                                "column": inc_col,
                                "entity": ent_lbl,
                                "detail": (
                                    f"Condemned QC artifact '{ent_lbl}' in '{rel}' row {idx} is marked "
                                    f"{inc_col}=TRUE despite verdict '{row.get(verd_c_qc)}'."
                                ),
                            }
                        )
                        break
        if condemned_entities and not is_qc_audit_tbl:
            has_analytic_col = any(
                re.search(r"(?i)(?:^p$|p_?val|fdr|padj|q_?val|hr|hazard|beta|log2?fc|hedges|loading|weight|mofa|milo|nhood|spatialfdr|score|effect|estimate|stat|z_score|numerator|formula)", c)
                for c in fields
            )
            if has_analytic_col:
                status_c_smug = next(
                    (low_map[k] for k in ("evaluable_status", "qc_audit_verdict", "qc_status", "status", "verdict", "action", "decision", "excluded", "filter_status") if k in low_map),
                    None,
                )
                ent_cols_smug = [
                    c for c in fields
                    if re.search(r"(?i)(?:cluster|subcluster|cell_?type|subtype|state|feature|variable|gene|term|formula|definition|numerator|sample|entity|component|name)", c)
                ]
                for idx, row in enumerate(rows, start=2):
                    st_val = str(row.get(status_c_smug) or "").strip() if status_c_smug else ""
                    if st_val and _EXCLUDED_ROW_STATUS_RE.search(st_val):
                        continue
                    hit_condemned = None
                    hit_col_nm = ""
                    for ec in ent_cols_smug:
                        val_s = str(row.get(ec) or "").strip()
                        if not val_s:
                            continue
                        for ce in condemned_entities:
                            if val_s == ce or re.search(rf"(?<![A-Za-z0-9_]){re.escape(ce)}(?![A-Za-z0-9_])", val_s):
                                hit_condemned = ce
                                hit_col_nm = ec
                                break
                        if hit_condemned:
                            break
                    if hit_condemned:
                        defects.append(
                            {
                                "rule": "CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM",
                                "severity": "CRITICAL",
                                "file": rel,
                                "row": idx,
                                "column": hit_col_nm,
                                "entity": hit_condemned,
                                "detail": (
                                    f"Condemned QC artifact '{hit_condemned}' appears as an active downstream "
                                    f"entry in '{rel}' row {idx} ({hit_col_nm}); exclude from numerator, denominator, and models."
                                ),
                            }
                        )
                        break

        # --- Oracle v3.2-C: COMPARTMENT_ROUTING_CONTAMINATION (CRITICAL) ---
        target_comp_cols = [
            low_map[k]
            for k in (
                "eco_ccc_group", "ccc_group", "ccc_compartment", "analysis_group",
                "harmonized", "harmonized_compartment", "target_compartment",
                "broad_compartment", "broad_lineage",
                "coarse_label", "coarse_compartment", "assigned_compartment",
                "eco_compartment", "compartment", "target_lineage", "major_lineage", "lineage_group",
            )
            if k in low_map
        ]
        source_fine_col = next(
            (low_map[k] for k in ("fine_subtype", "fine_substate", "fine_state", "source_subtype", "source_label", "eco_fine_state", "original_label", "subtype", "subcluster", "fine_lineage") if k in low_map),
            None,
        )
        n_cell_route_col = next(
            (low_map[k] for k in ("n_cells", "cells", "count", "n", "cell_count") if k in low_map),
            None,
        )
        if target_comp_cols and source_fine_col and n_cell_route_col:
            seen_route_keys: Set[Tuple[str, str]] = set()
            for target_comp_col in target_comp_cols:
                if target_comp_col == source_fine_col:
                    continue
                target_totals: Dict[str, float] = {}
                fine_totals: Dict[str, float] = {}
                pair_counts: Dict[Tuple[str, str], float] = {}
                for row in rows:
                    tc = str(row.get(target_comp_col) or "").strip()
                    sf = str(row.get(source_fine_col) or "").strip()
                    nc = _to_float(row.get(n_cell_route_col))
                    if not tc or not sf or nc is None or nc < 0:
                        continue
                    target_totals[tc] = target_totals.get(tc, 0.0) + nc
                    fine_totals[sf] = fine_totals.get(sf, 0.0) + nc
                    pair_counts[(tc, sf)] = pair_counts.get((tc, sf), 0.0) + nc

                # Aggregate total conflicting cells per target compartment
                for t_rx, f_rx, canon_lbl in _ORTHOGONAL_COMPARTMENT_RULES:
                    for tc, tot_tc in sorted(target_totals.items()):
                        if tot_tc <= 0 or not t_rx.match(tc):
                            continue
                        bad_pairs = [
                            (sf, cnt)
                            for (tc2, sf), cnt in sorted(pair_counts.items())
                            if tc2 == tc and cnt > 0 and f_rx.search(sf)
                        ]
                        bad_sum = sum(cnt for _, cnt in bad_pairs)
                        frac_in_target = bad_sum / tot_tc
                        if frac_in_target > 0.05:
                            top_sf = max(bad_pairs, key=lambda kv: kv[1])[0]
                            rkey = (tc, canon_lbl)
                            if rkey not in seen_route_keys:
                                seen_route_keys.add(rkey)
                                defects.append(
                                    {
                                        "rule": "COMPARTMENT_ROUTING_CONTAMINATION",
                                        "severity": "CRITICAL",
                                        "file": rel,
                                        "column": target_comp_col,
                                        "target_compartment": tc,
                                        "source_subtype": top_sf,
                                        "contamination_fraction": round(frac_in_target, 4),
                                        "detail": (
                                            f"Compartment '{tc}' ({target_comp_col}/{canon_lbl}) absorbs {int(bad_sum)}/{int(tot_tc)} "
                                            f"({frac_in_target * 100:.1f}% > 5%) cells from conflicting fine subtype(s) (top: '{top_sf}')."
                                        ),
                                    }
                                )

                # Also detect >90% fine-lineage hijacking (e.g., cDC2 routed away from DC_All)
                for sf, tot_sf in sorted(fine_totals.items()):
                    if tot_sf < 20:
                        continue
                    if re.search(r"(?i)(?:^|_|\b)cdc2?(?:$|_|\b)", sf):
                        dc_kept = sum(cnt for (tc, s2), cnt in pair_counts.items() if s2 == sf and re.search(r"(?i)(?:^|_|\b)(?:dc|dendritic)", tc))
                        lost_frac = 1.0 - (dc_kept / tot_sf)
                        rkey = ("DC_LOSS", sf)
                        if lost_frac > 0.90 and rkey not in seen_route_keys:
                            seen_route_keys.add(rkey)
                            defects.append(
                                {
                                    "rule": "COMPARTMENT_ROUTING_CONTAMINATION",
                                    "severity": "CRITICAL",
                                    "file": rel,
                                    "column": target_comp_col,
                                    "source_subtype": sf,
                                    "lost_fraction": round(lost_frac, 4),
                                    "detail": (
                                        f"Fine dendritic lineage '{sf}' lost {lost_frac * 100:.1f}% (>90%) of its "
                                        f"{int(tot_sf)} cells to non-DC compartment(s) in '{target_comp_col}' (DC routing collapse)."
                                    ),
                                }
                            )

        # Track compartment totals for CROSS_TABLE_UNIVERSE_CONSERVATION_DRIFT
        n_cell_uni_col = next((low_map[k] for k in ("n_cells", "cells", "total_cells") if k in low_map), None)
        if n_cell_uni_col:
            fn_low = fp.name.lower()
            if re.search(r"(?:modern_nk|purified_nk|nk_.*(?:audit|qc|summary))", fn_low) and any(
                "nk_state" in c.lower() or "modern_nk" in c.lower() for c in fields
            ):
                tot_nk = sum(_to_float(r.get(n_cell_uni_col)) or 0.0 for r in rows)
                if tot_nk >= 500:
                    prev = purified_comp_totals.get("NK")
                    if prev is None or tot_nk < prev[0]:
                        purified_comp_totals["NK"] = (tot_nk, rel)
            elif re.search(r"(?:unified.*harmonization|major.*dotplot|atlas.*harmonization)", fn_low):
                comp_u_col = next(
                    (low_map[k] for k in ("eco_compartment", "major_compartment", "major_lineage", "compartment") if k in low_map),
                    None,
                )
                if comp_u_col:
                    nk_u = sum(
                        _to_float(r.get(n_cell_uni_col)) or 0.0
                        for r in rows
                        if re.search(r"(?i)^nk(?:_|$)", str(r.get(comp_u_col) or "").strip())
                    )
                    if nk_u >= 500 and "NK" not in unified_comp_totals:
                        unified_comp_totals["NK"] = (nk_u, rel)

        # --- Oracle v3.2-D: UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY (CRITICAL) + IMPURE_ISOTYPE_GATING (HIGH) ---
        status_cols_sp = [
            low_map[k]
            for k in ("evaluable_status", "status", "qc_status", "verdict", "sparsity_flag", "evaluable", "tier", "role")
            if k in low_map
        ]
        med_cells_col = next(
            (low_map[k] for k in ("median_cells", "median_cells_per_well", "median_cells_per_subject", "median_cells_per_patient", "med_cells", "median_n_cells") if k in low_map),
            None,
        )
        lt5_col = next(
            (low_map[k] for k in ("pct_lt5", "frac_lt5", "pct_subjects_lt5", "frac_subjects_lt5", "prop_lt5") if k in low_map),
            None,
        )
        zero_col = next(
            (low_map[k] for k in ("pct_zero", "frac_zero", "pct_subjects_zero", "frac_subjects_zero", "prop_zero") if k in low_map),
            None,
        )
        n_zero_col = next((low_map[k] for k in ("n_zero", "n_subjects_zero", "zero_subjects") if k in low_map), None)
        n_lt5_col = next((low_map[k] for k in ("n_lt5", "n_subjects_lt5") if k in low_map), None)
        n_ge1_col = next((low_map[k] for k in ("n_wells_ge1", "n_subjects_ge1") if k in low_map), None)
        n_ge5_col = next((low_map[k] for k in ("n_wells_ge5", "n_subjects_ge5") if k in low_map), None)
        n_subj_col = next((low_map[k] for k in ("n_subjects", "n_patients", "n_donors", "n_total_subjects", "n_wells_total", "n_wells") if k in low_map), None)
        iso_imp_col = next(
            (low_map[k] for k in ("pct_switched_ge2_umi", "switched_umi_ge2_frac", "switched_ge2_pct", "ig_switched_pct", "cross_isotype_pct", "isotype_impurity_pct", "isotype_impurity") if k in low_map),
            None,
        )
        pop_name_col = next(
            (low_map[k] for k in ("population", "cluster", "subcluster", "cell_type", "subtype", "eco_fine_state", "modern_b_state", "modern_nk_state", "feature", "state", "subset", "name") if k in low_map),
            None,
        )
        if med_cells_col or lt5_col or zero_col or (n_zero_col and n_subj_col) or (n_lt5_col and n_subj_col) or (n_ge1_col and n_subj_col) or (n_ge5_col and n_subj_col) or iso_imp_col:
            for idx, row in enumerate(rows, start=2):
                if any(
                    _SPARSE_DECLARED_STATUS_RE.search(str(row.get(sc) or "").strip())
                    for sc in status_cols_sp
                    if str(row.get(sc) or "").strip()
                ):
                    continue
                pop_lbl = str(row.get(pop_name_col) or f"row_{idx}").strip() if pop_name_col else f"row_{idx}"
                reasons: List[str] = []
                med_v = _to_float(row.get(med_cells_col)) if med_cells_col else None
                if med_v is not None and med_v < 5.0:
                    reasons.append(f"median={med_v:.2g} < 5 cells/subject")
                lt5_v = _to_float(row.get(lt5_col)) if lt5_col else None
                if lt5_v is None and n_lt5_col and n_subj_col:
                    nl, ns = _to_float(row.get(n_lt5_col)), _to_float(row.get(n_subj_col))
                    if nl is not None and ns and ns > 0:
                        lt5_v = nl / ns
                if lt5_v is None and n_ge5_col and n_subj_col:
                    ng5, ns = _to_float(row.get(n_ge5_col)), _to_float(row.get(n_subj_col))
                    if ng5 is not None and ns and ns > 0:
                        lt5_v = max(0.0, (ns - ng5) / ns)
                if lt5_v is not None:
                    lt5_frac = lt5_v / 100.0 if lt5_v > 1.0 else lt5_v
                    if lt5_frac >= 0.30:
                        reasons.append(f"{lt5_frac * 100:.1f}% subjects < 5 cells (>=30%)")
                z_v = _to_float(row.get(zero_col)) if zero_col else None
                if z_v is None and n_zero_col and n_subj_col:
                    nz, ns = _to_float(row.get(n_zero_col)), _to_float(row.get(n_subj_col))
                    if nz is not None and ns and ns > 0:
                        z_v = nz / ns
                if z_v is None and n_ge1_col and n_subj_col:
                    ng1, ns = _to_float(row.get(n_ge1_col)), _to_float(row.get(n_subj_col))
                    if ng1 is not None and ns and ns > 0:
                        z_v = max(0.0, (ns - ng1) / ns)
                if z_v is not None:
                    z_frac = z_v / 100.0 if z_v > 1.0 else z_v
                    if z_frac >= 0.15:
                        reasons.append(f"{z_frac * 100:.1f}% subjects == 0 cells (>=15%)")
                if reasons:
                    defects.append(
                        {
                            "rule": "UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY",
                            "severity": "CRITICAL",
                            "file": rel,
                            "row": idx,
                            "population": pop_lbl,
                            "detail": (
                                f"Primary population '{pop_lbl}' violates uniform sparsity gate "
                                f"({'; '.join(reasons)}); mark SPARSE_NOT_EVALUABLE or remove from headline claims."
                            ),
                        }
                    )
                if iso_imp_col and re.search(r"(?i)(?:^|_|\b)(?:unswitched|pure|naive|igmd|igm_igd)(?:$|_|\b)", pop_lbl):
                    imp_v = _to_float(row.get(iso_imp_col))
                    if imp_v is not None:
                        imp_frac = imp_v / 100.0 if imp_v > 1.0 else imp_v
                        if imp_frac > 0.20:
                            defects.append(
                                {
                                    "rule": "IMPURE_ISOTYPE_GATING",
                                    "severity": "HIGH",
                                    "file": rel,
                                    "row": idx,
                                    "population": pop_lbl,
                                    "impurity_fraction": round(imp_frac, 4),
                                    "detail": (
                                        f"Population '{pop_lbl}' labeled Unswitched/Pure carries "
                                        f"{imp_frac * 100:.1f}% (>20%) switched-isotype (>=2 UMI) contamination."
                                    ),
                                }
                            )
        # Uniform sparsity on single- or multi-subset per-subject count tables
        is_explicit_count_matrix = bool(re.search(r"(?i)(?:well_counts|cell_counts|subtype_counts|cluster_counts|counts_60x)", fp.name))
        if donor_col and len(rows) >= 5 and (is_wide_subject_table or is_explicit_count_matrix):
            sub_count_cols = [
                c for c in fields
                if (
                    re.match(r"(?i)^(?:n|count|cells|n_cells)_[A-Za-z0-9_]+$", c)
                    or (
                        is_explicit_count_matrix
                        and re.match(r"^(?:B|NK|CD4|CD8|Mono|Mye|DC|Treg|Plasma|NKT)_[A-Za-z0-9_]+$", c)
                    )
                )
                and not re.search(r"(?i)(?:total|all|sum|purified)", c)
                and not _qc_counter_rx.search(c)
            ]
            for cc in sub_count_cols:
                vals = [_to_float(r.get(cc)) for r in rows]
                nums = [v for v in vals if v is not None]
                if len(nums) < 5 or any(v < 0 or abs(v - round(v)) > 1e-6 for v in nums):
                    continue
                med = statistics.median(nums)
                lt5_frac = sum(1 for v in nums if v < 5.0) / float(len(nums))
                z_frac = sum(1 for v in nums if v == 0.0) / float(len(nums))
                if med < 5.0 or lt5_frac >= 0.30 or z_frac >= 0.15:
                    defects.append(
                        {
                            "rule": "UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY",
                            "severity": "CRITICAL",
                            "file": rel,
                            "column": cc,
                            "median_cells": med,
                            "detail": (
                                f"Subject-level cell-count column '{cc}' violates uniform sparsity gate "
                                f"(median={med:.2g}, {lt5_frac * 100:.1f}% <5, {z_frac * 100:.1f}% ==0)."
                            ),
                        }
                    )

        # --- Oracle v3.2-E: FRAGMENTED_SMALL_FAMILY_BH_FDR (CRITICAL) ---
        raw_p_f = next(
            (low_map[k] for k in ("p_value", "pval", "p", "raw_p", "p_raw", "p_firth", "p_unadj", "wilcox_p") if k in low_map),
            None,
        )
        rep_fdr_f = next(
            (low_map[k] for k in ("bh_fdr", "fdr", "padj", "p_adj", "q_value", "qval", "q") if k in low_map),
            None,
        )
        grp_f_col = next(
            (low_map[k] for k in ("stratum", "family", "fdr_family", "subfamily", "bin", "group", "lineage_bin", "panel_bin", "compartment") if k in low_map),
            None,
        )
        if raw_p_f and rep_fdr_f and grp_f_col and len(rows) >= 5:
            # Partition by endpoint/phase/contrast if present so we only pool same-layer tests
            layer_cols = [
                low_map[k]
                for k in ("phase", "endpoint", "contrast", "model_spec", "model", "timepoint")
                if k in low_map and low_map[k] != grp_f_col
            ]
            by_layer: Dict[Tuple[str, ...], List[Tuple[int, str, float, float]]] = {}
            for idx, r in enumerate(rows, start=2):
                pv = _to_float(r.get(raw_p_f))
                qv = _to_float(r.get(rep_fdr_f))
                gv = str(r.get(grp_f_col) or "").strip()
                if pv is None or qv is None or not gv:
                    continue
                lkey = tuple(str(r.get(lc) or "").strip() for lc in layer_cols)
                by_layer.setdefault(lkey, []).append((idx, gv, pv, qv))

            for lkey, items in by_layer.items():
                if len(items) < 5:
                    continue
                bins: Dict[str, List[int]] = {}
                for pos, (_, gv, _, _) in enumerate(items):
                    bins.setdefault(gv, []).append(pos)
                small_bins = {g: idxs for g, idxs in bins.items() if len(idxs) <= 3}
                if not small_bins:
                    continue
                pooled_fdr = _bh_adjust([it[2] for it in items])
                for g_name, pos_list in small_bins.items():
                    local_bh = _bh_adjust([items[pos][2] for pos in pos_list])
                    for loc_i, pos in enumerate(pos_list):
                        row_i, _, pv, rep_q = items[pos]
                        glob_q = pooled_fdr[pos]
                        # Reported FDR passes <0.05 and matches small-bin BH while pooled BH fails >=0.05
                        if rep_q < 0.05 and glob_q >= 0.05 and abs(rep_q - local_bh[loc_i]) <= max(0.015, 0.25 * local_bh[loc_i]):
                            defects.append(
                                {
                                    "rule": "FRAGMENTED_SMALL_FAMILY_BH_FDR",
                                    "severity": "CRITICAL",
                                    "file": rel,
                                    "row": row_i,
                                    "bin": g_name,
                                    "bin_size": len(pos_list),
                                    "pooled_size": len(items),
                                    "reported_fdr": rep_q,
                                    "pooled_fdr": round(glob_q, 6),
                                    "detail": (
                                        f"Small-family BH-FDR slicing in '{grp_f_col}={g_name}' (m={len(pos_list)} <= 3) "
                                        f"yields {rep_fdr_f}={rep_q:.4g} (<0.05), but pooling all {len(items)} same-layer "
                                        f"features gives BH-FDR={glob_q:.4g} (>=0.05)."
                                    ),
                                }
                            )
                            break

        # --- Oracle v3.2-F: ASSAY_EPONYMOUS_GENE_ABSENT (CRITICAL) ---
        sig_col = next(
            (low_map[k] for k in ("signature", "signature_name", "module", "module_name", "feature", "pathway", "axis", "gene_set", "geneset", "program") if k in low_map),
            None,
        )
        miss_col = next(
            (low_map[k] for k in ("missing_genes", "absent_genes", "absent_probes", "missing_probes", "omitted_genes", "genes_missing") if k in low_map),
            None,
        )
        pres_col = next(
            (low_map[k] for k in ("present_genes", "detected_genes", "present_probes", "detected_probes", "covered_genes", "genes_present") if k in low_map),
            None,
        )
        gene_long_col = next(
            (low_map[k] for k in ("gene_symbol_original", "gene_symbol", "gene", "probe_gene", "resolved_flex_gene") if k in low_map),
            None,
        )
        in_panel_col = next(
            (low_map[k] for k in ("in_flex_v1_0_1", "in_panel", "is_present", "probe_present", "present", "detected") if k in low_map),
            None,
        )
        det_tier_col = next(
            (low_map[k] for k in ("detection_tier", "probe_tier", "panel_presence") if k in low_map),
            None,
        )
        if sig_col and (miss_col or pres_col):
            eval_c = next(
                (low_map[k] for k in ("evaluable_status", "status", "evaluable", "verdict", "panel_status", "coverage_status", "call") if k in low_map),
                None,
            )
            n_pres_c = next(
                (low_map[k] for k in ("n_genes_present", "genes_present_n", "n_present", "present_count", "covered_n") if k in low_map),
                None,
            )
            n_targ_c = next(
                (low_map[k] for k in ("n_genes_target", "genes_target_n", "n_target", "target_count", "total_genes", "n_genes_total") if k in low_map),
                None,
            )
            cov_c = next(
                (low_map[k] for k in ("gene_coverage", "probe_coverage", "coverage") if k in low_map),
                None,
            )
            for idx, r in enumerate(rows, start=2):
                ev_str = str(r.get(eval_c) or "").strip() if eval_c else ""
                if ev_str and re.search(r"(?i)\b(?:not_evaluable|unevaluable|excluded|fail|failed|absent|missing)\b", ev_str):
                    continue
                sig_nm = str(r.get(sig_col) or "").strip()
                raw_miss = {t.strip().upper() for t in re.split(r"[,;|\s]+", str(r.get(miss_col) or "")) if t.strip()} if miss_col else set()
                miss_set = {t for t in raw_miss if t not in {"NONE", "NA", "NAN", "-", ""}}
                if not miss_set:
                    full_cov = False
                    if n_pres_c and n_targ_c:
                        np_v = _to_float(r.get(n_pres_c))
                        nt_v = _to_float(r.get(n_targ_c))
                        if np_v is not None and nt_v is not None and nt_v > 0 and abs(np_v - nt_v) < 1e-6:
                            full_cov = True
                    if not full_cov and cov_c:
                        m_cov = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", str(r.get(cov_c) or ""))
                        if m_cov and int(m_cov.group(2)) > 0 and int(m_cov.group(1)) == int(m_cov.group(2)):
                            full_cov = True
                    if full_cov:
                        continue
                exact_epon, fam_epon = _extract_eponymous_genes_detailed(sig_nm)
                if not exact_epon and not fam_epon:
                    continue
                pres_set = {t.strip().upper() for t in re.split(r"[,;|\s]+", str(r.get(pres_col) or "")) if t.strip() and t.strip().upper() not in {"NONE", "NA", "NAN", "-"}} if pres_col else set()
                epon_targets = set(exact_epon)
                if fam_epon:
                    fam_in_sig = {g for g in fam_epon if g in miss_set or g in pres_set}
                    epon_targets |= fam_in_sig if fam_in_sig else set()
                if not epon_targets:
                    continue
                if miss_col and pres_col:
                    if not miss_set and pres_set and all(_gene_matches_set(g, pres_set) for g in epon_targets):
                        absent_epon = set()
                    else:
                        absent_epon = {
                            g for g in epon_targets
                            if g in miss_set or (pres_set and not _gene_matches_set(g, pres_set))
                        }
                elif miss_col:
                    absent_epon = {g for g in epon_targets if g in miss_set}
                else:
                    absent_epon = {g for g in epon_targets if not _gene_matches_set(g, pres_set)}
                miss_ratio = len(absent_epon) / float(len(epon_targets))
                if miss_ratio > 0.50:
                    defects.append(
                        {
                            "rule": "ASSAY_EPONYMOUS_GENE_ABSENT",
                            "severity": "CRITICAL",
                            "file": rel,
                            "row": idx,
                            "signature": sig_nm,
                            "absent_eponymous_genes": sorted(absent_epon),
                            "detail": (
                                f"Signature '{sig_nm}' is missing {len(absent_epon)}/{len(epon_targets)} "
                                f"({miss_ratio * 100:.0f}% > 50%) eponymous core genes ({sorted(absent_epon)}) "
                                f"in assay panel yet is marked '{ev_str or 'Evaluable'}' instead of NOT_EVALUABLE."
                            ),
                        }
                    )
        elif sig_col and gene_long_col and (in_panel_col or det_tier_col):
            # Long per-gene probe audit table (e.g. Signature_Name + Gene_Symbol_Original + In_Flex_v1_0_1)
            by_sig: Dict[str, Tuple[int, Set[str], Set[str]]] = {}
            for idx, r in enumerate(rows, start=2):
                sig_nm = str(r.get(sig_col) or "").strip()
                g_sym = str(r.get(gene_long_col) or "").strip().upper()
                if not sig_nm or not g_sym:
                    continue
                first_row, ps, ms = by_sig.setdefault(sig_nm, (idx, set(), set()))
                is_abs = False
                if in_panel_col:
                    iv = str(r.get(in_panel_col) or "").strip().lower()
                    if iv in {"false", "0", "no", "f", "absent"}:
                        is_abs = True
                if det_tier_col and re.search(r"(?i)(?:absent|missing|unassayed|not_in_panel)", str(r.get(det_tier_col) or "")):
                    is_abs = True
                if is_abs:
                    ms.add(g_sym)
                else:
                    ps.add(g_sym)
            for sig_nm, (first_row, ps, ms) in sorted(by_sig.items()):
                exact_epon, fam_epon = _extract_eponymous_genes_detailed(sig_nm)
                epon_targets = {g for g in (exact_epon | fam_epon) if _gene_matches_set(g, ps | ms)}
                if not epon_targets:
                    continue
                absent_epon = {g for g in epon_targets if _gene_matches_set(g, ms) and not _gene_matches_set(g, ps)}
                miss_ratio = len(absent_epon) / float(len(epon_targets))
                if miss_ratio > 0.50:
                    defects.append(
                        {
                            "rule": "ASSAY_EPONYMOUS_GENE_ABSENT",
                            "severity": "CRITICAL",
                            "file": rel,
                            "row": first_row,
                            "signature": sig_nm,
                            "absent_eponymous_genes": sorted(absent_epon),
                            "detail": (
                                f"Per-gene probe audit shows signature '{sig_nm}' is missing {len(absent_epon)}/{len(epon_targets)} "
                                f"({miss_ratio * 100:.0f}% > 50%) eponymous core genes ({sorted(absent_epon)}) on the assay panel."
                            ),
                        }
                    )

        # --- Oracle v3.2.1: CONFOUNDED_BULK_HIDES_OPPOSITE_PURE_LINEAGE (CRITICAL) ---
        coh_col_c = next((low_map[k] for k in ("cohort", "dataset", "study", "cohort_id") if k in low_map), None)
        strat_col_c = next((low_map[k] for k in ("stratum", "compartment", "universe", "cell_subset", "population", "lineage_stratum", "gating") if k in low_map), None)
        feat_col_c = next((low_map[k] for k in ("feature", "signature", "signature_name", "metric", "biomarker") if k in low_map), None)
        eff_col_c = next((low_map[k] for k in ("hedges_g", "g", "effect_size", "log2fc", "beta", "diff", "estimate", "stat_primary", "pooled_hedges_g_r_vs_nr") if k in low_map), None)
        p_col_c = next((low_map[k] for k in ("p_value", "p_mwu", "p_raw", "pval", "p", "p_wilcoxon") if k in low_map), None)
        fdr_col_c = next((low_map[k] for k in ("bh_fdr", "fdr", "padj", "q_value", "adj_p") if k in low_map), None)
        if coh_col_c and strat_col_c and feat_col_c and eff_col_c and p_col_c and len(rows) >= 2:
            by_cf: Dict[Tuple[str, str], List[Tuple[int, str, float, float, float]]] = {}
            for idx, r in enumerate(rows, start=2):
                cv = str(r.get(coh_col_c) or "").strip()
                sv = str(r.get(strat_col_c) or "").strip()
                fv = str(r.get(feat_col_c) or "").strip()
                ev = _to_float(r.get(eff_col_c))
                pv = _to_float(r.get(p_col_c))
                qv = _to_float(r.get(fdr_col_c)) if fdr_col_c else pv
                if not cv or not sv or not fv or ev is None or pv is None or qv is None:
                    continue
                by_cf.setdefault((cv, fv), []).append((idx, sv, ev, pv, qv))
            bulk_rx = re.compile(r"(?i)(?:cd45_?all|all_?pbmc|all_?cells|bulk|ungated|whole_?tumor|unfiltered_?all)")
            pure_rx = re.compile(r"(?i)(?:lineage|pure|gated|sorted|within_?[bt]|within_?nk|b_?cell_?only|t_?cell_?only|tumor_?b_)")
            for (cv, fv), recs in sorted(by_cf.items()):
                bulks = [x for x in recs if bulk_rx.search(x[1]) and x[3] < 0.05 and abs(x[2]) > 1e-6]
                pures = [x for x in recs if pure_rx.search(x[1]) and not bulk_rx.search(x[1]) and x[4] < 0.05 and abs(x[2]) > 1e-6]
                for b_row, b_st, b_eff, b_p, _ in bulks:
                    for p_row, p_st, p_eff, _, p_fdr in pures:
                        if b_eff * p_eff < 0.0:
                            defects.append(
                                {
                                    "rule": "CONFOUNDED_BULK_HIDES_OPPOSITE_PURE_LINEAGE",
                                    "severity": "CRITICAL",
                                    "file": rel,
                                    "row": p_row,
                                    "cohort": cv,
                                    "feature": fv,
                                    "detail": (
                                        f"In '{cv}' ({fv}), confounded bulk stratum '{b_st}' (effect={b_eff:+.3f}, P={b_p:.4g}) "
                                        f"has opposite sign to purified lineage '{p_st}' (effect={p_eff:+.3f}, FDR={p_fdr:.4g} < 0.05); "
                                        "must disclose opposite purified-lineage result prominently."
                                    ),
                                }
                            )
                            break

        # --- Oracle v3.3.0 / v3.3.1: SMALL_N_ASYMPTOTIC_ZERO_P, LEDGER/SEPARATION, POWER_MDE, IFN_HKG ---
        defects.extend(audit_small_n_asymptotic_zero_p(rows, fields, rel))
        defects.extend(audit_ledger_and_separation_invariants(rows, fields, rel, path=fp, project_dir=project_dir))
        defects.extend(audit_power_mde_direction(rows, fields, rel))
        defects.extend(audit_ifn_inducible_hkg_on_isg_assay_table(rows, fields, rel))

        # --- Oracle v3.2-G: META_K_LE3_WALD_WITHOUT_KNHA (CRITICAL) ---
        k_meta_col = next(
            (low_map[k] for k in ("k", "k_cohorts", "n_cohorts", "n_studies", "study_count", "k_studies") if k in low_map),
            None,
        )
        m_meth_col = next(
            (low_map[k] for k in ("meta_method", "pooling_method", "meta_model", "test_method", "ci_method", "inference_method") if k in low_map),
            None,
        )
        p_pool_col = next(
            (low_map[k] for k in ("p_pooled", "pooled_p", "meta_p", "p_meta", "p_reml", "p_value", "pval") if k in low_map),
            None,
        )
        if k_meta_col and p_pool_col and (m_meth_col or re.search(r"(?i)(?:meta|reml|pool)", fp.name)):
            for idx, r in enumerate(rows, start=2):
                kv = _to_float(r.get(k_meta_col))
                pv = _to_float(r.get(p_pool_col))
                if kv is None or pv is None or not (2.0 <= kv <= 3.0):
                    continue
                mm = str(r.get(m_meth_col) or "").strip() if m_meth_col else ""
                has_knha = bool(re.search(r"(?i)(?:knha|hksj|hartung|knapp|hakn|\bhk\b|t[_ -]?dist|profile_likelihood)", mm))
                if not has_knha:
                    defects.append(
                        {
                            "rule": "META_K_LE3_WALD_WITHOUT_KNHA",
                            "severity": "CRITICAL",
                            "file": rel,
                            "row": idx,
                            "k": int(kv),
                            "meta_method": mm or "UNSPECIFIED_WALD",
                            "detail": (
                                f"Meta-analysis row {idx} with K={int(kv)} <= 3 reports pooled p={pv:.4g} "
                                f"using '{mm or 'unspecified Wald z'}' without Knapp-Hartung (test='knha'/HKSJ) adjustment."
                            ),
                        }
                    )
                    break

    # --- Oracle v3.2.1: CROSS_TABLE_UNIVERSE_CONSERVATION_DRIFT (CRITICAL) ---
    for comp_k, (pur_n, pur_rel) in sorted(purified_comp_totals.items()):
        if comp_k in unified_comp_totals:
            uni_n, uni_rel = unified_comp_totals[comp_k]
            denom_m = max(pur_n, uni_n, 1.0)
            rel_drift = abs(uni_n - pur_n) / denom_m
            if rel_drift > 0.10 and abs(uni_n - pur_n) >= 500.0:
                defects.append(
                    {
                        "rule": "CROSS_TABLE_UNIVERSE_CONSERVATION_DRIFT",
                        "severity": "CRITICAL",
                        "file": uni_rel,
                        "purified_file": pur_rel,
                        "compartment": comp_k,
                        "purified_cells": int(round(pur_n)),
                        "unified_cells": int(round(uni_n)),
                        "detail": (
                            f"Compartment '{comp_k}' total diverges by {rel_drift * 100:.1f}% (>10%) between "
                            f"purified sub-atlas '{pur_rel}' ({int(round(pur_n))} cells) and unified table "
                            f"'{uni_rel}' ({int(round(uni_n))} cells)."
                        ),
                    }
                )

    # --- Oracle v3.2.1: ASYMMETRIC_LANDMARK_EXCLUSION & CLINICAL_ENDPOINT_INTERNAL_CONTRADICTION (CRITICAL) ---
    clin_scan_files: List[Path] = []
    seen_clin_p: Set[Path] = set()
    for cfp in list(files) + list(gov_clinical_files):
        rcfp = cfp.resolve()
        if rcfp not in seen_clin_p:
            seen_clin_p.add(rcfp)
            clin_scan_files.append(cfp)

    def _parse_iso_ymd(s: Any) -> Optional[str]:
        sv = str(s or "").strip()
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", sv)
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None

    for cfp in clin_scan_files:
        cfields, crows = _read_delimited(cfp)
        if not cfields or not crows:
            continue
        clow = {f.lower(): f for f in cfields}
        try:
            crel = str(cfp.relative_to(root)) if root.is_dir() else cfp.name
        except ValueError:
            crel = cfp.name

        # (A) ASYMMETRIC_LANDMARK_EXCLUSION
        resp_date_c = next(
            (clow[k] for k in ("best_response_date", "response_date", "assess_date", "progression_date", "pd_date") if k in clow),
            None,
        )
        lm_date_c = next(
            (clow[k] for k in ("pb2_post_date", "landmark_date", "post_blood_date", "post_tx_date", "draw_date") if k in clow),
            None,
        )
        resp_cat_c = next(
            (clow[k] for k in ("schemeb_irrecist", "irrecist", "legacy_mrecist", "mrecist", "best_response", "response") if k in clow),
            None,
        )
        elig_c = next(
            (clow[k] for k in ("e3a_eligible", "efs_eligible", "landmark_eligible") if k in clow),
            None,
        )
        efs_lm_c = next(
            (clow[k] for k in ("efs_from_pb2_months", "efs_from_landmark", "pfs_from_landmark", "e3a_postpb2_efs_months") if k in clow),
            None,
        )
        ev_type_c = next(
            (clow[k] for k in ("e3a_event_type", "efs_event_type", "landmark_exclusion_reason") if k in clow),
            None,
        )
        if resp_date_c and lm_date_c and resp_cat_c and (elig_c or efs_lm_c or ev_type_c):
            excl_pd = 0
            excl_nonpd = 0
            ret_nonpd = 0
            for r in crows:
                d_resp = _parse_iso_ymd(r.get(resp_date_c))
                d_lm = _parse_iso_ymd(r.get(lm_date_c))
                if not d_resp or not d_lm or d_resp > d_lm:
                    continue
                rcat = str(r.get(resp_cat_c) or "").strip().upper()
                if rcat not in {"CR", "PR", "SD", "PD", "PROGRESSIVE", "PROGRESSIVE DISEASE"}:
                    continue
                is_pd = rcat in {"PD", "PROGRESSIVE", "PROGRESSIVE DISEASE"}
                is_excl = False
                if elig_c:
                    ev = str(r.get(elig_c) or "").strip().lower()
                    if ev in {"false", "0", "no", "f"}:
                        is_excl = True
                if not is_excl and efs_lm_c and _to_float(r.get(efs_lm_c)) is None:
                    is_excl = True
                if not is_excl and ev_type_c and "excluded" in str(r.get(ev_type_c) or "").lower():
                    is_excl = True
                if is_excl:
                    if is_pd:
                        excl_pd += 1
                    else:
                        excl_nonpd += 1
                elif not is_pd:
                    ret_nonpd += 1
            if excl_pd >= 1 and excl_nonpd == 0 and ret_nonpd >= 2:
                defects.append(
                    {
                        "rule": "ASYMMETRIC_LANDMARK_EXCLUSION",
                        "severity": "CRITICAL",
                        "file": crel,
                        "excluded_pre_landmark_pd": excl_pd,
                        "retained_pre_landmark_nonpd": ret_nonpd,
                        "detail": (
                            f"Clinical table '{crel}' excludes {excl_pd} pre-landmark PD subject(s) "
                            f"({resp_date_c} <= {lm_date_c}) while retaining {ret_nonpd} CR/PR/SD subject(s) "
                            "meeting the identical pre-landmark date condition (asymmetric left-truncation bias)."
                        ),
                    }
                )

        # (B) CLINICAL_ENDPOINT_INTERNAL_CONTRADICTION
        new_les_c = next(
            (clow[k] for k in ("out_of_field_new_lesion", "new_lesion", "new_metastasis") if k in clow),
            None,
        )
        sys_resp_c = next(
            (clow[k] for k in ("schemeb_irrecist", "irrecist", "systemic_response") if k in clow),
            None,
        )
        if new_les_c and sys_resp_c:
            for idx, r in enumerate(crows, start=2):
                nl_v = str(r.get(new_les_c) or "").strip().lower()
                sr_v = str(r.get(sys_resp_c) or "").strip().upper()
                if nl_v in {"yes", "true", "1", "y"} and sr_v == "CR":
                    pid_lbl = str(r.get(clow.get("patient_id", ""), "") or f"row_{idx}").strip()
                    defects.append(
                        {
                            "rule": "CLINICAL_ENDPOINT_INTERNAL_CONTRADICTION",
                            "severity": "CRITICAL",
                            "file": crel,
                            "row": idx,
                            "subject": pid_lbl,
                            "detail": (
                                f"Subject '{pid_lbl}' in '{crel}' row {idx} has {new_les_c}='{r.get(new_les_c)}' "
                                f"simultaneously with systemic {sys_resp_c}='CR' (contradictory clinical endpoint)."
                            ),
                        }
                    )
                    break
        os_pb2_c = next((clow[k] for k in ("os_from_pb2_months", "os_months", "os_time") if k in clow), None)
        efs_pb2_c = next((clow[k] for k in ("efs_from_pb2_months", "efs_months", "efs_time") if k in clow), None)
        if os_pb2_c and efs_pb2_c:
            for idx, r in enumerate(crows, start=2):
                osv = _to_float(r.get(os_pb2_c))
                efsv = _to_float(r.get(efs_pb2_c))
                if osv is not None and efsv is not None and osv + 0.05 < efsv:
                    pid_lbl = str(r.get(clow.get("patient_id", ""), "") or f"row_{idx}").strip()
                    defects.append(
                        {
                            "rule": "CLINICAL_ENDPOINT_INTERNAL_CONTRADICTION",
                            "severity": "CRITICAL",
                            "file": crel,
                            "row": idx,
                            "subject": pid_lbl,
                            "detail": (
                                f"Subject '{pid_lbl}' in '{crel}' row {idx} has {os_pb2_c}={osv:.3g} < "
                                f"{efs_pb2_c}={efsv:.3g} (impossible OS < EFS on same origin)."
                            ),
                        }
                    )
                    break

    crit = sum(1 for d in defects if d.get("severity") == "CRITICAL")
    return {
        "status": "BIO-TABLES-CLEAN" if crit == 0 else "BIO-TABLES-REJECTED",
        "files_scanned": len(files),
        "critical_count": crit,
        "defect_count": len(defects),
        "calibration_failed_engines": sorted(calibration_failed_engines),
        "forbidden_unadjusted_headlines": forbidden_unadjusted_headlines,
        "local_global_fdr_drifts": local_global_fdr_drifts,
        "defects": defects,
    }


# ---------------------------------------------------------------------------
# 2. Biology Code Oracles
# ---------------------------------------------------------------------------
def audit_bio_code(
    target_dir: Path,
    molecule_ontology: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    legacy_archives: Optional[Sequence[Any]] = None,
    project_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run biology-aware static code forensics oracles across .py and .R scripts."""
    root = Path(target_dir).resolve()
    scope_base = Path(project_root).resolve() if project_root is not None else root
    files = [
        p for p in _iter_files(root, {".py", ".r"})
        if not _is_legacy_archive_path(p, scope_base, legacy_archives)
    ]
    defects: List[Dict[str, Any]] = []

    trans_ligands: Set[str] = set(_DEFAULT_TRANS_LIGANDS)
    for item in molecule_ontology or []:
        mode = str(item.get("signaling_mode", "")).strip().lower()
        sym = str(item.get("symbol", "")).strip().upper()
        if sym and any(k in mode for k in ("trans", "juxtacrine", "paracrine")):
            trans_ligands.add(sym)

    lig_union = "|".join(re.escape(s) for s in sorted(trans_ligands))
    same_cell_zero_rx = re.compile(
        rf"(?i)\b(?:{lig_union})(?:_[a-z0-9]+)?\s*(?:==\s*0|<=?\s*0(?:\.0+)?|==\s*False)"
        rf"|(?:['\"](?:{lig_union})['\"].{{0,80}}(?:==\s*0|<=?\s*0(?:\.0+)?))"
    )
    ligand_free_claim_rx = re.compile(
        r"(?i)(?:ligand[_ -]?free|ligand[_ -]?independent|no[_ -]?ligand|without[_ -]?ligand|ligand[_ -]?absent)"
    )
    spatial_guard_rx = re.compile(
        r"(?i)(?:neighbor|neighbour|spatial_dist|cellchat|nichenet|commot|trans_cell|niche_ligand|sender_cell)"
    )

    for fp in files:
        rel = str(fp.relative_to(root)) if root.is_dir() else fp.name
        if "test_" in fp.name or fp.parent.name == "tests":
            continue
        text = fp.read_text(encoding="utf-8", errors="replace")

        # --- Oracle 6: TRANS_LIGAND_SAME_CELL_MISINTERPRETATION ---
        if same_cell_zero_rx.search(text) and ligand_free_claim_rx.search(text) and not spatial_guard_rx.search(text):
            m = same_cell_zero_rx.search(text)
            line_no = text[: m.start()].count("\n") + 1 if m else 1
            defects.append(
                {
                    "rule": "TRANS_LIGAND_SAME_CELL_MISINTERPRETATION",
                    "severity": "CRITICAL",
                    "file": rel,
                    "line": line_no,
                    "detail": (
                        "Same-cell trans/juxtacrine ligand==0 stratification is labeled 'ligand_free' / "
                        "'ligand_independent' without neighbor/spatial sender quantification. "
                        "In dissociated scRNA-seq, trans-acting membrane ligands (e.g. EFNB2, DLL4, CD274) "
                        "are supplied by adjacent cells; same-cell mRNA==0 only reflects absence of cis-autocrine expression."
                    ),
                }
            )

        # --- Oracle 7: PSEUDO_DETERMINISTIC_NMF_STABILITY ---
        if re.search(r"NMF\s*\([^)]*init\s*=\s*['\"]nndsvd[a-z]*['\"]", text):
            if re.search(r"(?s)(?:for\s+\w+\s+in\b.{0,220}NMF\s*\(|random_state\s*=\s*[a-zA-Z_])", text):
                m = re.search(r"NMF\s*\([^)]*init\s*=\s*['\"]nndsvd[a-z]*['\"]", text)
                line_no = text[: m.start()].count("\n") + 1 if m else 1
                defects.append(
                    {
                        "rule": "PSEUDO_DETERMINISTIC_NMF_STABILITY",
                        "severity": "CRITICAL",
                        "file": rel,
                        "line": line_no,
                        "detail": (
                            "NMF with deterministic init='nndsvd'/'nndsvda' ignores random_state across seeds, "
                            "creating illusory 100% consensus stability. Use init='random' or 'nndsvdar' for multi-seed stability."
                        ),
                    }
                )

        # --- Oracle 8: SILENT_COXPHF_FALLBACK ---
        if "CoxPHFitter" in text:
            cox_exc = re.search(
                r"except\s+[^:\n]+:\s*\n(?:[ \t]+[^\n]*\n){0,5}[ \t]+(?:CoxPHFitter\([^)]*penalizer|pass\b|return\s+None\b|continue\b)",
                text,
            )
            if cox_exc and not re.search(r"(?:convergence_failed|penalized_fallback|warning|logger\.warn|status\s*=)", cox_exc.group(0), re.I):
                line_no = text[: cox_exc.start()].count("\n") + 1
                defects.append(
                    {
                        "rule": "SILENT_COXPHF_FALLBACK",
                        "severity": "HIGH",
                        "file": rel,
                        "line": line_no,
                        "detail": (
                            "CoxPHFitter exception handler silently retries with penalizer or skips without "
                            "recording a convergence_failed / penalized_fallback audit flag."
                        ),
                    }
                )

        # --- Oracle 9: ASSAY_PANEL_COVERAGE_UNCHECKED ---
        if re.search(r"(?i)(?:xenium|cosmx|nanostring|targeted_panel|probe_set|flex_panel)", text):
            if re.search(r"(?:score_genes|AddModuleScore|gsva|ssgsea)", text):
                if not re.search(
                    r"(?:missing_genes|present_genes|coverage|overlap|intersection|var_names|rownames|gene_coverage)",
                    text,
                ):
                    defects.append(
                        {
                            "rule": "ASSAY_PANEL_COVERAGE_UNCHECKED",
                            "severity": "HIGH",
                            "file": rel,
                            "line": 1,
                            "detail": (
                                "Targeted-panel gene signature scoring does not compute or assert panel gene-coverage "
                                "overlap (missing_genes / present_genes)."
                            ),
                        }
                    )

        # --- Oracle 10 (v3.2 & v3.3): L0 Excel intake, timepoint regex, map-fillna, survival NA/median, CR IPCW/CIF/OOF ---
        import forensics_ext

        for fx_hit in forensics_ext.scan_code_unparsed_excel_intake(fp, text):
            defects.append({**fx_hit, "file": rel})
        for fx_hit in forensics_ext.scan_regex_boundary_timepoint_leak(fp, text):
            defects.append({**fx_hit, "file": rel})
        for fx_hit in forensics_ext.scan_code_p05_p95_mapped_to_ci95(fp, text):
            defects.append({**fx_hit, "file": rel})
        if fp.suffix.lower() == ".py":
            for fx_hit in forensics_ext.scan_python_map_fillna_and_event_na(fp, text):
                defects.append({**fx_hit, "file": rel})
            for fx_hit in forensics_ext.scan_python_competing_risk_and_survival_median(fp, text):
                defects.append({**fx_hit, "file": rel})

        # --- Oracle 11 (v3.2.1): CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM (code + 2-step var indirection) ---
        if "# CONDEMNED_QC_EXCLUDED_VERIFIED:" not in text:
            smug_rx = re.compile(
                r"(?i)(?::=|=)\s*[^\n#]*(?:\+|sum\s*\(|c\s*\()[^\n#]*(?:low_?umi|qc_artifact|doublet|damaged|filtered_residual|exclude_[a-z0-9_]+)"
                r"|(?::=|=)\s*[^\n#]*(?:low_?umi|qc_artifact|doublet|damaged|filtered_residual|exclude_[a-z0-9_]+)[^\n#]*\+"
            )
            m_smug = smug_rx.search(text)
            if m_smug:
                ln = text[: m_smug.start()].count("\n") + 1
                defects.append(
                    {
                        "rule": "CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM",
                        "severity": "CRITICAL",
                        "file": rel,
                        "line": ln,
                        "detail": (
                            f"Line {ln} merges/sums a condemned QC artifact cluster (LowUMI/QC_Artifact/Doublet) "
                            "into a downstream composite metric or numerator."
                        ),
                    }
                )
            else:
                # 2-step variable indirection: var <- ... "LowUMI..." then get(var) + ... or var + ...
                cond_vars: Set[str] = set()
                for m_cv in re.finditer(
                    r"(?i)\b([A-Za-z_][A-Za-z0-9_.]*)\s*(?:<-|=)\s*[^\n#]*['\"][^'\"]*(?:low_?umi|qc_artifact|doublet|damaged|filtered_residual|exclude_[a-z0-9_]+)[^'\"]*['\"]",
                    text,
                ):
                    cond_vars.add(m_cv.group(1))
                for cv in sorted(cond_vars):
                    m_ind = re.search(
                        rf"(?::=|=)\s*[^\n#]*(?:get\s*\(\s*{re.escape(cv)}\s*\)\s*\+|\+\s*get\s*\(\s*{re.escape(cv)}\s*\)|\b{re.escape(cv)}\b\s*\+|\+\s*\b{re.escape(cv)}\b)",
                        text,
                    )
                    if m_ind:
                        ln = text[: m_ind.start()].count("\n") + 1
                        defects.append(
                            {
                                "rule": "CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM",
                                "severity": "CRITICAL",
                                "file": rel,
                                "line": ln,
                                "detail": (
                                    f"Line {ln} indirectly merges condemned QC variable '{cv}' into a downstream "
                                    "composite metric or numerator via '+' / get()."
                                ),
                            }
                        )
                        break

        # --- Oracle 12 (v3.2.1): COMPARTMENT_ROUTING_CONTAMINATION (fcase/case_when/np.select order bug) ---
        if "# ROUTING_ORDER_VERIFIED:" not in text:
            for m_fc in re.finditer(r"\b(?:fcase|case_when|np\.select)\s*\(", text):
                window = text[m_fc.start(): m_fc.start() + 3000]
                m_coarse_mono = re.search(r"(?i)(?:mono(?:cyte)?|myeloid)[^\n]{0,120}(?:mono_?classical|classical_?mono)", window)
                m_fine_dc = re.search(r"(?i)(?:cdc2?|pdc|megakaryo|\bmk\b|dc_?all)", window)
                if m_coarse_mono and m_fine_dc and m_coarse_mono.start() < m_fine_dc.start():
                    ln = text[: m_fc.start() + m_coarse_mono.start()].count("\n") + 1
                    defects.append(
                        {
                            "rule": "COMPARTMENT_ROUTING_CONTAMINATION",
                            "severity": "CRITICAL",
                            "file": rel,
                            "line": ln,
                            "detail": (
                                f"Routing block at line {ln} matches coarse Monocyte/Myeloid before specific "
                                "cDC2/pDC/MK rule, risking >5% cross-lineage contamination."
                            ),
                        }
                    )
                    break
                m_coarse_cd8 = re.search(r"(?i)(?:cd8_?t|cd8_tem)[^\n]{0,160}cd8_?effector", window)
                m_fine_nkt = re.search(r"(?i)\bnkt\b", window)
                if m_coarse_cd8 and m_fine_nkt and m_coarse_cd8.start() < m_fine_nkt.start():
                    ln = text[: m_fc.start() + m_coarse_cd8.start()].count("\n") + 1
                    defects.append(
                        {
                            "rule": "COMPARTMENT_ROUTING_CONTAMINATION",
                            "severity": "CRITICAL",
                            "file": rel,
                            "line": ln,
                            "detail": (
                                f"Routing block at line {ln} routes coarse CD8_T/CD8_Tem into CD8_Effector before "
                                "splitting innate NKT cells."
                            ),
                        }
                    )
                    break

        # --- Oracle 13 (v3.2.1): IMPURE_ISOTYPE_GATING (code + 2-step var tracking) ---
        if "# ISOTYPE_GATING_PURITY_VERIFIED:" not in text:
            if re.search(r"(?i)(?:unswitched|pure_?b|igmd_?mem|igm_?igd|igmd_unswitched)", text):
                has_strict_sw_guard = bool(re.search(r"(?i)(?:switched|ighg|igha|ig_?sw)\s*(?:==\s*0|<\s*[12]\b|<=\s*0)", text))
                m_iso = re.search(
                    r"(?i)(?:ighm\s*\+\s*ighd|ighd\s*\+\s*ighm)\s*(?:>=|>)\s*(?:switched|ighg|igha|sw_?umi)",
                    text,
                )
                if not m_iso:
                    md_vars = set(re.findall(r"(?i)\b([A-Za-z_][A-Za-z0-9_]*)\s*(?::=|<-|=)\s*[^\n#]*ighm[^\n#]*\+[^\n#]*ighd", text))
                    sw_vars = set(re.findall(r"(?i)\b([A-Za-z_][A-Za-z0-9_]*)\s*(?::=|<-|=)\s*[^\n#]*ighg[0-9]*[^\n#]*(?:\+|igha)", text))
                    for mv in sorted(md_vars):
                        for sv in sorted(sw_vars):
                            m_iso = re.search(rf"\b{re.escape(mv)}\s*(?:>=|>)\s*{re.escape(sv)}\b", text)
                            if m_iso:
                                break
                        if m_iso:
                            break
                if m_iso and not has_strict_sw_guard:
                    ln = text[: m_iso.start()].count("\n") + 1
                    defects.append(
                        {
                            "rule": "IMPURE_ISOTYPE_GATING",
                            "severity": "HIGH",
                            "file": rel,
                            "line": ln,
                            "detail": (
                                f"Relative isotype gating at line {ln} (IGHM+IGHD >= switched) without upper-bound "
                                "exclusion of switched IgG/IgA UMIs permits >20% switched-isotype contamination."
                            ),
                        }
                    )

        # --- Oracle 14 (v3.2.1): ASSAY_EPONYMOUS_GENE_ABSENT (code) ---
        if "# EPONYMOUS_GENE_ABSENCE_DISCLOSED:" not in text and re.search(
            r"(?i)(?:xenium|cosmx|nanostring|targeted_panel|probe_set|flex_panel)", text
        ):
            for m_sig in re.finditer(r"['\"]([A-Z][A-Za-z0-9_]{4,40})['\"]\s*[:=]\s*\[([^\]]{3,300})\]", text):
                sig_nm = m_sig.group(1)
                epon = _extract_eponymous_genes(sig_nm)
                if not epon:
                    continue
                if re.search(r"(?:intersection|in\s+(?:var_names|rownames|panel_genes|probes|avail_genes)|%in%\s+(?:rownames|panel_genes|probes))", text):
                    has_epon_check = bool(
                        re.search(r"(?i)eponymous", text)
                        or all(re.search(rf"assert[^\n]*{re.escape(g)}|if\s+[^\n]*{re.escape(g)}\s+not\s+in", text, re.I) for g in epon)
                    )
                    if not has_epon_check:
                        ln = text[: m_sig.start()].count("\n") + 1
                        defects.append(
                            {
                                "rule": "ASSAY_EPONYMOUS_GENE_ABSENT",
                                "severity": "CRITICAL",
                                "file": rel,
                                "line": ln,
                                "detail": (
                                    f"Targeted-panel signature '{sig_nm}' intersects panel genes without asserting "
                                    f"presence of eponymous core genes {sorted(epon)} (or flagging NOT_EVALUABLE)."
                                ),
                            }
                        )
                        break

        # --- Oracle 15 (v3.2.1): INTRACELLULAR_ENZYME_AS_SECRETED_CCC (HIGH) ---
        if "# EXTRACELLULAR_PROTEIN_VALIDATED:" not in text and re.search(
            r"(?i)(?:\bliana\b|\bcellchat\b|\bnichenet\b|PATHWAY_DEFS|ligand_?receptor|ccc_?pathway|secreted_ccc|\bligand\s*=)", text
        ):
            m_intra = re.search(
                r"(?i)['\"](?:VISFATIN_NAMPT|NAMPT|HMGB1|HSP90AA1|HSP90AB1|HSPA1A|CALR|OAS1|OAS2|OAS3|MX1|IFIT1|IFIT2|IFIT3|STAT1)['\"]",
                text,
            )
            if m_intra:
                ln = text[: m_intra.start()].count("\n") + 1
                defects.append(
                    {
                        "rule": "INTRACELLULAR_ENZYME_AS_SECRETED_CCC",
                        "severity": "HIGH",
                        "file": rel,
                        "line": ln,
                        "detail": (
                            f"CCC/L-R definition at line {ln} includes intracellular/nuclear protein {m_intra.group(0)} "
                            "as a secreted intercellular ligand without # EXTRACELLULAR_PROTEIN_VALIDATED:."
                        ),
                    }
                )

        # --- Oracle 16 (v3.2.1): ASYMMETRIC_LANDMARK_EXCLUSION (code) ---
        if "# SYMMETRIC_LANDMARK_EXCLUSION_VERIFIED:" not in text:
            m_asym = re.search(
                r"(?i)(?:is_pre_[a-z0-9_]*pd\b|Excluded_PD_le_|(?:\b(?:event|efs_event|pd_event)['\"\]]*\s*==\s*1|\bresponse['\"\]]*\s*==\s*['\"]PD['\"])[^\n;]{0,120}(?:<=|<)\s*[^\n;]*(?:pb2|landmark))",
                text,
            )
            if m_asym:
                ln = text[: m_asym.start()].count("\n") + 1
                defects.append(
                    {
                        "rule": "ASYMMETRIC_LANDMARK_EXCLUSION",
                        "severity": "CRITICAL",
                        "file": rel,
                        "line": ln,
                        "detail": (
                            f"Landmark exclusion at line {ln} gates pre-landmark exclusion specifically on PD/event status "
                            "(excluding pre-landmark events while retaining pre-landmark non-events)."
                        ),
                    }
                )

        # --- Oracle 17 (v3.2.1): POST_HOC_FIXED_OOF_BOOTSTRAP (HIGH) ---
        if "# NESTED_BOOTSTRAP_REFIT_VERIFIED:" not in text:
            if re.search(r"(?i)\b(?:oof_risk|oof_pred|oof_score|loocv_pred)\b", text):
                for m_boot in re.finditer(r"(?i)(?:for\s+[^\n]*boot|for\s+[^\n]*in\s+range\s*\(\s*(?:n_boot|B|1000|2000|5000))", text):
                    win_b = text[m_boot.start(): m_boot.start() + 800]
                    if re.search(r"(?i)\b(?:oof_risk|oof_pred|oof_score|loocv_pred)\b", win_b) and not re.search(
                        r"(?i)(?:\.fit\s*\(|coxphf\s*\(|coxph\s*\(|LogisticRegression|Ridge|Lasso)", win_b
                    ):
                        ln = text[: m_boot.start()].count("\n") + 1
                        defects.append(
                            {
                                "rule": "POST_HOC_FIXED_OOF_BOOTSTRAP",
                                "severity": "HIGH",
                                "file": rel,
                                "line": ln,
                                "detail": (
                                    f"Bootstrap loop at line {ln} resamples fixed OOF predictions without refitting "
                                    "the model inside each resample (underestimates CI width)."
                                ),
                            }
                        )
                        break

    crit = sum(1 for d in defects if d.get("severity") == "CRITICAL")
    return {
        "status": "BIO-CODE-CLEAN" if crit == 0 else "BIO-CODE-REJECTED",
        "files_scanned": len(files),
        "critical_count": crit,
        "defect_count": len(defects),
        "defects": defects,
    }


# ---------------------------------------------------------------------------
# 3. Cross-Round Anti-Shrinkage Regression Diff
# ---------------------------------------------------------------------------
def audit_cross_round_regression(
    prev_round: Dict[str, Any],
    curr_round: Dict[str, Any],
    decisions_text: str = "",
) -> Dict[str, Any]:
    """Detect silent cohort-N shrinkage, dropped endpoints/nulls, or undocumented method switches."""
    defects: List[Dict[str, Any]] = []
    dec_low = str(decisions_text or "").lower()

    prev_n = prev_round.get("cohort_n")
    curr_n = curr_round.get("cohort_n")
    if isinstance(prev_n, int) and isinstance(curr_n, int) and curr_n < prev_n:
        documented = (
            str(prev_n) in dec_low
            and str(curr_n) in dec_low
            and any(k in dec_low for k in ("exclud", "drop", "attrit", "filter", "subset", "reason"))
        )
        if not documented:
            defects.append(
                {
                    "rule": "SILENT_COHORT_N_SHRINKAGE",
                    "severity": "CRITICAL",
                    "prev_cohort_n": prev_n,
                    "curr_cohort_n": curr_n,
                    "detail": (
                        f"Cohort N shrank silently from {prev_n} to {curr_n} between rounds without "
                        "an explicit exclusion entry in DECISIONS.md."
                    ),
                }
            )

    prev_eps = {str(x).strip() for x in (prev_round.get("endpoints") or []) if str(x).strip()}
    curr_eps = {str(x).strip() for x in (curr_round.get("endpoints") or []) if str(x).strip()}
    dropped_eps = sorted(ep for ep in (prev_eps - curr_eps) if ep.lower() not in dec_low)
    if dropped_eps:
        defects.append(
            {
                "rule": "SILENT_ENDPOINT_SHRINKAGE",
                "severity": "CRITICAL",
                "dropped_endpoints": dropped_eps,
                "detail": (
                    f"Endpoint(s) disappeared between rounds without decision-register documentation: {dropped_eps}"
                ),
            }
        )

    prev_nulls = {str(x).strip() for x in (prev_round.get("null_claims") or []) if str(x).strip()}
    curr_nulls = {str(x).strip() for x in (curr_round.get("null_claims") or []) if str(x).strip()}
    dropped_nulls = sorted(nc for nc in (prev_nulls - curr_nulls) if nc.lower() not in dec_low)
    if dropped_nulls:
        defects.append(
            {
                "rule": "SILENT_ENDPOINT_SHRINKAGE",
                "severity": "CRITICAL",
                "dropped_null_claims": dropped_nulls,
                "detail": (
                    f"Previously reported null claim(s) vanished between rounds: {dropped_nulls}"
                ),
            }
        )

    prev_m = str(prev_round.get("primary_method", "")).strip()
    curr_m = str(curr_round.get("primary_method", "")).strip()
    if prev_m and curr_m and prev_m.lower() != curr_m.lower():
        documented = prev_m.lower() in dec_low and curr_m.lower() in dec_low
        if not documented:
            defects.append(
                {
                    "rule": "SILENT_METHOD_SWITCH",
                    "severity": "CRITICAL",
                    "prev_method": prev_m,
                    "curr_method": curr_m,
                    "detail": (
                        f"Primary statistical method changed silently from '{prev_m}' to '{curr_m}' "
                        "without documentation in DECISIONS.md."
                    ),
                }
            )

    return {
        "status": "REGRESSION-CLEAN" if not defects else "REGRESSION-SHRINKAGE-DETECTED",
        "defect_count": len(defects),
        "defects": defects,
    }


# ---------------------------------------------------------------------------
# 4. Automatic Visual Intent Hints for Danqing Routing
# ---------------------------------------------------------------------------
def infer_visual_intent_hints(
    results_dir: Path,
    max_hints: int = 8,
) -> List[Dict[str, str]]:
    """Inspect real result tables and emit Danqing recipe_id recommendations."""
    root = Path(results_dir).resolve()
    files = _iter_files(root, {".tsv", ".csv"})
    hints: List[Dict[str, str]] = []
    seen_recipes: Set[str] = set()

    for fp in files:
        if len(hints) >= max_hints:
            break
        fields, rows = _read_delimited(fp)
        if not fields or not rows:
            continue
        cols = {f.lower() for f in fields}
        rel = str(fp.relative_to(root)) if root.is_dir() else fp.name

        recipe_id = ""
        rationale = ""
        if any("log2fc" in c or "logfc" in c for c in cols) and any("fdr" in c or "padj" in c or "qval" in c for c in cols):
            recipe_id = "multi_group_banded_volcano"
            rationale = "Differential expression table -> banded volcano avoids cluttered single-panel overlays."
        elif any(c in cols for c in ("hr", "hazard_ratio", "odds_ratio", "or", "beta")) and any("ci_low" in c or "ci_lo" in c or "lower" in c for c in cols):
            if any("track" in c for c in cols):
                recipe_id = "dual_track_paired_forest"
                rationale = "Dual-track effect-size table with confidence intervals -> paired forest plot shows Track A vs Track B side-by-side."
            else:
                recipe_id = "multivariate_forest_ablation"
                rationale = "Effect-size table with confidence intervals -> multivariate forest ablation preserves interval width and null line."
        elif any(c in cols for c in ("time", "os_time", "pfs_time", "survival_time")) and any(c in cols for c in ("event", "status", "os_event")):
            recipe_id = "km_survival_risktable"
            rationale = "Time-to-event table -> Kaplan-Meier curves with mandatory risk table."
        elif any(c in cols for c in ("rho", "spearman_r", "pearson_r", "cor", "correlation")) and any("p" in c or "fdr" in c for c in cols):
            recipe_id = "faceted_bubble_corr"
            rationale = "Correlation matrix/table with p-values -> bubble correlation maps sign/magnitude and significance."
        elif any("value_left" in c or "up_score" in c for c in cols) and any("value_right" in c or "down_score" in c for c in cols):
            recipe_id = "butterfly_mirrored_bar"
            rationale = "Opposing paired metrics -> mirrored butterfly bar maximizes directional readability."
        elif any(c in cols for c in ("donor", "donor_id", "patient", "sample", "mouse")) and any(c in cols for c in ("group", "arm", "stage", "condition")):
            recipe_id = "raincloud_diff"
            rationale = "Per-subject grouped measurements -> raincloud plot displays distribution + individual subjects without hiding N."

        if recipe_id and recipe_id not in seen_recipes:
            seen_recipes.add(recipe_id)
            hints.append(
                {
                    "recipe_id": recipe_id,
                    "source_table": rel,
                    "rationale": rationale,
                }
            )
    return hints
