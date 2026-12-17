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


# ---------------------------------------------------------------------------
# 1. Biology Table Oracles
# ---------------------------------------------------------------------------
def audit_bio_tables(
    results_dir: Path,
    causal_dag: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run 5 biology-aware table forensics oracles across all TSV/CSV outputs."""
    root = Path(results_dir).resolve()
    files = _iter_files(root, {".tsv", ".csv"})
    defects: List[Dict[str, Any]] = []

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
        if mediators:
            table_blob = (" ".join(fields) + " " + " ".join(str(v) for r in rows[:200] for v in r.values())).lower()
            hit_meds = [m for m in sorted(mediators) if m in table_blob]
            if hit_meds and re.search(r"(?:adjust|covariate|model|multivar|cox|ols|lmm|beta|hr)", table_blob):
                has_dual = bool(
                    re.search(
                        r"(?:unadjust|total_effect|crude|marginal|dual_track|without_mediator|base_model)",
                        table_blob,
                    )
                )
                if not has_dual:
                    defects.append(
                        {
                            "rule": "MEDIATOR_OVERADJUSTMENT_MISSING_DUAL_TRACK",
                            "severity": "CRITICAL",
                            "file": rel,
                            "detail": (
                                f"Table adjusts for registered DAG mediator(s) {hit_meds} without reporting "
                                "a paired unadjusted / total-effect track (risk of overadjustment bias)."
                            ),
                        }
                    )

    crit = sum(1 for d in defects if d.get("severity") == "CRITICAL")
    return {
        "status": "BIO-TABLES-CLEAN" if crit == 0 else "BIO-TABLES-REJECTED",
        "files_scanned": len(files),
        "critical_count": crit,
        "defect_count": len(defects),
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
            if any(c in cols for c in ("cluster", "celltype", "cell_type", "group", "subcluster")):
                recipe_id = "multi_group_banded_volcano"
                rationale = "Multi-cluster differential expression table -> banded volcano avoids cluttered single-panel overlays."
            else:
                recipe_id = "volcano_labeled"
                rationale = "Differential expression table -> labeled volcano with direct gene callouts."
        elif any(c in cols for c in ("hr", "hazard_ratio", "odds_ratio", "or", "beta")) and any("ci_low" in c or "ci_lo" in c or "lower" in c for c in cols):
            recipe_id = "forest_plot"
            rationale = "Effect-size table with confidence intervals -> forest plot preserves interval width and null line."
        elif any(c in cols for c in ("time", "os_time", "pfs_time", "survival_time")) and any(c in cols for c in ("event", "status", "os_event")):
            recipe_id = "kaplan_meier_risktable"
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
