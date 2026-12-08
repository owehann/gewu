#!/usr/bin/env python3
"""
recompute_oracle.py — Clean-Room Differential Recomputation, Attrition/MNAR Audit,
and Multiverse / LOO Sensitivity Oracle for Gewu (格物) Empirical Research OS
(100% Python 3.9+ stdlib core, optional Rscript cross-language verification).
"""
# UNIT_OF_INFERENCE: recompute_oracle_audit
from __future__ import annotations

import argparse
import ast
from collections import Counter
import csv
import gzip
import io
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple


_MISSING_TOKENS = {"", "na", "nan", "null", "none", "inf", "-inf", "infinity", "-infinity"}
_EFFECT_KEYS = (
    "reported_effect",
    "oracle_effect",
    "mean_diff",
    "effect",
    "estimate",
    "beta_trt",
    "beta",
    "ate",
    "diff",
)


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        v = float(val)
        return None if (math.isnan(v) or math.isinf(v)) else v
    s = str(val).replace(",", "").strip()
    if s.lower() in _MISSING_TOKENS:
        return None
    try:
        v = float(s)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except ValueError:
        return None


def _read_table_rows(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    name_low = path.name.lower()
    is_gz = name_low.endswith(".gz")
    stem = name_low[:-3] if is_gz else name_low
    sep = "\t" if stem.endswith((".tsv", ".txt")) else ","
    opener = gzip.open if is_gz else open
    with opener(path, mode="rt", encoding="utf-8", errors="replace", newline="") as fh:
        raw_lines = [
            line for line in fh
            if line.strip() and not line.lstrip().startswith("#")
        ]
    if not raw_lines:
        return [], []
    reader = csv.DictReader(raw_lines, delimiter=sep)
    return list(reader.fieldnames or []), list(reader)


def _write_json_out(data: Any, output_path: Optional[str]) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)


def _trimmed_mean(values: Sequence[float], prop: float = 0.15) -> float:
    n = len(values)
    if n == 0:
        raise ValueError("Cannot compute trimmed mean of empty sequence")
    if n <= 2:
        return statistics.mean(values)
    s = sorted(values)
    k = int(math.floor(n * prop))
    if 2 * k >= n:
        k = (n - 1) // 2
    trimmed = s[k : n - k] if k > 0 else s
    return statistics.mean(trimmed)


def _solve_linear_system_gaussian(mat: List[List[float]], rhs: List[float]) -> List[float]:
    """Solve mat * x = rhs via Gaussian elimination with partial pivoting."""
    p = len(rhs)
    aug = [list(mat[i]) + [float(rhs[i])] for i in range(p)]
    for col in range(p):
        piv = max(range(col, p), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-12:
            raise ValueError("Singular or rank-deficient design matrix in OLS")
        if piv != col:
            aug[col], aug[piv] = aug[piv], aug[col]
        diag = aug[col][col]
        for j in range(col, p + 1):
            aug[col][j] /= diag
        for r in range(p):
            if r == col:
                continue
            factor = aug[r][col]
            if abs(factor) < 1e-15:
                continue
            for j in range(col, p + 1):
                aug[r][j] -= factor * aug[col][j]
    return [aug[i][p] for i in range(p)]


def _solve_ols_treatment_effect(
    units: Sequence[Dict[str, Any]],
    covariate_count: int,
    *,
    drop_constant_covs: bool = False,
) -> float:
    """Compute OLS coefficient for treated indicator (treated - control)."""
    if not units:
        raise ValueError("No valid units for OLS")
    active_covs = list(range(covariate_count))
    if drop_constant_covs and active_covs:
        active_covs = [
            idx for idx in active_covs
            if len({u["covs"][idx] for u in units}) > 1
        ]
    p = 2 + len(active_covs)
    if len(units) <= p and covariate_count > 0:
        # Need residual df >= 1 when covariates are included
        if len(units) < p:
            raise ValueError(f"Insufficient units ({len(units)}) for {p} OLS parameters")
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for u in units:
        row_x = [1.0, float(u["trt"])] + [float(u["covs"][idx]) for idx in active_covs]
        y_val = float(u["y"])
        for i in range(p):
            xi = row_x[i]
            xty[i] += xi * y_val
            for j in range(i, p):
                xtx[i][j] += xi * row_x[j]
    for i in range(p):
        for j in range(i):
            xtx[i][j] = xtx[j][i]
    beta = _solve_linear_system_gaussian(xtx, xty)
    return beta[1]


def _extract_effect_from_stdout(stdout: str) -> Optional[float]:
    text = (stdout or "").strip()
    if not text:
        return None

    # 1) Try full JSON or trailing JSON line
    candidates = [text] + [ln.strip() for ln in reversed(text.splitlines()) if ln.strip().startswith("{")]
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                for key in _EFFECT_KEYS:
                    if key in obj:
                        v = _to_float(obj[key])
                        if v is not None:
                            return v
            elif isinstance(obj, (int, float)):
                v = _to_float(obj)
                if v is not None:
                    return v
        except Exception:
            pass

    # 2) Try Python dict literal
    for cand in candidates:
        if cand.startswith("{") and cand.endswith("}"):
            try:
                obj = ast.literal_eval(cand)
                if isinstance(obj, dict):
                    for key in _EFFECT_KEYS:
                        if key in obj:
                            v = _to_float(obj[key])
                            if v is not None:
                                return v
            except Exception:
                pass

    # 3) Try key=value / key: value regex
    pattern = re.compile(
        r"(?:reported_effect|oracle_effect|mean_diff|effect|estimate|beta_trt|beta|ate|diff)\s*[:=]\s*"
        r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
        re.IGNORECASE,
    )
    matches = list(pattern.finditer(text))
    if matches:
        v = _to_float(matches[-1].group(1))
        if v is not None:
            return v

    # 4) Fallback: single scalar float on last non-empty line
    last_line = text.splitlines()[-1].strip()
    return _to_float(last_line)


def _run_target_script(script_path: Path, raw_data_path: Path) -> Tuple[Optional[float], Optional[str]]:
    if not script_path.exists():
        return None, f"Target script not found: {script_path}"
    suffix = script_path.suffix.lower()
    if suffix == ".py":
        cmd = [sys.executable, str(script_path)]
    elif suffix == ".r":
        rscript_bin = shutil.which("Rscript")
        if not rscript_bin:
            return None, "Rscript binary not found on PATH for .R target script"
        cmd = [rscript_bin, "--vanilla", str(script_path)]
    else:
        return None, f"Unsupported script extension '{script_path.suffix}' (expected .py or .R)"

    cwd = script_path.parent
    if cwd.name in {"scripts", "src"} and raw_data_path.is_relative_to(cwd.parent) and not raw_data_path.is_relative_to(cwd):
        cwd = cwd.parent

    try:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=60)
    except Exception as exc:
        return None, f"Failed executing target script: {exc}"

    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout).strip()[:240]
        return None, f"Target script exited {proc.returncode}: {err_msg}"

    val = _extract_effect_from_stdout(proc.stdout)
    if val is None:
        return None, f"Unable to extract scalar effect from script stdout: {proc.stdout.strip()[:160]}"
    return val, None


def _run_cross_lang_r(
    units: Sequence[Dict[str, Any]],
    covariate_count: int,
) -> Tuple[Optional[float], str, Optional[str]]:
    rscript_bin = shutil.which("Rscript")
    if not rscript_bin:
        return None, "ADAPTER_MISSING", "Rscript not found on PATH"
    buf = io.StringIO()
    cols = ["y", "trt"] + [f"c_{i}" for i in range(covariate_count)]
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(cols)
    for u in units:
        writer.writerow([repr(float(u["y"])), repr(float(u["trt"]))] + [repr(float(c)) for c in u["covs"]])

    r_expr = (
        "df <- read.csv(file('stdin'), stringsAsFactors=FALSE); "
        "fit <- lm(y ~ ., data=df); "
        "cat(sprintf('%.15g\\n', unname(coef(fit)[['trt']])))"
    )
    try:
        proc = subprocess.run(
            [rscript_bin, "--vanilla", "-e", r_expr],
            input=buf.getvalue(),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception as exc:
        return None, "ERROR", str(exc)

    if proc.returncode != 0:
        return None, "ERROR", (proc.stderr or proc.stdout).strip()[:200]
    val = _to_float(proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "")
    if val is None:
        return None, "ERROR", f"Non-numeric Rscript output: {proc.stdout.strip()[:120]}"
    return val, "EXECUTED", None


def _get_ci_field(row: Dict[str, Any], candidates: Sequence[str]) -> Any:
    """Case-insensitive field lookup returning None if absent."""
    lower_map = {str(k).strip().lower(): k for k in row.keys()}
    for cand in candidates:
        actual = lower_map.get(cand.lower())
        if actual is not None:
            return row[actual]
    return None


def _is_full_ablation_row(row: Dict[str, Any]) -> bool:
    flag = _get_ci_field(row, ("is_full_model",))
    if flag is not None and str(flag).strip() != "":
        return str(flag).strip().lower() in ("1", "true", "yes", "y")
    variant = str(_get_ci_field(row, ("variant",)) or "").strip().lower()
    comp = str(_get_ci_field(row, ("component_removed",)) or "").strip().lower()
    return variant == "full" or comp in ("", "none")


def evaluate_ablation_table(
    ablation_path: Path,
    min_delta: float = 0.005,
    direction: str = "maximize",
    strict_ablation: bool = False,
) -> Dict[str, Any]:
    """Audit leave-one-component-out ablation table for dead-weight or harmful modules."""
    findings: List[Dict[str, Any]] = []
    if direction not in ("maximize", "minimize"):
        findings.append(
            {
                "rule": "INVALID_ABLATION_DIRECTION",
                "severity": "CRITICAL",
                "detail": f"Unsupported ablation direction '{direction}'",
            }
        )
        return {
            "status": "REJECTED",
            "full_variant": None,
            "full_metric": None,
            "min_delta": min_delta,
            "direction": direction,
            "strict_ablation": strict_ablation,
            "components_evaluated": 0,
            "prune_candidates": [],
            "components": [],
            "findings": findings,
        }

    if not ablation_path.exists():
        findings.append(
            {
                "rule": "ABLATION_TABLE_MISSING",
                "severity": "CRITICAL",
                "detail": str(ablation_path),
            }
        )
        return {
            "status": "REJECTED",
            "full_variant": None,
            "full_metric": None,
            "min_delta": min_delta,
            "direction": direction,
            "strict_ablation": strict_ablation,
            "components_evaluated": 0,
            "prune_candidates": [],
            "components": [],
            "findings": findings,
        }

    headers, rows = _read_table_rows(ablation_path)
    norm_headers = {h.strip().lower() for h in headers}
    required_cols = {"variant", "component_removed", "metric_value"}
    missing = sorted(c for c in required_cols if c not in norm_headers)
    if missing or not rows:
        detail = (
            f"Ablation table missing required columns {missing}"
            if missing
            else f"Ablation table '{ablation_path.name}' contains no rows"
        )
        findings.append(
            {
                "rule": "INVALID_ABLATION_TABLE",
                "severity": "CRITICAL",
                "detail": detail,
            }
        )
        return {
            "status": "REJECTED",
            "full_variant": None,
            "full_metric": None,
            "min_delta": min_delta,
            "direction": direction,
            "strict_ablation": strict_ablation,
            "components_evaluated": 0,
            "prune_candidates": [],
            "components": [],
            "findings": findings,
        }

    full_row: Optional[Dict[str, str]] = None
    ablated_rows: List[Dict[str, str]] = []
    for row in rows:
        if _is_full_ablation_row(row):
            if full_row is None:
                full_row = row
        else:
            ablated_rows.append(row)

    full_metric = _to_float(_get_ci_field(full_row, ("metric_value",))) if full_row else None
    full_variant = str(_get_ci_field(full_row, ("variant",)) or "full").strip() if full_row else None
    if full_row is None or full_metric is None:
        findings.append(
            {
                "rule": "ABLATION_FULL_MODEL_MISSING",
                "severity": "CRITICAL",
                "detail": f"No valid full-model baseline row found in '{ablation_path.name}'",
            }
        )
        return {
            "status": "REJECTED",
            "full_variant": full_variant,
            "full_metric": None,
            "min_delta": min_delta,
            "direction": direction,
            "strict_ablation": strict_ablation,
            "components_evaluated": 0,
            "prune_candidates": [],
            "components": [],
            "findings": findings,
        }

    components: List[Dict[str, Any]] = []
    prune_candidates: List[str] = []
    for row in ablated_rows:
        variant_name = str(_get_ci_field(row, ("variant",)) or "").strip()
        comp_name = str(_get_ci_field(row, ("component_removed",)) or "").strip() or variant_name
        ablated_val = _to_float(_get_ci_field(row, ("metric_value",)))
        if ablated_val is None:
            findings.append(
                {
                    "rule": "INVALID_ABLATION_VALUE",
                    "severity": "CRITICAL",
                    "component": comp_name,
                    "detail": f"Non-numeric metric_value for variant '{variant_name or comp_name}'",
                }
            )
            continue

        contribution = (full_metric - ablated_val) if direction == "maximize" else (ablated_val - full_metric)
        if contribution < 0.0:
            decision = "NEGATIVE_CONTRIBUTION"
            findings.append(
                {
                    "rule": "NEGATIVE_CONTRIBUTION",
                    "severity": "HIGH",
                    "component": comp_name,
                    "variant": variant_name,
                    "detail": (
                        f"Removing '{comp_name}' improved metric from {full_metric:.6g} "
                        f"to {ablated_val:.6g} (contribution={contribution:.6g} < 0)"
                    ),
                }
            )
            prune_candidates.append(comp_name)
        elif contribution < min_delta - 1e-12:
            decision = "PRUNE_COMPONENT"
            sev = "HIGH" if strict_ablation else "WARNING"
            findings.append(
                {
                    "rule": "PRUNE_COMPONENT",
                    "severity": sev,
                    "component": comp_name,
                    "variant": variant_name,
                    "detail": (
                        f"Component '{comp_name}' contribution {contribution:.6g} "
                        f"< min_delta={min_delta:.6g}; prune candidate"
                    ),
                }
            )
            prune_candidates.append(comp_name)
        else:
            decision = "KEEP"

        comp_rec: Dict[str, Any] = {
            "variant": variant_name,
            "component_removed": comp_name,
            "metric_value": round(ablated_val, 8),
            "contribution": round(contribution, 8),
            "decision": decision,
        }
        rt_val = _to_float(_get_ci_field(row, ("runtime_sec",)))
        mem_val = _to_float(_get_ci_field(row, ("memory_mb",)))
        if rt_val is not None:
            comp_rec["runtime_sec"] = round(rt_val, 6)
        if mem_val is not None:
            comp_rec["memory_mb"] = round(mem_val, 6)
        components.append(comp_rec)

    has_crit = any(f["severity"] == "CRITICAL" for f in findings)
    has_high = any(f["severity"] == "HIGH" for f in findings)
    if has_crit or (strict_ablation and has_high):
        status = "REJECTED"
    elif prune_candidates:
        status = "PRUNE_RECOMMENDED"
    else:
        status = "ABLATION-CLEAN"

    return {
        "status": status,
        "full_variant": full_variant,
        "full_metric": round(full_metric, 8),
        "min_delta": min_delta,
        "direction": direction,
        "strict_ablation": strict_ablation,
        "components_evaluated": len(components),
        "prune_candidates": prune_candidates,
        "components": components,
        "findings": findings,
    }


def evaluate_label_shuffle_null(
    shuffle_path: Path,
    max_auroc: float = 0.58,
    max_abs_r: float = 0.15,
) -> Dict[str, Any]:
    """Verify shuffled-label permutation null runs collapse to chance."""
    findings: List[Dict[str, Any]] = []
    if not shuffle_path.exists():
        findings.append(
            {
                "rule": "LABEL_SHUFFLE_FILE_MISSING",
                "severity": "CRITICAL",
                "detail": str(shuffle_path),
            }
        )
        return {
            "status": "REJECTED",
            "max_auroc": max_auroc,
            "max_abs_r": max_abs_r,
            "runs_evaluated": 0,
            "leakage_detected": False,
            "runs": [],
            "findings": findings,
        }

    rows: List[Dict[str, Any]] = []
    name_low = shuffle_path.name.lower()
    if name_low.endswith(".json"):
        try:
            raw_obj = json.loads(shuffle_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            findings.append(
                {
                    "rule": "INVALID_LABEL_SHUFFLE_JSON",
                    "severity": "CRITICAL",
                    "detail": str(exc),
                }
            )
            return {
                "status": "REJECTED",
                "max_auroc": max_auroc,
                "max_abs_r": max_abs_r,
                "runs_evaluated": 0,
                "leakage_detected": False,
                "runs": [],
                "findings": findings,
            }
        if isinstance(raw_obj, list):
            rows = [r for r in raw_obj if isinstance(r, dict)]
        elif isinstance(raw_obj, dict):
            for key in ("runs", "results", "metrics"):
                if isinstance(raw_obj.get(key), list):
                    rows = [r for r in raw_obj[key] if isinstance(r, dict)]
                    break
            else:
                if _get_ci_field(raw_obj, ("metric_type", "metric", "metric_name")) is not None:
                    rows = [raw_obj]
    else:
        _, tbl_rows = _read_table_rows(shuffle_path)
        rows = list(tbl_rows)

    if not rows:
        findings.append(
            {
                "rule": "EMPTY_LABEL_SHUFFLE_METRICS",
                "severity": "CRITICAL",
                "detail": f"No permutation-null runs found in '{shuffle_path.name}'",
            }
        )
        return {
            "status": "REJECTED",
            "max_auroc": max_auroc,
            "max_abs_r": max_abs_r,
            "runs_evaluated": 0,
            "leakage_detected": False,
            "runs": [],
            "findings": findings,
        }

    runs: List[Dict[str, Any]] = []
    leakage_detected = False
    for idx, row in enumerate(rows, start=1):
        mtype = str(_get_ci_field(row, ("metric_type", "metric", "metric_name")) or "").strip().lower()
        obs = _to_float(_get_ci_field(row, ("observed_null_value", "null_value", "observed_value", "value", "metric_value")))
        seed_raw = _get_ci_field(row, ("seed", "permutation_seed"))
        baseline = _to_float(_get_ci_field(row, ("baseline_prevalence", "baseline_random", "random_baseline", "prevalence")))
        if not mtype or obs is None:
            findings.append(
                {
                    "rule": "INVALID_LABEL_SHUFFLE_ROW",
                    "severity": "CRITICAL",
                    "detail": f"Run #{idx} missing valid metric_type or observed_null_value",
                }
            )
            continue

        leaked = False
        threshold_desc = ""
        if mtype in ("auroc", "roc_auc", "auc"):
            threshold_desc = f"<= {max_auroc}"
            if obs > max_auroc:
                leaked = True
        elif mtype in ("pearson_r", "spearman_r", "r2"):
            threshold_desc = f"|val| <= {max_abs_r}"
            if abs(obs) > max_abs_r:
                leaked = True
        elif mtype == "auprc":
            if baseline is not None:
                threshold_desc = f"<= baseline({baseline:.4g}) + {max_abs_r}"
                if (obs - baseline) > max_abs_r:
                    leaked = True
            else:
                threshold_desc = "baseline_prevalence/baseline_random not provided"
        else:
            findings.append(
                {
                    "rule": "UNRECOGNIZED_SHUFFLE_METRIC",
                    "severity": "WARNING",
                    "detail": f"Run #{idx}: unrecognized metric_type '{mtype}'",
                }
            )

        if leaked:
            leakage_detected = True
            findings.append(
                {
                    "rule": "LABEL_SHUFFLE_LEAKAGE",
                    "severity": "CRITICAL",
                    "metric_type": mtype,
                    "observed_null_value": round(obs, 8),
                    "seed": seed_raw,
                    "detail": (
                        f"Permutation-null {mtype}={obs:.6g} exceeds chance gate ({threshold_desc}); "
                        f"target or preprocessing leakage suspected"
                    ),
                }
            )

        run_rec: Dict[str, Any] = {
            "metric_type": mtype,
            "observed_null_value": round(obs, 8),
            "leakage": leaked,
        }
        if seed_raw is not None and str(seed_raw).strip() != "":
            run_rec["seed"] = seed_raw
        if baseline is not None:
            run_rec["baseline_random"] = round(baseline, 8)
        runs.append(run_rec)

    has_crit = any(f["severity"] == "CRITICAL" for f in findings)
    return {
        "status": "SHUFFLE-NULL-CLEAN" if not has_crit else "REJECTED",
        "max_auroc": max_auroc,
        "max_abs_r": max_abs_r,
        "runs_evaluated": len(runs),
        "leakage_detected": leakage_detected,
        "runs": runs,
        "findings": findings,
    }


def _is_sign_flipped(effect: float, reference: float) -> bool:
    if abs(reference) <= 1e-9:
        return False
    return (effect * reference) <= 0.0


def run_recompute_verification(
    *,
    raw_data: Path,
    group_col: str,
    control_level: str,
    treated_level: str,
    value_col: str,
    unit_col: Optional[str] = None,
    covariate_cols: Sequence[str] = (),
    script_path: Optional[Path] = None,
    reported_effect: Optional[float] = None,
    rel_tol: float = 0.05,
    missing_warn: float = 0.15,
    missing_crit: float = 0.20,
    cross_lang_r: bool = False,
    ablation_table: Optional[Path] = None,
    ablation_min_delta: float = 0.005,
    ablation_direction: str = "maximize",
    strict_ablation: bool = False,
    label_shuffle_metrics: Optional[Path] = None,
    shuffle_max_auroc: float = 0.58,
    shuffle_max_abs_r: float = 0.15,
) -> Dict[str, Any]:
    if not raw_data.exists():
        return {
            "status": "REJECTED",
            "critical_count": 1,
            "warning_count": 0,
            "findings": [{"rule": "RAW_DATA_MISSING", "severity": "CRITICAL", "detail": str(raw_data)}],
        }

    headers, rows = _read_table_rows(raw_data)
    required_cols = [group_col, value_col] + list(covariate_cols) + ([unit_col] if unit_col else [])
    missing_cols = [c for c in required_cols if c not in headers]
    if missing_cols:
        return {
            "status": "REJECTED",
            "critical_count": 1,
            "warning_count": 0,
            "findings": [
                {
                    "rule": "MISSING_REQUIRED_COLUMNS",
                    "severity": "CRITICAL",
                    "detail": f"Columns missing in {raw_data.name}: {missing_cols}",
                }
            ],
        }

    findings: List[Dict[str, Any]] = []
    cov_list = list(covariate_cols)
    n_covs = len(cov_list)

    arm_row_total: Counter[str] = Counter()
    arm_row_valid: Counter[str] = Counter()
    unit_buckets: Dict[Tuple[str, str], Dict[str, Any]] = {}

    for idx, row in enumerate(rows):
        grp = str(row.get(group_col, "")).strip()
        if grp == control_level:
            arm = "control"
            trt_flag = 0.0
        elif grp == treated_level:
            arm = "treated"
            trt_flag = 1.0
        else:
            continue

        arm_row_total[arm] += 1
        uid = str(row.get(unit_col, "")).strip() if unit_col else f"__row_{idx}"
        unit_missing_id = bool(unit_col and uid.lower() in _MISSING_TOKENS)
        if unit_missing_id:
            uid = f"__missing_unit_{idx}"

        bucket = unit_buckets.setdefault(
            (arm, uid),
            {"arm": arm, "trt": trt_flag, "unit_id": uid, "valid_rows": [], "total_rows": 0},
        )
        bucket["total_rows"] += 1

        y_val = _to_float(row.get(value_col))
        cov_vals = [_to_float(row.get(c)) for c in cov_list]
        row_valid = (y_val is not None) and (not unit_missing_id) and all(cv is not None for cv in cov_vals)
        if row_valid and y_val is not None:
            arm_row_valid[arm] += 1
            bucket["valid_rows"].append((y_val, [float(cv) for cv in cov_vals if cv is not None]))

    valid_units: List[Dict[str, Any]] = []
    arm_unit_total: Counter[str] = Counter()
    arm_unit_valid: Counter[str] = Counter()
    for (_arm, _uid), b in unit_buckets.items():
        arm_unit_total[b["arm"]] += 1
        if b["valid_rows"]:
            arm_unit_valid[b["arm"]] += 1
            mean_y = statistics.mean(v[0] for v in b["valid_rows"])
            mean_covs = [
                statistics.mean(v[1][ci] for v in b["valid_rows"])
                for ci in range(n_covs)
            ]
            valid_units.append(
                {
                    "arm": b["arm"],
                    "trt": b["trt"],
                    "unit_id": b["unit_id"],
                    "y": mean_y,
                    "covs": mean_covs,
                    "valid_rows": b["valid_rows"],
                    "total_rows": b["total_rows"],
                }
            )

    def _arm_attrition(arm_key: str) -> Dict[str, Any]:
        rt = arm_row_total[arm_key]
        rv = arm_row_valid[arm_key]
        ut = arm_unit_total[arm_key]
        uv = arm_unit_valid[arm_key]
        row_miss = (rt - rv) / rt if rt > 0 else 1.0
        unit_miss = (ut - uv) / ut if ut > 0 else 1.0
        eff_miss = max(row_miss, unit_miss)
        return {
            "n_total": rt,
            "n_valid": rv,
            "missing_rate": round(eff_miss, 6),
            "row_missing_rate": round(row_miss, 6),
            "n_total_units": ut,
            "n_valid_units": uv,
            "unit_missing_rate": round(unit_miss, 6),
        }

    ctrl_att = _arm_attrition("control")
    trt_att = _arm_attrition("treated")
    diff_gap = max(
        abs(trt_att["missing_rate"] - ctrl_att["missing_rate"]),
        abs(trt_att["row_missing_rate"] - ctrl_att["row_missing_rate"]),
    )
    max_miss = max(ctrl_att["missing_rate"], trt_att["missing_rate"])

    if max_miss >= missing_crit or diff_gap >= 0.15:
        findings.append(
            {
                "rule": "SILENT_MNAR_ATTRITION",
                "severity": "CRITICAL",
                "detail": (
                    f"Missingness exceeds critical gate: control={ctrl_att['missing_rate']:.3f}, "
                    f"treated={trt_att['missing_rate']:.3f}, gap={diff_gap:.3f}"
                ),
            }
        )
    elif max_miss >= missing_warn or diff_gap >= missing_warn:
        findings.append(
            {
                "rule": "SILENT_MNAR_ATTRITION",
                "severity": "WARNING",
                "detail": (
                    f"Elevated missingness warning: control={ctrl_att['missing_rate']:.3f}, "
                    f"treated={trt_att['missing_rate']:.3f}, gap={diff_gap:.3f}"
                ),
            }
        )

    ctrl_vals = [u["y"] for u in valid_units if u["arm"] == "control"]
    trt_vals = [u["y"] for u in valid_units if u["arm"] == "treated"]

    if not ctrl_vals or not trt_vals:
        findings.append(
            {
                "rule": "EMPTY_VALID_ARM",
                "severity": "CRITICAL",
                "detail": f"Insufficient valid units: control={len(ctrl_vals)}, treated={len(trt_vals)}",
            }
        )
        crit_cnt = sum(1 for f in findings if f["severity"] == "CRITICAL")
        warn_cnt = sum(1 for f in findings if f["severity"] == "WARNING")
        return {
            "status": "REJECTED",
            "raw_data": str(raw_data.name),
            "attrition": {
                "control": ctrl_att,
                "treated": trt_att,
                "differential_attrition_gap": round(diff_gap, 6),
            },
            "critical_count": crit_cnt,
            "warning_count": warn_cnt,
            "findings": findings,
        }

    # Check 2: Clean-Room Oracle & Contrast / Drift
    unadjusted_mean_diff = statistics.mean(trt_vals) - statistics.mean(ctrl_vals)
    median_diff = statistics.median(trt_vals) - statistics.median(ctrl_vals)
    trimmed_mean_15pct_diff = _trimmed_mean(trt_vals, 0.15) - _trimmed_mean(ctrl_vals, 0.15)
    cov_ols_effect: Optional[float] = None
    if cov_list:
        try:
            cov_ols_effect = _solve_ols_treatment_effect(valid_units, n_covs)
            oracle_effect = cov_ols_effect
        except ValueError as exc:
            findings.append({"rule": "SINGULAR_OLS_DESIGN", "severity": "CRITICAL", "detail": str(exc)})
            oracle_effect = unadjusted_mean_diff
    else:
        oracle_effect = unadjusted_mean_diff

    # Optional cross-language R verification
    cross_r_eff: Optional[float] = None
    cross_r_rel_diff: Optional[float] = None
    cross_r_status = "NOT_RUN"
    if cross_lang_r or shutil.which("Rscript"):
        cross_r_eff, cross_r_status, r_err = _run_cross_lang_r(valid_units, n_covs)
        if cross_r_eff is not None:
            cross_r_rel_diff = abs(cross_r_eff - oracle_effect) / max(abs(oracle_effect), 1e-9)
            if cross_r_rel_diff > rel_tol:
                findings.append(
                    {
                        "rule": "CROSS_LANG_DISCREPANCY",
                        "severity": "CRITICAL",
                        "detail": f"Rscript lm() effect {cross_r_eff:.6g} diverges from Python oracle {oracle_effect:.6g} (rel_diff={cross_r_rel_diff:.4f})",
                    }
                )
        elif cross_lang_r and cross_r_status == "ERROR":
            findings.append(
                {
                    "rule": "CROSS_LANG_R_ERROR",
                    "severity": "WARNING",
                    "detail": r_err or "Cross-language Rscript check failed",
                }
            )

    eff_reported = reported_effect
    script_source = None
    if eff_reported is None and script_path is not None:
        eff_reported, script_err = _run_target_script(script_path, raw_data)
        script_source = script_path.name
        if script_err:
            findings.append(
                {
                    "rule": "SCRIPT_EXECUTION_FAILED",
                    "severity": "CRITICAL",
                    "detail": script_err,
                }
            )

    rel_diff: Optional[float] = None
    if eff_reported is not None:
        rel_diff = abs(eff_reported - oracle_effect) / max(abs(oracle_effect), 1e-9)
        if eff_reported * oracle_effect < 0.0 and abs(oracle_effect) > 1e-6:
            findings.append(
                {
                    "rule": "CONTRAST_SIGN_REVERSAL",
                    "severity": "CRITICAL",
                    "detail": f"Reported effect ({eff_reported:.6g}) has opposite sign to clean-room oracle ({oracle_effect:.6g})",
                }
            )
        if rel_diff > rel_tol:
            findings.append(
                {
                    "rule": "EXECUTION_DRIFT",
                    "severity": "CRITICAL",
                    "detail": f"Reported effect ({eff_reported:.6g}) drifts {rel_diff:.4%} from oracle ({oracle_effect:.6g}) > rel_tol={rel_tol:.2%}",
                }
            )

    # Check 3: Multiverse / Specification Curve Robustness
    spec_effects: Dict[str, float] = {
        "unadjusted_mean_diff": unadjusted_mean_diff,
        "median_diff": median_diff,
        "trimmed_mean_15pct_diff": trimmed_mean_15pct_diff,
    }
    if cov_ols_effect is not None:
        spec_effects["covariate_adjusted_ols"] = cov_ols_effect

    loo_effects: List[float] = []
    for drop_idx in range(len(valid_units)):
        sub_units = [u for j, u in enumerate(valid_units) if j != drop_idx]
        sub_ctrl = [u["y"] for u in sub_units if u["arm"] == "control"]
        sub_trt = [u["y"] for u in sub_units if u["arm"] == "treated"]
        if not sub_ctrl or not sub_trt:
            continue
        if cov_list:
            try:
                eff_loo = _solve_ols_treatment_effect(sub_units, n_covs, drop_constant_covs=True)
            except ValueError:
                continue
        else:
            eff_loo = statistics.mean(sub_trt) - statistics.mean(sub_ctrl)
        loo_effects.append(eff_loo)

    loo_min = min(loo_effects) if loo_effects else None
    loo_max = max(loo_effects) if loo_effects else None
    loo_sign_flips = sum(1 for eff in loo_effects if _is_sign_flipped(eff, oracle_effect))

    total_missing_rows = (arm_row_total["control"] - arm_row_valid["control"]) + (
        arm_row_total["treated"] - arm_row_valid["treated"]
    )
    n_miss_ctrl_units = arm_unit_total["control"] - arm_unit_valid["control"]
    n_miss_trt_units = arm_unit_total["treated"] - arm_unit_valid["treated"]

    miss_bounds: Optional[Dict[str, float]] = None
    if total_missing_rows > 0:
        all_valid = ctrl_vals + trt_vals
        g_min = min(all_valid)
        g_max = max(all_valid)
        if n_miss_ctrl_units > 0 or n_miss_trt_units > 0:
            imp_ctrl_cnt = n_miss_ctrl_units
            imp_trt_cnt = n_miss_trt_units
        else:
            # Sub-row missingness when all units have >=1 valid row
            imp_ctrl_cnt = arm_row_total["control"] - arm_row_valid["control"]
            imp_trt_cnt = arm_row_total["treated"] - arm_row_valid["treated"]
        worst_bound = statistics.mean(trt_vals + [g_min] * imp_trt_cnt) - statistics.mean(
            ctrl_vals + [g_max] * imp_ctrl_cnt
        )
        best_bound = statistics.mean(trt_vals + [g_max] * imp_trt_cnt) - statistics.mean(
            ctrl_vals + [g_min] * imp_ctrl_cnt
        )
        miss_bounds = {
            "min_valid_observed": round(g_min, 8),
            "max_valid_observed": round(g_max, 8),
            "worst_case_bound": round(worst_bound, 8),
            "best_case_bound": round(best_bound, 8),
        }
        spec_effects["missingness_worst_bound"] = worst_bound
        spec_effects["missingness_best_bound"] = best_bound

    summary_sign_flips = sum(1 for eff in spec_effects.values() if _is_sign_flipped(eff, oracle_effect))
    n_specs_tested = len(spec_effects) + len(loo_effects)
    sign_flips_total = summary_sign_flips + loo_sign_flips
    sign_flip_rate = sign_flips_total / max(1, n_specs_tested)

    outlier_fragile = (
        abs(unadjusted_mean_diff) > 1e-6
        and abs(median_diff) <= 0.10 * abs(unadjusted_mean_diff)
    )
    if sign_flip_rate >= 0.15 or loo_sign_flips >= 1 or outlier_fragile:
        reasons: List[str] = []
        if sign_flip_rate >= 0.15:
            reasons.append(f"sign_flip_rate={sign_flip_rate:.3f} >= 0.15")
        if loo_sign_flips >= 1:
            reasons.append(f"loo_sign_flips={loo_sign_flips}")
        if outlier_fragile:
            reasons.append(
                f"single-outlier fragility (mean_diff={unadjusted_mean_diff:.4g}, median_diff={median_diff:.4g})"
            )
        findings.append(
            {
                "rule": "MULTIVERSE_SIGN_FLIP",
                "severity": "CRITICAL",
                "detail": "; ".join(reasons),
            }
        )

    ablation_audit: Optional[Dict[str, Any]] = None
    if ablation_table is not None:
        ablation_audit = evaluate_ablation_table(
            ablation_table,
            min_delta=ablation_min_delta,
            direction=ablation_direction,
            strict_ablation=strict_ablation,
        )
        findings.extend(ablation_audit["findings"])

    label_shuffle_audit: Optional[Dict[str, Any]] = None
    if label_shuffle_metrics is not None:
        label_shuffle_audit = evaluate_label_shuffle_null(
            label_shuffle_metrics,
            max_auroc=shuffle_max_auroc,
            max_abs_r=shuffle_max_abs_r,
        )
        findings.extend(label_shuffle_audit["findings"])

    critical_count = sum(1 for f in findings if f["severity"] == "CRITICAL")
    high_count = sum(1 for f in findings if f["severity"] == "HIGH")
    warning_count = sum(1 for f in findings if f["severity"] == "WARNING")
    strict_ablation_failed = bool(
        strict_ablation
        and ablation_audit is not None
        and any(f.get("severity") in ("CRITICAL", "HIGH") for f in ablation_audit.get("findings", []))
    )
    status = "RECOMPUTE-VERIFIED" if (critical_count == 0 and not strict_ablation_failed) else "REJECTED"

    runner_label = (
        "cross-language-py-vs-r"
        if cross_r_eff is not None
        else ("script-subprocess-vs-stdlib" if script_source else "pure-stdlib-python")
    )
    diffs_for_max = [d for d in (rel_diff, cross_r_rel_diff) if d is not None]
    max_rel_diff = round(max(diffs_for_max), 8) if diffs_for_max else None

    result: Dict[str, Any] = {
        "status": status,
        "raw_data": raw_data.name,
        "unit_col": unit_col or "__row_index__",
        "covariate_cols": cov_list,
        "oracle_effect": round(oracle_effect, 8),
        "reported_effect": round(eff_reported, 8) if eff_reported is not None else None,
        "rel_diff": round(rel_diff, 8) if rel_diff is not None else None,
        "cross_lang_r_status": cross_r_status,
        "cross_lang_r_effect": round(cross_r_eff, 8) if cross_r_eff is not None else None,
        "cross_lang_rel_diff": round(cross_r_rel_diff, 8) if cross_r_rel_diff is not None else None,
        "dual_impl_verified": bool(status == "RECOMPUTE-VERIFIED" and (cross_r_eff is not None or eff_reported is not None)),
        "clean_room_runner": runner_label,
        "max_rel_diff": max_rel_diff,
        "n_claims_recomputed": 1,
        "attrition": {
            "control": ctrl_att,
            "treated": trt_att,
            "differential_attrition_gap": round(diff_gap, 6),
        },
        "multiverse": {
            "specifications": {k: round(v, 8) for k, v in spec_effects.items()},
            "n_specs_tested": n_specs_tested,
            "sign_flips_total": sign_flips_total,
            "sign_flip_rate": round(sign_flip_rate, 6),
            "loo_units_evaluated": len(loo_effects),
            "loo_min_effect": round(loo_min, 8) if loo_min is not None else None,
            "loo_max_effect": round(loo_max, 8) if loo_max is not None else None,
            "loo_sign_flips": loo_sign_flips,
            "outlier_fragile": outlier_fragile,
            "missingness_bounds": miss_bounds,
        },
        "critical_count": critical_count,
        "high_count": high_count,
        "warning_count": warning_count,
        "findings": findings,
    }
    if ablation_audit is not None:
        result["ablation_audit"] = ablation_audit
    if label_shuffle_audit is not None:
        result["label_shuffle_audit"] = label_shuffle_audit
    return result


def cmd_verify_recompute(args: argparse.Namespace) -> int:
    covs = [c.strip() for c in str(args.covariate_cols or "").split(",") if c.strip()]
    ablation_raw = getattr(args, "ablation_table", None)
    shuffle_raw = getattr(args, "label_shuffle_metrics", None)
    report = run_recompute_verification(
        raw_data=Path(args.raw_data).resolve(),
        group_col=args.group_col,
        control_level=args.control_level,
        treated_level=args.treated_level,
        value_col=args.value_col,
        unit_col=args.unit_col,
        covariate_cols=covs,
        script_path=Path(args.script).resolve() if args.script else None,
        reported_effect=args.reported_effect,
        rel_tol=float(args.rel_tol),
        missing_warn=float(args.missing_warn),
        missing_crit=float(args.missing_crit),
        cross_lang_r=bool(args.cross_lang_r),
        ablation_table=Path(ablation_raw).resolve() if ablation_raw else None,
        ablation_min_delta=float(getattr(args, "ablation_min_delta", 0.005)),
        ablation_direction=str(getattr(args, "ablation_direction", "maximize")),
        strict_ablation=bool(getattr(args, "strict_ablation", False)),
        label_shuffle_metrics=Path(shuffle_raw).resolve() if shuffle_raw else None,
        shuffle_max_auroc=float(getattr(args, "shuffle_max_auroc", 0.58)),
        shuffle_max_abs_r=float(getattr(args, "shuffle_max_abs_r", 0.15)),
    )
    _write_json_out(report, args.output)
    return 0 if report["status"] == "RECOMPUTE-VERIFIED" else 1
