#!/usr/bin/env python3
"""
design_probe.py — Pre-Compute L1 Assay-Physics & Experimental Design Probe
for Gewu (格物) Empirical Research OS (100% Python 3.9+ stdlib).

Inspects raw metadata manifests, optional probe sets, and transgene/target FASTA
sequences BEFORE analytical code executes, emitting `00_governance/DESIGN_AUDIT.json`
to auto-lock `design_constraints` in `evidence_bundle.json`.
"""
# UNIT_OF_INFERENCE: experimental_design_manifest
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import evidence_pack

SCHEMA_VERSION = "gewu.design_audit.v1.0"
_COMPLEMENT = str.maketrans("ACGTNacgtn", "TGCANtgcan")


def _write_json_out(data: Any, output_path: Optional[str]) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)


def _revcomp(seq: str) -> str:
    return seq.translate(_COMPLEMENT)[::-1]


def _parse_fasta(fasta_path: Path) -> List[Tuple[str, str]]:
    records: List[Tuple[str, str]] = []
    cur_header = ""
    chunks: List[str] = []
    for raw in fasta_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(">"):
            if cur_header:
                records.append((cur_header, "".join(chunks).upper()))
            cur_header = line[1:].strip()
            chunks = []
        else:
            chunks.append(re.sub(r"\s+", "", line))
    if cur_header:
        records.append((cur_header, "".join(chunks).upper()))
    return records


def _min_hamming_mismatches(probe: str, target_seq: str) -> int:
    p = re.sub(r"[^ACGTN]", "", probe.upper())
    t = re.sub(r"[^ACGTN]", "", target_seq.upper())
    if not p or not t or len(p) > len(t):
        return len(p) if p else 0
    best = len(p)
    for query in (p, _revcomp(p)):
        plen = len(query)
        for i in range(0, len(t) - plen + 1):
            window = t[i : i + plen]
            mm = sum(1 for a, b in zip(query, window) if a != b)
            if mm < best:
                best = mm
                if best == 0:
                    return 0
    return best


def _cramers_v(pairs: List[Tuple[str, str]]) -> Tuple[float, int]:
    """Compute Cramér's V and max distinct arms per batch across contingency pairs."""
    if not pairs:
        return 0.0, 0
    batches = sorted({b for b, _ in pairs})
    arms = sorted({a for _, a in pairs})
    if len(batches) < 2 or len(arms) < 2:
        return 0.0, len(arms)

    counts: Dict[Tuple[str, str], int] = {}
    batch_tot: Dict[str, int] = {}
    arm_tot: Dict[str, int] = {}
    arms_per_batch: Dict[str, Set[str]] = {b: set() for b in batches}
    for b, a in pairs:
        counts[(b, a)] = counts.get((b, a), 0) + 1
        batch_tot[b] = batch_tot.get(b, 0) + 1
        arm_tot[a] = arm_tot.get(a, 0) + 1
        arms_per_batch[b].add(a)

    n = float(len(pairs))
    chi2 = 0.0
    for b in batches:
        for a in arms:
            exp = (batch_tot[b] * arm_tot[a]) / n
            if exp > 0.0:
                obs = float(counts.get((b, a), 0))
                chi2 += ((obs - exp) ** 2) / exp
    k = min(len(batches) - 1, len(arms) - 1)
    v = math.sqrt(max(0.0, chi2) / (n * k)) if (n > 0.0 and k > 0) else 0.0
    max_arms = max((len(s) for s in arms_per_batch.values()), default=0)
    return round(v, 6), max_arms


def _scope_rank(scope: str) -> int:
    return evidence_pack.ALLOWED_CLAIM_SCOPES.index(scope)


def cmd_probe_design(
    args: argparse.Namespace,
    *,
    read_table_rows: Callable[[Path], Tuple[List[str], List[Dict[str, str]]]],
) -> int:
    meta_p = Path(args.metadata).resolve()
    if not meta_p.exists():
        _write_json_out({"status": "ERROR", "error": f"Metadata table not found: {args.metadata}"}, args.output)
        return 1

    headers, rows = read_table_rows(meta_p)
    findings: List[Dict[str, Any]] = []
    confounders: List[str] = []
    extra_forbidden: List[str] = []

    arm_col = args.arm_col
    unit_col = args.unit_col
    missing_req = [c for c in (arm_col, unit_col) if c not in headers]
    if missing_req or not rows:
        _write_json_out(
            {
                "status": "DESIGN-CONFOUNDED",
                "error": f"Missing required columns {missing_req} or empty metadata table",
            },
            args.output,
        )
        return 1

    # Expected upper scope requested by investigator; probes can only clamp DOWN, never up.
    requested_scope = str(args.expected_scope or "ASSOCIATIVE")
    if requested_scope not in evidence_pack.ALLOWED_CLAIM_SCOPES:
        requested_scope = "ASSOCIATIVE"
    allowed_scope = requested_scope

    # 1. Unit-of-inference, per-arm counts & paired/repeated unit detection
    arm_units: Dict[str, Set[str]] = {}
    unit_arms: Dict[str, Set[str]] = {}
    unit_arm_batch: Set[Tuple[str, str, str]] = set()
    distinct_units: Set[str] = set()

    for r in rows:
        arm = str(r.get(arm_col) or "").strip()
        unit = str(r.get(unit_col) or "").strip()
        if not arm or not unit:
            continue
        distinct_units.add(unit)
        arm_units.setdefault(arm, set()).add(unit)
        unit_arms.setdefault(unit, set()).add(arm)
        if args.batch_col and args.batch_col in headers:
            batch_val = str(r.get(args.batch_col) or "").strip()
            if batch_val:
                unit_arm_batch.add((unit, arm, batch_val))

    n_per_arm = {arm: len(uset) for arm, uset in sorted(arm_units.items())}
    if len(rows) > len(distinct_units):
        findings.append(
            {
                "rule": "NESTED_SUBMEASUREMENTS_DETECTED",
                "severity": "WARNING",
                "detail": f"Metadata has {len(rows)} rows across {len(distinct_units)} distinct '{unit_col}' units; aggregate to unit level before cross-arm testing",
            }
        )

    if n_per_arm and min(n_per_arm.values()) <= 2:
        findings.append(
            {
                "rule": "SMALL_N_PER_ARM",
                "severity": "HIGH",
                "detail": f"Minimum arm size n={min(n_per_arm.values())} <= 2 ({n_per_arm}); cross-arm hypothesis tests are strictly descriptive",
            }
        )
        confounders.append(f"Small biological replicate count per arm: {n_per_arm}")
        if _scope_rank(allowed_scope) > _scope_rank("DESCRIPTIVE_ONLY"):
            allowed_scope = "DESCRIPTIVE_ONLY"

    paired_units = [u for u, aset in unit_arms.items() if len(aset) >= 2]
    if paired_units:
        findings.append(
            {
                "rule": "PAIRED_OR_REPEATED_UNIT_DESIGN",
                "severity": "WARNING",
                "detail": f"{len(paired_units)} '{unit_col}' unit(s) appear across >= 2 arms; paired within-subject tests required (unpaired t/Mann-Whitney invalid)",
            }
        )
        confounders.append(f"Repeated/paired units across arms (N={len(paired_units)})")

    # 2. Batch ≡ Treatment collinearity check
    batch_cramers_v: Optional[float] = None
    if args.batch_col:
        if args.batch_col not in headers:
            findings.append(
                {
                    "rule": "MISSING_BATCH_COLUMN",
                    "severity": "HIGH",
                    "detail": f"Declared batch column '{args.batch_col}' missing from metadata headers",
                }
            )
        elif unit_arm_batch:
            pairs = [(b, a) for (_, a, b) in sorted(unit_arm_batch)]
            v_val, max_arms = _cramers_v(pairs)
            batch_cramers_v = v_val
            if len(n_per_arm) >= 2 and (v_val >= 0.999 or max_arms == 1):
                findings.append(
                    {
                        "rule": "BATCH_ARM_COLLINEARITY",
                        "severity": "CRITICAL",
                        "detail": f"Batch '{args.batch_col}' is perfectly collinear with arm '{arm_col}' (Cramer's V={v_val}); batch correction (Harmony/ComBat/limma) will destroy biological signal",
                    }
                )
                confounders.append(f"{args.batch_col} collinear with {arm_col} (Cramer's V={v_val})")
                if _scope_rank(allowed_scope) > _scope_rank("DESCRIPTIVE_ONLY"):
                    allowed_scope = "DESCRIPTIVE_ONLY"
            elif v_val >= 0.7:
                findings.append(
                    {
                        "rule": "PARTIAL_BATCH_IMBALANCE",
                        "severity": "HIGH",
                        "detail": f"Strong batch-arm imbalance on '{args.batch_col}' vs '{arm_col}' (Cramer's V={v_val})",
                    }
                )
                confounders.append(f"Strong {args.batch_col} imbalance vs {arm_col} (Cramer's V={v_val})")

    # 3. Phenotype ground-truth integrity
    if args.phenotype_col:
        if args.phenotype_col not in headers:
            findings.append(
                {
                    "rule": "MISSING_PHENOTYPE_COLUMN",
                    "severity": "CRITICAL",
                    "detail": f"Declared phenotype column '{args.phenotype_col}' missing from metadata",
                }
            )
        else:
            p_vals = [str(r.get(args.phenotype_col) or "").strip() for r in rows]
            valid_p = [v for v in p_vals if v and v.upper() not in {"NA", "NAN", "NONE", "NULL", ""}]
            miss_frac = 1.0 - (len(valid_p) / max(1, len(p_vals)))
            if len(set(valid_p)) <= 1:
                findings.append(
                    {
                        "rule": "ZERO_VARIANCE_PHENOTYPE",
                        "severity": "CRITICAL",
                        "detail": f"Phenotype '{args.phenotype_col}' has <= 1 distinct non-missing level",
                    }
                )
            elif miss_frac > 0.20:
                findings.append(
                    {
                        "rule": "HIGH_PHENOTYPE_MISSINGNESS",
                        "severity": "HIGH",
                        "detail": f"Phenotype '{args.phenotype_col}' has {miss_frac:.1%} missingness (>20%)",
                    }
                )

    # 4. Probe vs transgene/target FASTA mismatch check
    probe_audit: List[Dict[str, Any]] = []
    if args.probe_set and args.transgene_fasta:
        ps_p = Path(args.probe_set).resolve()
        fa_p = Path(args.transgene_fasta).resolve()
        if not ps_p.exists() or not fa_p.exists():
            findings.append(
                {
                    "rule": "PROBE_OR_FASTA_MISSING",
                    "severity": "CRITICAL",
                    "detail": f"Missing probe_set ({ps_p.exists()}) or transgene_fasta ({fa_p.exists()})",
                }
            )
        else:
            p_headers, p_rows = read_table_rows(ps_p)
            fa_records = _parse_fasta(fa_p)
            gene_col = next((c for c in p_headers if c.lower() in {"gene", "target", "gene_symbol", "symbol"}), "")
            seq_col = next((c for c in p_headers if c.lower() in {"probe_seq", "sequence", "seq"}), "")
            id_col = next((c for c in p_headers if c.lower() in {"probe_id", "id", "name"}), "")
            if not seq_col or not fa_records:
                findings.append(
                    {
                        "rule": "INVALID_PROBE_OR_FASTA_FORMAT",
                        "severity": "HIGH",
                        "detail": "Unable to resolve probe sequence column or FASTA records",
                    }
                )
            else:
                mismatch_probes: List[str] = []
                for idx, pr in enumerate(p_rows, start=1):
                    pseq = str(pr.get(seq_col) or "").strip()
                    if not pseq:
                        continue
                    gene = str(pr.get(gene_col) or "").strip() if gene_col else ""
                    pid = str(pr.get(id_col) or f"probe_{idx}").strip() if id_col else f"probe_{idx}"
                    matched_fa = [rec for rec in fa_records if gene and gene.lower() in rec[0].lower()]
                    if not matched_fa and len(fa_records) == 1:
                        matched_fa = fa_records
                    if not matched_fa:
                        continue
                    best_mm = min(_min_hamming_mismatches(pseq, fseq) for _, fseq in matched_fa)
                    best_target = matched_fa[0][0].split()[0]
                    probe_audit.append(
                        {
                            "probe_id": pid,
                            "gene": gene or best_target,
                            "fasta_target": best_target,
                            "probe_len": len(pseq),
                            "min_mismatches": best_mm,
                            "status": "MISMATCH" if best_mm >= 2 else "MATCH",
                        }
                    )
                    if best_mm >= 2:
                        mismatch_probes.append(f"{pid}({gene}:{best_mm}mm)")

                if mismatch_probes:
                    findings.append(
                        {
                            "rule": "PROBE_TRANSGENE_MISMATCH",
                            "severity": "HIGH",
                            "detail": f"{len(mismatch_probes)} probe(s) carry >= 2 sequence mismatches against transgene/target FASTA: {mismatch_probes[:8]}",
                        }
                    )
                    confounders.append(f"Probe-vs-transgene mismatches detected ({len(mismatch_probes)} probes)")
                    for term in ("transgene dosage", "transgene expression"):
                        if term not in extra_forbidden:
                            extra_forbidden.append(term)

    forbidden_terms = list(evidence_pack.DEFAULT_OVERCLAIM_TERMS[allowed_scope])
    for et in extra_forbidden:
        if et not in forbidden_terms:
            forbidden_terms.append(et)

    critical_count = sum(1 for f in findings if f["severity"] == "CRITICAL")
    high_count = sum(1 for f in findings if f["severity"] == "HIGH")
    if critical_count > 0:
        status = "DESIGN-CONFOUNDED"
    elif high_count > 0:
        status = "DESIGN-CONSTRAINED"
    else:
        status = "DESIGN-CLEAN"

    audit_report = {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "metadata_file": meta_p.name,
        "primary_unit_of_inference": unit_col,
        "total_rows": len(rows),
        "distinct_units": len(distinct_units),
        "n_per_arm": n_per_arm,
        "paired_units_count": len(paired_units),
        "batch_cramers_v": batch_cramers_v,
        "confounders": confounders,
        "allowed_claim_scope": allowed_scope,
        "forbidden_overclaim_terms": forbidden_terms,
        "probe_audit": probe_audit,
        "critical_count": critical_count,
        "high_count": high_count,
        "findings": findings,
    }
    _write_json_out(audit_report, args.output)
    if args.fail_on_critical and critical_count > 0:
        return 1
    return 0
