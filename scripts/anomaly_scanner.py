#!/usr/bin/env python3
"""Zero-truncation full-table Anomaly-First Paradox Scanner (`anomaly_scanner.py`).

Deterministically scans 100% of rows (NEVER `rows[:200]`) across results TSV/CSV
tables and `CLAIMS_LEDGER.tsv` to surface four high-leverage breakthrough seeds
for the Frontier Discovery Chamber (`F1..F10`):
  1. `UNIVERSAL_NULL_OR_BASELINE_WIN`
  2. `EXTREME_SUBJECT_OUTLIER_WITH_CONTRAST`
  3. `CROSS_STRATUM_RANK_OR_POLARITY_REVERSAL`
  4. `SPATIAL_UNIFORMITY_OR_SUBADDITIVE_INTERACTION`
"""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_FDR_COL_RE = re.compile(r"(?:^|_)(?:fdr|q_?val|q_?bh|bh_?fdr|padj|adj_?p)(?:$|_)", re.IGNORECASE)
_FOLD_COL_RE = re.compile(r"(?:fold|ratio|vs_igg|vs_other|fc_)", re.IGNORECASE)
_INTERACTION_COL_RE = re.compile(r"(?:beta_int|interaction_beta|b_int|int_beta|int_effect)", re.IGNORECASE)
_DELTA_COL_RE = re.compile(r"(?:delta|diff|combo_vs_igg|effect|d_w2|dw2)", re.IGNORECASE)
_ENTITY_COLS = (
    "pair", "gene_pair", "gene", "feature", "marker", "metric", "contrast",
    "sample", "sample_id", "mouse", "mouse_id", "subject", "subject_id",
    "cell_type", "compartment", "claim_id", "id",
)
_STRATUM_COLS = ("ld_class", "class", "stratum", "zone", "region", "compartment", "tissue_zone", "shell")


def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in {"na", "nan", "none", "null", "inf", "-inf"}:
        return None
    try:
        x = float(s)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def _read_all_rows(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delim)
        if not reader.fieldnames:
            return [], []
        cols = [str(c) for c in reader.fieldnames if c is not None]
        rows = [dict(r) for r in reader]
    return cols, rows


def _pick_entity(row: Dict[str, str], cols: Sequence[str], fallback_idx: int) -> str:
    low_map = {c.lower(): c for c in cols}
    for cand in _ENTITY_COLS:
        if cand in low_map:
            v = str(row.get(low_map[cand]) or "").strip()
            if v:
                return v
    return f"row_{fallback_idx}"


def _scan_single_table(path: Path, rel_label: str) -> List[Dict[str, Any]]:
    cols, rows = _read_all_rows(path)
    if not cols or not rows:
        return []
    out: List[Dict[str, Any]] = []

    # 1. UNIVERSAL_NULL_OR_BASELINE_WIN: >=10 tested rows with 0 passing FDR < 0.05
    fdr_cols = [c for c in cols if _FDR_COL_RE.search(c)]
    for fc in fdr_cols:
        vals = [_to_float(r.get(fc)) for r in rows]
        valid = [v for v in vals if v is not None and 0.0 <= v <= 1.0]
        if len(valid) >= 10 and all(v >= 0.05 for v in valid):
            min_fdr = min(valid)
            out.append(
                {
                    "anomaly_class": "UNIVERSAL_NULL_OR_BASELINE_WIN",
                    "source_file": rel_label,
                    "row_index": 0,
                    "entity": f"{path.stem}:{fc}",
                    "metric": fc,
                    "value": round(min_fdr, 6),
                    "summary": f"0/{len(valid)} rows pass {fc} < 0.05 (min={min_fdr:.4f}) in {rel_label}",
                    "suggested_frontier_seats": ["F7", "F9", "F10"],
                }
            )

    # 2. EXTREME_SUBJECT_OUTLIER_WITH_CONTRAST: >=10x fold/ratio alongside <=0.30x opposite marker
    fold_cols = [c for c in cols if _FOLD_COL_RE.search(c)]
    if fold_cols:
        high_hits: List[Tuple[int, str, str, float]] = []
        low_hits: List[Tuple[int, str, str, float]] = []
        for idx, r in enumerate(rows, 1):
            ent = _pick_entity(r, cols, idx)
            for c in fold_cols:
                v = _to_float(r.get(c))
                if v is None or v <= 0:
                    continue
                if v >= 10.0:
                    high_hits.append((idx, ent, c, v))
                elif v <= 0.30:
                    low_hits.append((idx, ent, c, v))
        if high_hits and low_hits:
            top_hi = max(high_hits, key=lambda x: x[3])
            top_lo = min(low_hits, key=lambda x: x[3])
            out.append(
                {
                    "anomaly_class": "EXTREME_SUBJECT_OUTLIER_WITH_CONTRAST",
                    "source_file": rel_label,
                    "row_index": top_hi[0],
                    "entity": top_hi[1],
                    "metric": f"{top_hi[2]} vs {top_lo[2]}",
                    "value": round(top_hi[3], 4),
                    "summary": (
                        f"Extreme outlier {top_hi[1]} ({top_hi[2]}={top_hi[3]:.2f}x) paired with "
                        f"opposite suppressed marker {top_lo[1]} ({top_lo[2]}={top_lo[3]:.2f}x) in {rel_label}"
                    ),
                    "suggested_frontier_seats": ["F1", "F3", "F5"],
                }
            )

    # 3. CROSS_STRATUM_RANK_OR_POLARITY_REVERSAL
    low_map = {c.lower(): c for c in cols}
    stratum_col = next((low_map[c] for c in _STRATUM_COLS if c in low_map), None)
    subj_col = next(
        (low_map[c] for c in ("sample_id", "sample", "mouse_id", "mouse", "subject_id", "subject") if c in low_map),
        None,
    )
    if stratum_col and subj_col:
        # Pick numeric score/ratio columns
        num_cols = [
            c
            for c in cols
            if c not in {stratum_col, subj_col}
            and any(k in c.lower() for k in ("ratio", "score", "eqz", "enrichment", "flux", "w2", "log2fc", "delta"))
        ]
        for nc in num_cols[:4]:
            by_stratum: Dict[str, List[Tuple[str, float]]] = {}
            for r in rows:
                st = str(r.get(stratum_col) or "").strip()
                sb = str(r.get(subj_col) or "").strip()
                v = _to_float(r.get(nc))
                if st and sb and v is not None:
                    by_stratum.setdefault(st, []).append((sb, v))
            # Aggregate multiple rows per (stratum, subject) by mean
            ranked: Dict[str, List[Tuple[str, float]]] = {}
            for st, pairs in by_stratum.items():
                agg: Dict[str, List[float]] = {}
                for sb, v in pairs:
                    agg.setdefault(sb, []).append(v)
                if len(agg) >= 4:
                    means = [(sb, sum(vs) / len(vs)) for sb, vs in agg.items()]
                    means.sort(key=lambda x: (-x[1], x[0]))
                    ranked[st] = means
            st_names = sorted(ranked.keys())
            found_rev = False
            for i in range(len(st_names)):
                for j in range(i + 1, len(st_names)):
                    s1, s2 = st_names[i], st_names[j]
                    r1 = {sb: rk for rk, (sb, _) in enumerate(ranked[s1], 1)}
                    r2 = {sb: rk for rk, (sb, _) in enumerate(ranked[s2], 1)}
                    common = sorted(set(r1) & set(r2))
                    if len(common) < 4:
                        continue
                    n = len(common)
                    for sb in common:
                        if r1[sb] <= 2 and r2[sb] >= n - 1:
                            v1 = dict(ranked[s1])[sb]
                            v2 = dict(ranked[s2])[sb]
                            out.append(
                                {
                                    "anomaly_class": "CROSS_STRATUM_RANK_OR_POLARITY_REVERSAL",
                                    "source_file": rel_label,
                                    "row_index": 0,
                                    "entity": sb,
                                    "metric": f"{nc} ({s1} vs {s2})",
                                    "value": round(v1 - v2, 4),
                                    "summary": (
                                        f"Rank reversal for {sb} on {nc}: #{r1[sb]}/{n} in {s1} ({v1:.4f}) "
                                        f"reverses to #{r2[sb]}/{n} in {s2} ({v2:.4f})"
                                    ),
                                    "suggested_frontier_seats": ["F1", "F2", "F6"],
                                }
                            )
                            found_rev = True
                            break
                    if found_rev:
                        break
                if found_rev:
                    break

    # 4a. SUBADDITIVE_INTERACTION (2x2 interaction opposes main contrast direction)
    int_cols = [c for c in cols if _INTERACTION_COL_RE.search(c)]
    delta_cols = [c for c in cols if _DELTA_COL_RE.search(c) and c not in int_cols]
    if int_cols and delta_cols:
        ic = int_cols[0]
        dc = delta_cols[0]
        p_int_col = next((c for c in cols if "p_int" in c.lower() or "int_p" in c.lower()), None)
        for idx, r in enumerate(rows, 1):
            bv = _to_float(r.get(ic))
            dv = _to_float(r.get(dc))
            pv = _to_float(r.get(p_int_col)) if p_int_col else None
            if bv is None or dv is None:
                continue
            if abs(bv) > 1e-6 and abs(dv) > 1e-6 and (bv * dv < 0) and (pv is None or pv < 0.05):
                ent = _pick_entity(r, cols, idx)
                out.append(
                    {
                        "anomaly_class": "SPATIAL_UNIFORMITY_OR_SUBADDITIVE_INTERACTION",
                        "source_file": rel_label,
                        "row_index": idx,
                        "entity": ent,
                        "metric": f"{dc} vs {ic}",
                        "value": round(bv, 4),
                        "summary": (
                            f"Sub-additive/monotherapy-dominant interaction on {ent}: "
                            f"{dc}={dv:.3f} opposed by {ic}={bv:+.3f}"
                            + (f" (p_int={pv:.4f})" if pv is not None else "")
                        ),
                        "suggested_frontier_seats": ["F2", "F3", "F7"],
                    }
                )

    # 4b. SPATIAL_UNIFORMITY (corona vs lipid-free paired zone effect differs <10%)
    zone_col = next((low_map[c] for c in ("zone", "spatial_zone", "region", "shell") if c in low_map), None)
    eff_col = next(
        (c for c in cols if any(k in c.lower() for k in ("combo_vs_igg", "delta", "diff", "effect", "log2fc"))),
        None,
    )
    if zone_col and eff_col:
        by_ent: Dict[str, Dict[str, float]] = {}
        for idx, r in enumerate(rows, 1):
            z = str(r.get(zone_col) or "").strip()
            v = _to_float(r.get(eff_col))
            if not z or v is None or abs(v) < 0.25:
                continue
            ent = _pick_entity(r, [c for c in cols if c != zone_col], idx)
            by_ent.setdefault(ent, {})[z] = v
        for ent, zmap in sorted(by_ent.items()):
            corona_k = next((k for k in zmap if "corona" in k.lower()), None)
            free_k = next((k for k in zmap if "lipidfree" in k.lower() or "distal" in k.lower() or "free" in k.lower()), None)
            if corona_k and free_k:
                vc, vf = zmap[corona_k], zmap[free_k]
                if vc * vf > 0:
                    rel_gap = abs(vc - vf) / max(abs(vc), abs(vf))
                    if rel_gap < 0.10:
                        out.append(
                            {
                                "anomaly_class": "SPATIAL_UNIFORMITY_OR_SUBADDITIVE_INTERACTION",
                                "source_file": rel_label,
                                "row_index": 0,
                                "entity": ent,
                                "metric": f"{eff_col} ({corona_k} vs {free_k})",
                                "value": round(rel_gap, 4),
                                "summary": (
                                    f"Spatially uniform effect on {ent}: {corona_k}={vc:+.4f} vs "
                                    f"{free_k}={vf:+.4f} (rel_diff={100*rel_gap:.1f}% < 10%, refutes corona-specific localization)"
                                ),
                                "suggested_frontier_seats": ["F1", "F6", "F7"],
                            }
                        )

    return out


def scan_project_anomalies(
    results_dirs: Sequence[Path | str],
    *,
    ledger_path: Optional[Path | str] = None,
    project_root: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Scan 100% of rows across all results tables and optional CLAIMS_LEDGER.tsv."""
    root = Path(project_root).expanduser().resolve() if project_root else None
    table_paths: List[Path] = []
    for rd in results_dirs:
        p = Path(rd).expanduser().resolve()
        if p.is_file() and p.suffix.lower() in {".tsv", ".csv"}:
            table_paths.append(p)
        elif p.is_dir():
            for fp in sorted(p.rglob("*")):
                if fp.is_file() and fp.suffix.lower() in {".tsv", ".csv"}:
                    if any(part.startswith("archive_") or part == "99_archive_superseded" for part in fp.parts):
                        continue
                    table_paths.append(fp)

    anomalies: List[Dict[str, Any]] = []
    scanned = 0
    for tp in sorted(set(table_paths)):
        scanned += 1
        rel = tp.relative_to(root).as_posix() if (root and tp.is_relative_to(root)) else tp.name
        anomalies.extend(_scan_single_table(tp, rel))

    if ledger_path:
        lp = Path(ledger_path).expanduser().resolve()
        if lp.is_file():
            cols, rows = _read_all_rows(lp)
            low_map = {c.lower(): c for c in cols}
            st_col = low_map.get("status")
            id_col = low_map.get("claim_id") or low_map.get("id")
            if st_col and id_col:
                null_rows = [
                    r for r in rows
                    if "NULL" in str(r.get(st_col) or "").upper()
                    or "REFUTED" in str(r.get(st_col) or "").upper()
                ]
                if null_rows:
                    anomalies.append(
                        {
                            "anomaly_class": "UNIVERSAL_NULL_OR_BASELINE_WIN",
                            "source_file": lp.name,
                            "row_index": 0,
                            "entity": f"CLAIMS_LEDGER ({len(null_rows)} null/refuted claims)",
                            "metric": "MANDATORY_NULL_OR_REFUTED",
                            "value": float(len(null_rows)),
                            "summary": f"Ledger contains {len(null_rows)} MANDATORY_NULL/REFUTED claims ready for Paradigm-Inversion analysis",
                            "suggested_frontier_seats": ["F7", "F10"],
                        }
                    )

    anomalies.sort(key=lambda a: (a["anomaly_class"], a["source_file"], a["entity"], a["metric"]))
    class_counts: Dict[str, int] = {}
    for a in anomalies:
        c = a["anomaly_class"]
        class_counts[c] = class_counts.get(c, 0) + 1

    return {
        "schema_version": "gewu.anomaly_scan.v1.0",
        "tables_scanned": scanned,
        "total_anomalies": len(anomalies),
        "class_counts": dict(sorted(class_counts.items())),
        "anomalies": anomalies,
    }
