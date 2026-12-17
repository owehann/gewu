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
        if any(part in _SKIP_DIR_NAMES or part.startswith(".") for part in p.relative_to(root).parts[:-1]):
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
}


def _extract_eponymous_genes(feature_name: str) -> Set[str]:
    """Parse explicit gene symbols embedded in a signature/feature name (e.g. GPR183_IgMD_MemB)."""
    genes: Set[str] = set()
    raw = str(feature_name or "").strip()
    if not raw:
        return genes
    for tok in re.split(r"[^A-Za-z0-9-]+", raw):
        if not tok:
            continue
        low = tok.lower()
        if low in _EPONYMOUS_GENE_ALIAS_MAP:
            genes.update(_EPONYMOUS_GENE_ALIAS_MAP[low])
            continue
        # Sub-pattern like IgM/IgD inside composite token
        if re.match(r"(?i)^igmd$", tok):
            genes.update({"IGHD", "IGHM"})
            continue
        up = tok.upper()
        if up in _NON_GENE_NAME_TOKENS:
            continue
        # Explicit HGNC-like symbol: starts with letter, contains digit or >=3 uppercase chars
        # Avoid pure lowercase prose words unless they match known alias map above.
        if re.match(r"^[A-Z][A-Z0-9-]{2,11}$", tok) and (any(ch.isdigit() for ch in tok) or len(tok) <= 6):
            # Exclude cohort/study IDs
            if re.match(r"^(?:GSE\d+|TCGA|ZENODO\d+|HRA\d+|PRJNA\d+|FAM[A-Z0-9]+|AXIS\d+|TIER\d+|FACTOR\d+|GEP\d+|CL\d+|C\d+D\d+)$", up):
                continue
            genes.add(up)
    return genes


_CONDEMNED_TAG_RE = re.compile(
    r"(?i)(?:^|_|\b)(?:exclude_[a-z0-9_]*|excluded|qc_artifact|qc_fail(?:ed)?|low_?umi|doublet|damaged|"
    r"filtered_residual|condemned|swapped|quarantine|artifact_cluster|debris)(?:$|_|\b)"
)
_EXCLUDED_ROW_STATUS_RE = re.compile(
    r"(?i)\b(?:excluded|dropped|filtered|quarantined|condemned|removed|not_evaluable|sparse_not_evaluable|exploratory_sparse|fail|failed|reject|rejected)\b"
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
# 1. Biology Table Oracles
# ---------------------------------------------------------------------------
def audit_bio_tables(
    results_dir: Path,
    causal_dag: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    project_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run biology-aware table forensics oracles across all TSV/CSV outputs."""
    root = Path(results_dir).resolve()
    files = _iter_files(root, {".tsv", ".csv"})
    defects: List[Dict[str, Any]] = []
    calibration_failed_engines: Set[str] = set()
    forbidden_unadjusted_headlines: List[Dict[str, Any]] = []
    local_global_fdr_drifts: List[Dict[str, Any]] = []

    import forensics_ext

    # Pre-pass: harvest condemned QC artifact IDs/clusters from QC/audit tables
    condemned_entities: Set[str] = set()
    scan_qc_files = list(files)
    if project_dir is not None:
        gov_dir = Path(project_dir).resolve() / "00_governance"
        if gov_dir.exists():
            scan_qc_files.extend(sorted(gov_dir.glob("*.tsv")) + sorted(gov_dir.glob("*.csv")))
    for qfp in scan_qc_files:
        qfields, qrows = _read_delimited(qfp)
        if not qfields or not qrows:
            continue
        qlow = {f.lower(): f for f in qfields}
        ent_col = next(
            (qlow[k] for k in ("cluster", "subcluster", "cell_type", "celltype", "subtype", "state", "feature", "sample_id", "sample", "entity", "name", "id") if k in qlow),
            None,
        )
        stat_col = next(
            (qlow[k] for k in ("qc_status", "qc_flag", "qc_verdict", "audit_status", "decision", "action", "status", "verdict", "role") if k in qlow),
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

    # L0 Excel XML comment check when project_dir supplied or workbooks sit under results_dir
    xl_root = Path(project_dir).resolve() if project_dir is not None else root
    defects.extend(forensics_ext.scan_excel_comments_and_intake(xl_root))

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
            r"(?i)(?:cross_donor|disconnect|missing|failed|error|warn|skipped|dropped|outlier|invalid|zero|na$|null|conflict|violation|mismatch|orphan)"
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
        is_qc_audit_tbl = bool(re.search(r"(?i)(?:qc_audit|qc_summary|condemned|excluded_list|quarantine_manifest)", fp.name))
        if condemned_entities and not is_qc_audit_tbl:
            has_analytic_col = any(
                re.search(r"(?i)(?:^p$|p_?val|fdr|padj|q_?val|hr|hazard|beta|log2?fc|hedges|loading|weight|mofa|milo|score|effect|estimate|stat|z_score|numerator|formula)", c)
                for c in fields
            )
            if has_analytic_col:
                status_c_smug = next(
                    (low_map[k] for k in ("qc_status", "status", "verdict", "action", "decision", "excluded", "filter_status") if k in low_map),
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
        target_comp_col = next(
            (low_map[k] for k in ("harmonized", "harmonized_compartment", "target_compartment", "coarse_label", "coarse_compartment", "assigned_compartment", "eco_compartment", "compartment", "target_lineage", "major_lineage") if k in low_map),
            None,
        )
        source_fine_col = next(
            (low_map[k] for k in ("fine_subtype", "fine_state", "source_subtype", "source_label", "eco_fine_state", "original_label", "subtype", "subcluster", "fine_lineage") if k in low_map),
            None,
        )
        n_cell_route_col = next(
            (low_map[k] for k in ("n_cells", "cells", "count", "n", "cell_count") if k in low_map),
            None,
        )
        if target_comp_col and source_fine_col and n_cell_route_col:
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

            for (tc, sf), cnt in sorted(pair_counts.items()):
                tot_tc = target_totals.get(tc, 0.0)
                if tot_tc <= 0 or cnt <= 0:
                    continue
                frac_in_target = cnt / tot_tc
                for t_rx, f_rx, canon_lbl in _ORTHOGONAL_COMPARTMENT_RULES:
                    if t_rx.match(tc) and f_rx.search(sf) and frac_in_target > 0.05:
                        defects.append(
                            {
                                "rule": "COMPARTMENT_ROUTING_CONTAMINATION",
                                "severity": "CRITICAL",
                                "file": rel,
                                "target_compartment": tc,
                                "source_subtype": sf,
                                "contamination_fraction": round(frac_in_target, 4),
                                "detail": (
                                    f"Compartment '{tc}' ({canon_lbl}) absorbs {int(cnt)}/{int(tot_tc)} "
                                    f"({frac_in_target * 100:.1f}% > 5%) cells from conflicting fine subtype '{sf}'."
                                ),
                            }
                        )
                        break

            # Also detect >90% fine-lineage hijacking (e.g., cDC2 routed away from DC_All)
            for sf, tot_sf in sorted(fine_totals.items()):
                if tot_sf < 20:
                    continue
                if re.search(r"(?i)(?:^|_|\b)cdc2?(?:$|_|\b)", sf):
                    dc_kept = sum(cnt for (tc, s2), cnt in pair_counts.items() if s2 == sf and re.search(r"(?i)(?:^|_|\b)(?:dc|dendritic)", tc))
                    lost_frac = 1.0 - (dc_kept / tot_sf)
                    if lost_frac > 0.90:
                        defects.append(
                            {
                                "rule": "COMPARTMENT_ROUTING_CONTAMINATION",
                                "severity": "CRITICAL",
                                "file": rel,
                                "source_subtype": sf,
                                "lost_fraction": round(lost_frac, 4),
                                "detail": (
                                    f"Fine dendritic lineage '{sf}' lost {lost_frac * 100:.1f}% (>90%) of its "
                                    f"{int(tot_sf)} cells to non-DC compartment(s) (DC routing collapse)."
                                ),
                            }
                        )

        # --- Oracle v3.2-D: UNIFORM_SPARSITY_AND_ISOTYPE_IMPURITY (CRITICAL) + IMPURE_ISOTYPE_GATING (HIGH) ---
        stat_status_c = next(
            (low_map[k] for k in ("status", "verdict", "qc_status", "sparsity_flag", "evaluable", "tier", "role") if k in low_map),
            None,
        )
        med_cells_col = next(
            (low_map[k] for k in ("median_cells", "median_cells_per_subject", "median_cells_per_patient", "med_cells", "median_n_cells") if k in low_map),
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
        n_subj_col = next((low_map[k] for k in ("n_subjects", "n_patients", "n_donors", "n_total_subjects") if k in low_map), None)
        iso_imp_col = next(
            (low_map[k] for k in ("pct_switched_ge2_umi", "switched_umi_ge2_frac", "switched_ge2_pct", "ig_switched_pct", "cross_isotype_pct", "isotype_impurity_pct", "isotype_impurity") if k in low_map),
            None,
        )
        pop_name_col = next(
            (low_map[k] for k in ("population", "cluster", "subcluster", "cell_type", "subtype", "feature", "state", "subset", "name") if k in low_map),
            None,
        )
        if med_cells_col or lt5_col or zero_col or (n_zero_col and n_subj_col) or (n_lt5_col and n_subj_col) or iso_imp_col:
            for idx, row in enumerate(rows, start=2):
                st_v = str(row.get(stat_status_c) or "").strip() if stat_status_c else ""
                if st_v and _EXCLUDED_ROW_STATUS_RE.search(st_v):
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
                if lt5_v is not None:
                    lt5_frac = lt5_v / 100.0 if lt5_v > 1.0 else lt5_v
                    if lt5_frac >= 0.30:
                        reasons.append(f"{lt5_frac * 100:.1f}% subjects < 5 cells (>=30%)")
                z_v = _to_float(row.get(zero_col)) if zero_col else None
                if z_v is None and n_zero_col and n_subj_col:
                    nz, ns = _to_float(row.get(n_zero_col)), _to_float(row.get(n_subj_col))
                    if nz is not None and ns and ns > 0:
                        z_v = nz / ns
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
        if donor_col and len(rows) >= 5 and is_wide_subject_table:
            sub_count_cols = [
                c for c in fields
                if re.match(r"(?i)^(?:n|count|cells|n_cells)_[A-Za-z0-9_]+$", c)
                and not re.search(r"(?i)(?:total|all|sum)", c)
                and not _qc_counter_rx.search(c)
            ]
            for cc in sub_count_cols:
                vals = [_to_float(r.get(cc)) for r in rows]
                nums = [v for v in vals if v is not None]
                if len(nums) < 5:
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
            (low_map[k] for k in ("signature", "module", "module_name", "feature", "pathway", "axis", "gene_set", "geneset", "program") if k in low_map),
            None,
        )
        miss_col = next(
            (low_map[k] for k in ("missing_genes", "absent_genes", "omitted_genes", "genes_missing") if k in low_map),
            None,
        )
        pres_col = next(
            (low_map[k] for k in ("present_genes", "detected_genes", "covered_genes", "genes_present") if k in low_map),
            None,
        )
        if sig_col and (miss_col or pres_col):
            eval_c = next(
                (low_map[k] for k in ("status", "evaluable", "verdict", "panel_status", "coverage_status", "call") if k in low_map),
                None,
            )
            for idx, r in enumerate(rows, start=2):
                ev_str = str(r.get(eval_c) or "").strip() if eval_c else ""
                if ev_str and re.search(r"(?i)\b(?:not_evaluable|unevaluable|excluded|fail|failed|absent|missing)\b", ev_str):
                    continue
                sig_nm = str(r.get(sig_col) or "").strip()
                epon = _extract_eponymous_genes(sig_nm)
                if not epon:
                    continue
                miss_set = {t.strip().upper() for t in re.split(r"[,;|\s]+", str(r.get(miss_col) or "")) if t.strip()} if miss_col else set()
                pres_set = {t.strip().upper() for t in re.split(r"[,;|\s]+", str(r.get(pres_col) or "")) if t.strip()} if pres_col else set()
                if miss_col and pres_col:
                    absent_epon = {g for g in epon if g in miss_set or (pres_set and g not in pres_set)}
                elif miss_col:
                    absent_epon = {g for g in epon if g in miss_set}
                else:
                    absent_epon = {g for g in epon if g not in pres_set}
                miss_ratio = len(absent_epon) / float(len(epon))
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
                                f"Signature '{sig_nm}' is missing {len(absent_epon)}/{len(epon)} "
                                f"({miss_ratio * 100:.0f}% > 50%) eponymous core genes ({sorted(absent_epon)}) "
                                f"in assay panel yet is marked '{ev_str or 'Evaluable'}' instead of NOT_EVALUABLE."
                            ),
                        }
                    )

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
) -> Dict[str, Any]:
    """Run 4 biology-aware static code forensics oracles across .py and .R scripts."""
    root = Path(target_dir).resolve()
    files = _iter_files(root, {".py", ".r"})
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

        # --- Oracle 10 (v3.2): UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS & REGEX_BOUNDARY_TIMEPOINT_LEAK ---
        import forensics_ext

        for fx_hit in forensics_ext.scan_code_unparsed_excel_intake(fp, text):
            defects.append({**fx_hit, "file": rel})
        for fx_hit in forensics_ext.scan_regex_boundary_timepoint_leak(fp, text):
            defects.append({**fx_hit, "file": rel})

        # --- Oracle 11 (v3.2): CONDEMNED_QC_ARTIFACT_SMUGGLED_DOWNSTREAM (code) ---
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

        # --- Oracle 12 (v3.2): COMPARTMENT_ROUTING_CONTAMINATION (fcase/case_when/np.select order bug) ---
        if "# ROUTING_ORDER_VERIFIED:" not in text:
            for m_fc in re.finditer(r"\b(?:fcase|case_when|np\.select)\s*\(", text):
                window = text[m_fc.start(): m_fc.start() + 2000]
                m_coarse_mono = re.search(r"(?i)(?:mono(?:cyte)?|myeloid)[^\n,]{0,60}(?:mono_?classical|classical_?mono)", window)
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
                m_coarse_cd8 = re.search(r"(?i)cd8_?t[^\n,]{0,60}cd8_?effector", window)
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
                                f"Routing block at line {ln} routes coarse CD8_T into CD8_Effector before "
                                "splitting innate NKT cells."
                            ),
                        }
                    )
                    break

        # --- Oracle 13 (v3.2): IMPURE_ISOTYPE_GATING (code) ---
        if "# ISOTYPE_GATING_PURITY_VERIFIED:" not in text:
            if re.search(r"(?i)(?:unswitched|pure_?b|igmd_?mem|igm_?igd)", text):
                m_iso = re.search(
                    r"(?i)(?:ighm\s*\+\s*ighd|ighd\s*\+\s*ighm)\s*(?:>=|>)\s*(?:switched|ighg|igha|sw_?umi)",
                    text,
                )
                if m_iso and not re.search(r"(?i)(?:switched|ighg|igha)\s*(?:==\s*0|<\s*[12]\b)", text):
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

        # --- Oracle 14 (v3.2): ASSAY_EPONYMOUS_GENE_ABSENT (code) ---
        if "# EPONYMOUS_GENE_ABSENCE_DISCLOSED:" not in text and re.search(
            r"(?i)(?:xenium|cosmx|nanostring|targeted_panel|probe_set|flex_panel)", text
        ):
            for m_sig in re.finditer(r"['\"]([A-Z][A-Za-z0-9_]{4,40})['\"]\s*[:=]\s*\[([^\]]{3,300})\]", text):
                sig_nm = m_sig.group(1)
                epon = _extract_eponymous_genes(sig_nm)
                if not epon:
                    continue
                if re.search(r"(?:intersection|in\s+var_names|in\s+rownames|%in%\s+rownames)", text):
                    if not any(re.search(rf"assert[^\n]*{re.escape(g)}|not_evaluable|eponymous", text, re.I) for g in epon):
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
