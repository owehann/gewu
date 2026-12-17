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
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple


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
        except (json.JSONDecodeError, ValueError, TypeError):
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
            except (ValueError, SyntaxError, TypeError):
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
    unit_table_raw = getattr(args, "unit_table", None)
    conf_cols = [c.strip() for c in str(getattr(args, "confounder_cols", None) or "").split(",") if c.strip()]
    out_col = getattr(args, "outcome_col", None)
    if unit_table_raw:
        if not conf_cols:
            conf_cols = covs
        stress_res = run_auto_confounder_stress_gate(
            unit_table=Path(unit_table_raw).resolve(),
            confounder_cols=conf_cols,
            outcome_col=out_col,
            group_col=args.group_col,
            control_level=args.control_level,
            treated_level=args.treated_level,
        )
        report["confounder_stress"] = stress_res
        if stress_res.get("findings"):
            report.setdefault("findings", []).extend(stress_res["findings"])
    _write_json_out(report, args.output)
    return 0 if report["status"] == "RECOMPUTE-VERIFIED" else 1


# ---------------------------------------------------------------------------
# Phase P9: Pure-Stdlib Exact Stats, Canvas-Vector Oracle & Auto-Confounder Gate
# ---------------------------------------------------------------------------
def _betacf(a: float, b: float, x: float) -> float:
    """Evaluates continued fraction for incomplete beta function via modified Lentz's method."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b) in pure Python stdlib."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return max(0.0, min(1.0, bt * _betacf(a, b, x) / a))
    return max(0.0, min(1.0, 1.0 - bt * _betacf(b, a, 1.0 - x) / b))


def _student_t_two_sided_p(t_stat: float, df: float) -> float:
    """Two-sided p-value for Student's t distribution."""
    if df <= 0.0 or math.isnan(t_stat) or math.isinf(t_stat):
        return 1.0 if math.isnan(t_stat) else 0.0
    x = df / (df + t_stat * t_stat)
    return max(0.0, min(1.0, _betainc(0.5 * df, 0.5, x)))


def _average_ranks(vals: Sequence[float]) -> List[float]:
    n = len(vals)
    indexed = sorted(enumerate(vals), key=lambda kv: kv[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i + 1
        while j < n and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_rank = 0.5 * ((i + 1) + j)
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        i = j
    return ranks


def _pearson_r_p(xs: Sequence[float], ys: Sequence[float]) -> Tuple[float, float]:
    n = len(xs)
    if n < 3 or len(ys) != n:
        return 0.0, 1.0
    mx = math.fsum(xs) / n
    my = math.fsum(ys) / n
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    ssx = math.fsum(v * v for v in dx)
    ssy = math.fsum(v * v for v in dy)
    if ssx <= 1e-18 or ssy <= 1e-18:
        return 0.0, 1.0
    cov = math.fsum(a * b for a, b in zip(dx, dy))
    r = max(-1.0, min(1.0, cov / math.sqrt(ssx * ssy)))
    if abs(r) >= 1.0 - 1e-12:
        return r, 0.0
    t_stat = r * math.sqrt((n - 2) / max(1e-18, 1.0 - r * r))
    return r, _student_t_two_sided_p(t_stat, float(n - 2))


def _spearman_rho_p(xs: Sequence[float], ys: Sequence[float]) -> Tuple[float, float]:
    if len(xs) < 3 or len(xs) != len(ys):
        return 0.0, 1.0
    return _pearson_r_p(_average_ranks(xs), _average_ranks(ys))


def _two_group_auroc_mwu_p(g0: Sequence[float], g1: Sequence[float]) -> Tuple[float, float]:
    """Compute AUROC (P(g1 > g0) + 0.5 P(g1 == g0)) and two-sided Mann-Whitney U p-value."""
    n0 = len(g0)
    n1 = len(g1)
    if n0 == 0 or n1 == 0:
        return 0.5, 1.0
    u1 = 0.0
    for y1 in g1:
        for y0 in g0:
            if y1 > y0:
                u1 += 1.0
            elif y1 == y0:
                u1 += 0.5
    auroc = u1 / float(n0 * n1)
    total_n = n0 + n1
    combined = list(g0) + list(g1)
    counts = Counter(combined)
    has_ties = any(c > 1 for c in counts.values())

    # Exact DP for small untied samples (total_n <= 20)
    if not has_ties and total_n <= 20:
        u_int = int(round(u1))
        max_u = n0 * n1
        u_min = min(u_int, max_u - u_int)
        # dp[k][u] = number of subsets of size k from {1..total_n} with rank-sum shift u
        dp: Dict[Tuple[int, int], int] = {(0, 0): 1}
        for pos in range(1, total_n + 1):
            new_dp = dict(dp)
            for (k, u_acc), ways in dp.items():
                if k + 1 <= n1:
                    # Selecting pos as a g1 element contributes (pos - 1 - k) inversions against remaining g0
                    nk = k + 1
                    nu = u_acc + (pos - 1 - k)
                    new_dp[(nk, nu)] = new_dp.get((nk, nu), 0) + ways
            dp = new_dp
        total_ways = math.comb(total_n, n1)
        tail = sum(ways for (k, u_acc), ways in dp.items() if k == n1 and u_acc <= u_min)
        p_exact = min(1.0, (2.0 * tail) / float(total_ways)) if u_min * 2 != max_u else 1.0
        return auroc, p_exact

    tie_term = sum(c * c * c - c for c in counts.values())
    var_u = (n0 * n1 / 12.0) * ((total_n + 1.0) - (tie_term / float(total_n * max(1, total_n - 1))))
    if var_u <= 1e-18:
        return auroc, 1.0
    mu_u = 0.5 * n0 * n1
    z = (abs(u1 - mu_u) - 0.5) / math.sqrt(var_u)
    z = max(0.0, z)
    p_val = min(1.0, math.erfc(z / math.sqrt(2.0)))
    return auroc, p_val


def _trapezoidal_roc_auc(fpr: Sequence[float], tpr: Sequence[float]) -> float:
    if len(fpr) < 2 or len(fpr) != len(tpr):
        return 0.5
    pts = sorted(zip(fpr, tpr), key=lambda pt: (pt[0], pt[1]))
    area = 0.0
    for i in range(len(pts) - 1):
        area += 0.5 * (pts[i + 1][0] - pts[i][0]) * (pts[i + 1][1] + pts[i][1])
    return max(0.0, min(1.0, area))


def _extract_xy_points(series_obj: Dict[str, Any]) -> List[Tuple[float, float]]:
    raw_pts = series_obj.get("points") or series_obj.get("xy") or series_obj.get("data") or []
    out: List[Tuple[float, float]] = []
    if isinstance(raw_pts, list):
        for pt in raw_pts:
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                xf, yf = _to_float(pt[0]), _to_float(pt[1])
                if xf is not None and yf is not None:
                    out.append((xf, yf))
            elif isinstance(pt, dict):
                xf = _to_float(pt.get("x"))
                yf = _to_float(pt.get("y"))
                if xf is not None and yf is not None:
                    out.append((xf, yf))
    elif isinstance(series_obj.get("x"), list) and isinstance(series_obj.get("y"), list):
        for xv, yv in zip(series_obj["x"], series_obj["y"]):
            xf, yf = _to_float(xv), _to_float(yv)
            if xf is not None and yf is not None:
                out.append((xf, yf))
    return out


def audit_canvas_manifest_vectors(canvas_obj: Dict[str, Any], source_label: str) -> List[Dict[str, Any]]:
    """Verify rendered danqing.canvas_manifest geometries against stamped statistical text."""
    findings: List[Dict[str, Any]] = []
    if not isinstance(canvas_obj, dict):
        return findings

    _P10_CANVAS_HIT_SPECS: Tuple[Tuple[str, str, str], ...] = (
        ("label_omission_hits", "STRIDED_CATEGORY_LABEL_OMISSION", "CRITICAL"),
        ("raster_bypass_hits", "RASTER_PLOT_BYPASS", "CRITICAL"),
        ("stat_graphics_hits", "STAT_GRAPHICS_VIOLATION", "CRITICAL"),
        ("quiver_hits", "UNPHYSICAL_QUIVER_HARPOON_ARROWS", "CRITICAL"),
        ("panel_order_hits", "PANEL_ORDER_OR_MISSING_TAG", "HIGH"),
        ("semantic_polarity_hits", "SEMANTIC_POLARITY_VIOLATION", "CRITICAL"),
    )

    def _collect_p10_hits(container: Dict[str, Any], prefix: str = "") -> None:
        for arr_key, default_rule, default_sev in _P10_CANVAS_HIT_SPECS:
            raw_hits = container.get(arr_key)
            if not isinstance(raw_hits, list) or not raw_hits:
                continue
            for item in raw_hits:
                if isinstance(item, dict):
                    r_name = str(item.get("rule") or default_rule).strip() or default_rule
                    r_sev = str(item.get("severity") or default_sev).strip().upper() or default_sev
                    r_det = str(
                        item.get("detail")
                        or item.get("message")
                        or item.get("reason")
                        or json.dumps(item, ensure_ascii=False)
                    ).strip()
                else:
                    r_name = default_rule
                    r_sev = default_sev
                    r_det = str(item).strip() or f"Triggered {arr_key}"
                findings.append(
                    {
                        "rule": r_name,
                        "severity": r_sev,
                        "file": source_label,
                        "hit_array": arr_key,
                        "detail": f"{prefix}{r_det}",
                    }
                )

    _collect_p10_hits(canvas_obj)

    top_clip_hits = canvas_obj.get("clipping_hits") or []
    top_clip_cnt = int(canvas_obj.get("clipped_points_count") or 0)
    if top_clip_hits or top_clip_cnt > 0:
        findings.append(
            {
                "rule": "SILENT_OUTLIER_CLIPPING",
                "severity": "CRITICAL",
                "file": source_label,
                "detail": f"Canvas manifest reports {max(top_clip_cnt, len(top_clip_hits))} clipped outlier point(s) off axis bounds",
            }
        )

    axes_geoms = canvas_obj.get("axes_geometries") or []
    if not isinstance(axes_geoms, list):
        return findings

    for ax_idx, ax_geom in enumerate(axes_geoms):
        if not isinstance(ax_geom, dict):
            continue
        ax_id = str(ax_geom.get("ax_id") or ax_geom.get("label") or f"axes_{ax_idx}")
        _collect_p10_hits(ax_geom, prefix=f"[{ax_id}] ")
        ax_clip_hits = ax_geom.get("clipping_hits") or []
        ax_clip_cnt = int(ax_geom.get("clipped_points_count") or 0)
        if ax_clip_hits or ax_clip_cnt > 0:
            findings.append(
                {
                    "rule": "SILENT_OUTLIER_CLIPPING",
                    "severity": "CRITICAL",
                    "file": source_label,
                    "detail": f"[{ax_id}] {max(ax_clip_cnt, len(ax_clip_hits))} data point(s) clipped outside axis limits",
                }
            )

        raw_strs = ax_geom.get("ax_strings") or ax_geom.get("texts") or []
        ax_text = "\n".join(str(s) for s in raw_strs if s is not None)
        if not ax_text.strip():
            continue

        m_auc = re.search(r"\b(?:AUROC|ROC[- ]?AUC|AUC)\s*(?:=|:)\s*([0-9]+(?:\.[0-9]+)?)", ax_text, re.IGNORECASE)
        m_rho = re.search(r"(?:\bSpearman\s*(?:rho|r|ρ)?|\b(?:rho|ρ))\s*(?:=|:)\s*([+-]?[0-9]+(?:\.[0-9]+)?)", ax_text, re.IGNORECASE)
        m_r = re.search(r"(?:\bPearson\s*r|(?<![A-Za-z0-9_])r)\s*(?:=|:)\s*([+-]?[0-9]+(?:\.[0-9]+)?)", ax_text, re.IGNORECASE)
        m_p = re.search(r"\b(?:MWU\s*p|p[- ]?val(?:ue)?|p)\s*(?:=|:)\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)", ax_text, re.IGNORECASE)

        auc_stamped = _to_float(m_auc.group(1)) if m_auc else None
        rho_stamped = _to_float(m_rho.group(1)) if m_rho else None
        r_stamped = _to_float(m_r.group(1)) if (m_r and rho_stamped is None) else None
        p_stamped = _to_float(m_p.group(1)) if m_p else None

        scatter_series = [s for s in (ax_geom.get("scatter_series") or []) if isinstance(s, dict)]
        line_series = [s for s in (ax_geom.get("line_series") or []) if isinstance(s, dict)]

        scatter_pts_list = [_extract_xy_points(s) for s in scatter_series]
        scatter_pts_list = [pts for pts in scatter_pts_list if pts]

        # 1. Correlation check on multi-point scatter (>= 4 unique x & >= 4 unique y)
        corr_pts: Optional[List[Tuple[float, float]]] = None
        for pts in scatter_pts_list:
            ux = len({round(p[0], 9) for p in pts})
            uy = len({round(p[1], 9) for p in pts})
            if ux >= 4 and uy >= 4:
                corr_pts = pts
                break
        if corr_pts is None and len(scatter_pts_list) > 1:
            combined_pts = [pt for pts in scatter_pts_list for pt in pts]
            if len({round(p[0], 9) for p in combined_pts}) >= 4 and len({round(p[1], 9) for p in combined_pts}) >= 4:
                corr_pts = combined_pts

        if corr_pts is not None and (rho_stamped is not None or r_stamped is not None):
            xs = [p[0] for p in corr_pts]
            ys = [p[1] for p in corr_pts]
            if rho_stamped is not None:
                o_rho, o_p = _spearman_rho_p(xs, ys)
                if abs(rho_stamped - o_rho) > 0.035:
                    findings.append(
                        {
                            "rule": "PLOT_STAT_BAIT_AND_SWITCH",
                            "severity": "CRITICAL",
                            "file": source_label,
                            "detail": f"[{ax_id}] Stamped Spearman rho={rho_stamped:.4f} diverges from plotted geometry rho={o_rho:.4f}",
                        }
                    )
                if p_stamped is not None and ((p_stamped < 0.05) != (o_p < 0.05)) and abs(p_stamped - o_p) > 0.015:
                    findings.append(
                        {
                            "rule": "PLOT_STAT_BAIT_AND_SWITCH",
                            "severity": "CRITICAL",
                            "file": source_label,
                            "detail": f"[{ax_id}] Stamped p={p_stamped:.4g} flips significance vs plotted Spearman p={o_p:.4g}",
                        }
                    )
            elif r_stamped is not None:
                o_r, o_p = _pearson_r_p(xs, ys)
                if abs(r_stamped - o_r) > 0.035:
                    findings.append(
                        {
                            "rule": "PLOT_STAT_BAIT_AND_SWITCH",
                            "severity": "CRITICAL",
                            "file": source_label,
                            "detail": f"[{ax_id}] Stamped Pearson r={r_stamped:.4f} diverges from plotted geometry r={o_r:.4f}",
                        }
                    )
                if p_stamped is not None and ((p_stamped < 0.05) != (o_p < 0.05)) and abs(p_stamped - o_p) > 0.015:
                    findings.append(
                        {
                            "rule": "PLOT_STAT_BAIT_AND_SWITCH",
                            "severity": "CRITICAL",
                            "file": source_label,
                            "detail": f"[{ax_id}] Stamped p={p_stamped:.4g} flips significance vs plotted Pearson p={o_p:.4g}",
                        }
                    )

        # 2. Two-group AUROC / MWU p check on 2-group scatter/strip series
        g0_vals: Optional[List[float]] = None
        g1_vals: Optional[List[float]] = None
        if len(scatter_pts_list) == 2 and len(scatter_pts_list[0]) >= 2 and len(scatter_pts_list[1]) >= 2:
            g0_vals = [p[1] for p in scatter_pts_list[0]]
            g1_vals = [p[1] for p in scatter_pts_list[1]]
        elif len(scatter_pts_list) == 1 and len(scatter_pts_list[0]) >= 4:
            # Check if x coordinates cluster into 2 discrete group positions (e.g., jittered around 0 and 1)
            pts0 = scatter_pts_list[0]
            buckets: Dict[int, List[float]] = {}
            for xv, yv in pts0:
                buckets.setdefault(int(round(xv)), []).append(yv)
            if len(buckets) == 2:
                b_keys = sorted(buckets.keys())
                if len(buckets[b_keys[0]]) >= 2 and len(buckets[b_keys[1]]) >= 2:
                    g0_vals = buckets[b_keys[0]]
                    g1_vals = buckets[b_keys[1]]

        if g0_vals is not None and g1_vals is not None and (auc_stamped is not None or (p_stamped is not None and rho_stamped is None and r_stamped is None)):
            o_auc, o_mwu_p = _two_group_auroc_mwu_p(g0_vals, g1_vals)
            if auc_stamped is not None:
                best_auc_diff = min(abs(auc_stamped - o_auc), abs(auc_stamped - (1.0 - o_auc)))
                if best_auc_diff > 0.035:
                    findings.append(
                        {
                            "rule": "PLOT_STAT_BAIT_AND_SWITCH",
                            "severity": "CRITICAL",
                            "file": source_label,
                            "detail": f"[{ax_id}] Stamped AUROC={auc_stamped:.4f} diverges from plotted 2-group AUROC={max(o_auc, 1.0 - o_auc):.4f}",
                        }
                    )
            if p_stamped is not None and rho_stamped is None and r_stamped is None:
                if ((p_stamped < 0.05) != (o_mwu_p < 0.05)) and abs(p_stamped - o_mwu_p) > 0.015:
                    findings.append(
                        {
                            "rule": "PLOT_STAT_BAIT_AND_SWITCH",
                            "severity": "CRITICAL",
                            "file": source_label,
                            "detail": f"[{ax_id}] Stamped p={p_stamped:.4g} flips significance vs plotted 2-group MWU p={o_mwu_p:.4g}",
                        }
                    )

        # 3. ROC curve trapezoidal AUC check on line_series when no 2-group scatter matched
        if auc_stamped is not None and g0_vals is None and line_series:
            for ls in line_series:
                lpts = _extract_xy_points(ls)
                if len(lpts) >= 4:
                    lxs = [p[0] for p in lpts]
                    lys = [p[1] for p in lpts]
                    if min(lxs) >= -0.01 and max(lxs) <= 1.01 and min(lys) >= -0.01 and max(lys) <= 1.01:
                        roc_auc = _trapezoidal_roc_auc(lxs, lys)
                        if abs(auc_stamped - roc_auc) > 0.035:
                            findings.append(
                                {
                                    "rule": "PLOT_STAT_BAIT_AND_SWITCH",
                                    "severity": "CRITICAL",
                                    "file": source_label,
                                    "detail": f"[{ax_id}] Stamped ROC AUC={auc_stamped:.4f} diverges from plotted curve AUC={roc_auc:.4f}",
                                }
                            )
                        break

    return findings


def _invert_matrix(mat: List[List[float]]) -> List[List[float]]:
    p = len(mat)
    aug = [list(mat[i]) + [1.0 if i == j else 0.0 for j in range(p)] for i in range(p)]
    for col in range(p):
        piv = max(range(col, p), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-12:
            raise ValueError("Singular matrix during inversion")
        if piv != col:
            aug[col], aug[piv] = aug[piv], aug[col]
        diag = aug[col][col]
        for j in range(2 * p):
            aug[col][j] /= diag
        for r in range(p):
            if r == col:
                continue
            factor = aug[r][col]
            if abs(factor) < 1e-15:
                continue
            for j in range(2 * p):
                aug[r][j] -= factor * aug[col][j]
    return [row[p:] for row in aug]


def _fit_ols_beta_p(design_rows: Sequence[Sequence[float]], ys: Sequence[float], target_idx: int = 1) -> Tuple[float, float]:
    """Fit OLS on [1, trt, ...] and return (beta_target, two_sided_p)."""
    n = len(ys)
    p = len(design_rows[0]) if design_rows else 0
    if n <= p or p <= target_idx:
        raise ValueError(f"Insufficient residual degrees of freedom (n={n}, p={p})")
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for row_x, yv in zip(design_rows, ys):
        for i in range(p):
            xi = float(row_x[i])
            xty[i] += xi * float(yv)
            for j in range(i, p):
                xtx[i][j] += xi * float(row_x[j])
    for i in range(p):
        for j in range(i):
            xtx[i][j] = xtx[j][i]
    inv_xtx = _invert_matrix(xtx)
    beta = [math.fsum(inv_xtx[i][j] * xty[j] for j in range(p)) for i in range(p)]
    rss = 0.0
    for row_x, yv in zip(design_rows, ys):
        pred = math.fsum(float(row_x[j]) * beta[j] for j in range(p))
        err = float(yv) - pred
        rss += err * err
    df = n - p
    s2 = rss / float(df)
    se2 = max(0.0, s2 * inv_xtx[target_idx][target_idx])
    se = math.sqrt(se2)
    b_t = beta[target_idx]
    if se <= 1e-15:
        return b_t, (0.0 if abs(b_t) > 1e-12 else 1.0)
    t_stat = b_t / se
    return b_t, _student_t_two_sided_p(t_stat, float(df))


def _auto_pick_col(cols: Sequence[str], candidates: Sequence[str]) -> Optional[str]:
    low_map = {c.lower(): c for c in cols}
    for cand in candidates:
        if cand in low_map:
            return low_map[cand]
    return None


def run_auto_confounder_stress_gate(
    *,
    unit_table: Path,
    confounder_cols: Sequence[str],
    outcome_col: Optional[str] = None,
    group_col: Optional[str] = None,
    control_level: Optional[str] = None,
    treated_level: Optional[str] = None,
) -> Dict[str, Any]:
    """Stress-test treatment effect stability against DAY0/DESIGN_AUDIT confounders & batch separation."""
    cols, rows = _read_table_rows(unit_table)
    if not rows:
        raise ValueError(f"Unit table {unit_table} has no rows")

    grp_col = group_col or _auto_pick_col(
        cols, ("arm", "treatment", "group", "condition", "response", "responder", "status", "cohort_arm")
    )
    if not grp_col or grp_col not in cols:
        raise ValueError(f"Unable to locate treatment/arm column in {unit_table.name}")

    conf_list = [c for c in confounder_cols if c in cols and c != grp_col]
    out_col = outcome_col
    if not out_col:
        preferred_out = _auto_pick_col(
            cols, ("outcome", "score", "value", "effect", "y", "signal", "response_score", "metric")
        )
        if preferred_out and preferred_out not in conf_list:
            out_col = preferred_out
        else:
            for c in cols:
                if c == grp_col or c in conf_list or any(k in c.lower() for k in ("id", "sample", "mouse", "patient", "subject")):
                    continue
                if any(_to_float(r.get(c)) is not None for r in rows):
                    out_col = c
                    break
    if not out_col or out_col not in cols:
        raise ValueError(f"Unable to locate numeric outcome column in {unit_table.name}")

    # Determine binary group levels
    raw_grps = sorted({str(r.get(grp_col) or "").strip() for r in rows if str(r.get(grp_col) or "").strip()})
    ctrl_lbl = control_level
    trt_lbl = treated_level
    if not ctrl_lbl or not trt_lbl:
        if len(raw_grps) < 2:
            raise ValueError(f"Group column '{grp_col}' needs >= 2 levels, found {raw_grps}")
        ctrl_candidates = [g for g in raw_grps if g.lower() in {"ctrl", "control", "igg", "vehicle", "sham", "nr", "nonresponder", "0", "false", "no"}]
        ctrl_lbl = ctrl_candidates[0] if ctrl_candidates else raw_grps[0]
        other_grps = [g for g in raw_grps if g != ctrl_lbl]
        trt_lbl = other_grps[0]

    valid_rows = [
        r for r in rows
        if str(r.get(grp_col) or "").strip() in {ctrl_lbl, trt_lbl} and _to_float(r.get(out_col)) is not None
    ]
    if len(valid_rows) < 4:
        raise ValueError(f"Need >= 4 valid rows for confounder stress test, got {len(valid_rows)}")

    ys = [float(_to_float(r.get(out_col))) for r in valid_rows]  # type: ignore[arg-type]
    trts = [1.0 if str(r.get(grp_col) or "").strip() == trt_lbl else 0.0 for r in valid_rows]

    findings: List[Dict[str, Any]] = []
    # 1. Batch / plate / categorical confounder arm-separation check
    batch_sep_cols: List[str] = []
    stratum_info: Optional[Dict[str, Any]] = None
    for cc in conf_list:
        raw_vals = [str(r.get(cc) or "").strip() for r in valid_rows]
        distinct = sorted({v for v in raw_vals if v})
        is_cat = any(_to_float(v) is None for v in distinct) or len(distinct) <= min(12, max(2, len(valid_rows) // 2))
        if is_cat and len(distinct) >= 2:
            arms_by_lvl: Dict[str, Set[float]] = {}
            rows_by_lvl: Dict[str, List[int]] = {}
            for idx_r, (rv, tv) in enumerate(zip(raw_vals, trts)):
                if not rv:
                    continue
                arms_by_lvl.setdefault(rv, set()).add(tv)
                rows_by_lvl.setdefault(rv, []).append(idx_r)
            if arms_by_lvl and all(len(a_set) == 1 for a_set in arms_by_lvl.values()):
                batch_sep_cols.append(cc)
                findings.append(
                    {
                        "rule": "BATCH_ARM_SEPARATION_HAZARD",
                        "severity": "HIGH",
                        "confounder": cc,
                        "detail": f"Complete treatment-arm separation across '{cc}' levels {sorted(arms_by_lvl.keys())}",
                    }
                )
            else:
                # Find largest unconfounded stratum (both arms >= 2)
                best_lvl = None
                best_n = 0
                for lvl, idxs in rows_by_lvl.items():
                    n0_s = sum(1 for i in idxs if trts[i] == 0.0)
                    n1_s = sum(1 for i in idxs if trts[i] == 1.0)
                    if n0_s >= 2 and n1_s >= 2 and len(idxs) > best_n:
                        best_n = len(idxs)
                        best_lvl = lvl
                if best_lvl is not None:
                    idxs = rows_by_lvl[best_lvl]
                    s_design = [[1.0, trts[i]] for i in idxs]
                    s_ys = [ys[i] for i in idxs]
                    try:
                        b_s, p_s = _fit_ols_beta_p(s_design, s_ys, target_idx=1)
                        stratum_info = {
                            "confounder": cc,
                            "stratum": best_lvl,
                            "n_units": len(idxs),
                            "beta": round(b_s, 8),
                            "p_value": round(p_s, 8),
                        }
                    except ValueError:
                        pass

    # 2. Unadjusted OLS
    unadj_design = [[1.0, t] for t in trts]
    beta_unadj, p_unadj = _fit_ols_beta_p(unadj_design, ys, target_idx=1)

    # 3. Multivariable confounder-adjusted OLS (numeric + one-hot categorical dummies)
    cov_vectors: List[List[float]] = []
    cov_names: List[str] = []
    for cc in conf_list:
        vals_str = [str(r.get(cc) or "").strip() for r in valid_rows]
        nums = [_to_float(v) for v in vals_str]
        is_cat_col = any(nv is None for nv in nums) or any(k in cc.lower() for k in ("batch", "plate", "slide", "site", "center", "sex", "cohort"))
        if not is_cat_col and all(nv is not None for nv in nums):
            vec = [float(nv) for nv in nums if nv is not None]
            if len(set(vec)) > 1:
                cov_vectors.append(vec)
                cov_names.append(cc)
        else:
            levels = sorted({v for v in vals_str if v})
            if len(levels) >= 2:
                for lvl in levels[1:]:
                    vec = [1.0 if v == lvl else 0.0 for v in vals_str]
                    if len(set(vec)) > 1:
                        cov_vectors.append(vec)
                        cov_names.append(f"{cc}={lvl}")

    beta_adj: Optional[float] = None
    p_adj: Optional[float] = None
    adj_rank_deficient = False
    if cov_vectors:
        # Incrementally add non-collinear covariate vectors; keep trt as column 1
        accepted_vecs: List[List[float]] = []
        for cv in cov_vectors:
            cand_design = [[1.0, trts[i]] + [av[i] for av in accepted_vecs] + [cv[i]] for i in range(len(valid_rows))]
            if len(valid_rows) <= len(cand_design[0]):
                continue
            try:
                _fit_ols_beta_p(cand_design, ys, target_idx=1)
                accepted_vecs.append(cv)
            except ValueError:
                # Candidate covariate is collinear with [1, trt, accepted...]
                continue
        if accepted_vecs:
            adj_design = [[1.0, trts[i]] + [av[i] for av in accepted_vecs] for i in range(len(valid_rows))]
            beta_adj, p_adj = _fit_ols_beta_p(adj_design, ys, target_idx=1)
        elif batch_sep_cols:
            adj_rank_deficient = True

    sig_lost = bool(p_unadj <= 0.05 and p_adj is not None and p_adj > 0.05)
    shrinkage_50 = bool(abs(beta_unadj) > 1e-12 and beta_adj is not None and (abs(beta_adj) / abs(beta_unadj)) <= 0.50)
    sign_flip = bool(beta_adj is not None and abs(beta_unadj) > 1e-12 and abs(beta_adj) > 1e-12 and (beta_unadj * beta_adj < 0.0))
    stratum_lost = bool(p_unadj <= 0.05 and stratum_info is not None and stratum_info["p_value"] > 0.05 and abs(stratum_info["beta"]) <= 0.5 * abs(beta_unadj))
    is_fragile = bool(sig_lost or shrinkage_50 or sign_flip or adj_rank_deficient or stratum_lost or bool(batch_sep_cols))

    if is_fragile:
        findings.append(
            {
                "rule": "CONFOUNDER_ATTENUATION_FRAGILITY",
                "severity": "HIGH",
                "detail": (
                    f"Outcome '{out_col}' fragile under confounder adjustment "
                    f"(unadj beta={beta_unadj:.4g}, p={p_unadj:.4g}; adj beta={beta_adj if beta_adj is not None else 'RANK_DEFICIENT'}, "
                    f"p={p_adj if p_adj is not None else 'NA'})"
                ),
            }
        )

    return {
        "status": "CONFOUNDER-FRAGILE" if is_fragile else "CONFOUNDER-ROBUST",
        "unit_table": unit_table.name,
        "group_col": grp_col,
        "control_level": ctrl_lbl,
        "treated_level": trt_lbl,
        "outcome_col": out_col,
        "confounder_cols": conf_list,
        "n_units": len(valid_rows),
        "batch_arm_separation": bool(batch_sep_cols),
        "batch_separation_cols": batch_sep_cols,
        "adjusted_rank_deficient": adj_rank_deficient,
        "unadjusted_beta": round(beta_unadj, 8),
        "unadjusted_p": round(p_unadj, 8),
        "adjusted_beta": round(beta_adj, 8) if beta_adj is not None else None,
        "adjusted_p": round(p_adj, 8) if p_adj is not None else None,
        "attenuation_pct": round((1.0 - abs(beta_adj) / abs(beta_unadj)) * 100.0, 2) if (beta_adj is not None and abs(beta_unadj) > 1e-12) else None,
        "sign_flip": sign_flip,
        "largest_unconfounded_stratum": stratum_info,
        "confounder_fragile": is_fragile,
        "findings": findings,
    }


def _parse_direction_sign(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    fv = _to_float(val)
    if fv is not None:
        if fv > 1e-12:
            return 1
        if fv < -1e-12:
            return -1
        return 0
    s = str(val).strip().lower()
    if s in {"+", "pos", "positive", "up", "higher", "enriched", "increase", "increased", "greater", ">0"}:
        return 1
    if s in {"-", "neg", "negative", "down", "lower", "depleted", "decrease", "decreased", "less", "<0"}:
        return -1
    return None


_SAP_UPGRADED_VERDICT_RE = re.compile(
    r"^(?:confirmed|confirmed_robust|supported|partially_supported|rescued|validated|pass|significant)$",
    re.IGNORECASE,
)
_SAP_CONFIRMED_STRICT_RE = re.compile(
    r"^(?:confirmed|confirmed_robust|validated|pass)$",
    re.IGNORECASE,
)
_SAP_REFUTED_RE = re.compile(
    r"(?:refuted|opposite|sign_mismatch|contradicted|reversed|failed_direction)",
    re.IGNORECASE,
)
_SAP_POST_HOC_TAG_RE = re.compile(
    r"(?:post[_ -]?hoc|exploratory|subgroup[_ -]?rescue|unregistered)",
    re.IGNORECASE,
)
_SINGLE_COHORT_METHOD_RE = re.compile(
    r"(?:single[_ -]?cohort|unpooled|k\s*=\s*1|n/a|na|none|direct)",
    re.IGNORECASE,
)
_STRAWMAN_MATCHING_CLAIM_RE = re.compile(
    r"(?:matching\s+removed|removed\s+by\s+matching|confounded|attenuated\s+by\s+matching|"
    r"signal\s+lost\s+after\s+matching|lost\s+after\s+matching|disappeared\s+after\s+matching|"
    r"abolished\s+by\s+matching|eliminated\s+by\s+matching|explained\s+by\s+confounding)",
    re.IGNORECASE,
)


def evaluate_sap_contract(
    sap_contract_path: Path,
    scorecard_table_path: Path,
) -> Dict[str, Any]:
    """Evaluate a pre-registered SAP contract JSON against a scorecard CSV/TSV."""
    findings: List[Dict[str, Any]] = []
    if not sap_contract_path.exists():
        findings.append(
            {
                "rule": "SAP_CONTRACT_MISSING",
                "severity": "CRITICAL",
                "detail": f"SAP contract file not found: {sap_contract_path}",
            }
        )
        return {"status": "REJECTED", "critical_count": 1, "high_count": 0, "rows_evaluated": 0, "findings": findings}
    if not scorecard_table_path.exists():
        findings.append(
            {
                "rule": "SCORECARD_TABLE_MISSING",
                "severity": "CRITICAL",
                "detail": f"Scorecard table not found: {scorecard_table_path}",
            }
        )
        return {"status": "REJECTED", "critical_count": 1, "high_count": 0, "rows_evaluated": 0, "findings": findings}

    try:
        sap_obj = json.loads(sap_contract_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        findings.append(
            {
                "rule": "INVALID_SAP_CONTRACT_JSON",
                "severity": "CRITICAL",
                "detail": f"Failed to parse SAP contract JSON: {exc}",
            }
        )
        return {"status": "REJECTED", "critical_count": 1, "high_count": 0, "rows_evaluated": 0, "findings": findings}

    if not isinstance(sap_obj, dict):
        findings.append(
            {
                "rule": "INVALID_SAP_CONTRACT_JSON",
                "severity": "CRITICAL",
                "detail": "SAP contract must be a JSON object",
            }
        )
        return {"status": "REJECTED", "critical_count": 1, "high_count": 0, "rows_evaluated": 0, "findings": findings}

    headers, rows = _read_table_rows(scorecard_table_path)
    if not rows:
        findings.append(
            {
                "rule": "EMPTY_SCORECARD_TABLE",
                "severity": "CRITICAL",
                "detail": f"Scorecard table '{scorecard_table_path.name}' contains zero rows",
            }
        )
        return {"status": "REJECTED", "critical_count": 1, "high_count": 0, "rows_evaluated": 0, "findings": findings}

    # Build expected direction map from SAP contract
    expected_dir_by_id: Dict[str, int] = {}
    default_expected_dir = _parse_direction_sign(sap_obj.get("expected_direction"))
    for list_key in ("hypotheses", "endpoints", "primary_strata", "rules", "biomarkers"):
        raw_items = sap_obj.get(list_key)
        if isinstance(raw_items, list):
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                ident = str(
                    item.get("id")
                    or item.get("hypothesis_id")
                    or item.get("endpoint")
                    or item.get("biomarker")
                    or item.get("name")
                    or item.get("stratum")
                    or ""
                ).strip()
                es = _parse_direction_sign(item.get("expected_direction") or item.get("direction") or item.get("expected_sign"))
                if ident and es in (-1, 1):
                    expected_dir_by_id[ident.lower()] = es
        elif isinstance(raw_items, dict):
            for k, v in raw_items.items():
                if isinstance(v, dict):
                    es = _parse_direction_sign(v.get("expected_direction") or v.get("direction") or v.get("expected_sign"))
                else:
                    es = _parse_direction_sign(v)
                if es in (-1, 1):
                    expected_dir_by_id[str(k).strip().lower()] = es

    col_low_map = {h.strip().lower(): h for h in headers}
    pooled_cols = [
        h for h in headers
        if h.strip().lower() in {
            "pooled_effect", "meta_effect", "pooled_p", "meta_p",
            "pooled_g", "meta_g", "pooled_hr", "pooled_or", "meta_beta", "pooled_beta",
        }
    ]
    k_col = next(
        (col_low_map[c] for c in ("k", "n_cohorts", "k_cohorts", "n_studies", "study_count") if c in col_low_map),
        None,
    )
    meta_method_col = next(
        (col_low_map[c] for c in ("meta_method", "pooling_method", "meta_model") if c in col_low_map),
        None,
    )

    k1_pooled_rows: List[int] = []
    k2_pooled_rows: List[int] = []
    k1_unlabeled_rows: List[int] = []
    k2_missing_method_rows: List[int] = []

    for r_idx, row in enumerate(rows, start=2):
        row_id = str(
            _get_ci_field(row, ("hypothesis_id", "endpoint", "biomarker", "signature", "stratum", "name", "id"))
            or f"row_{r_idx}"
        ).strip()
        final_verdict = str(
            _get_ci_field(row, ("final_verdict", "scorecard_verdict", "verdict", "decision", "status")) or ""
        ).strip()
        primary_status = str(
            _get_ci_field(row, ("primary_status", "primary_verdict", "sap_primary_verdict", "primary_result")) or ""
        ).strip()
        row_exp_dir = _parse_direction_sign(
            _get_ci_field(row, ("expected_direction", "sap_expected_direction", "expected_sign"))
        )
        if row_exp_dir is None:
            row_exp_dir = expected_dir_by_id.get(row_id.lower(), default_expected_dir)

        obs_primary_sign = _parse_direction_sign(
            _get_ci_field(
                row,
                (
                    "primary_effect", "primary_beta", "primary_g", "primary_r",
                    "primary_direction", "observed_direction", "pooled_effect", "meta_effect", "effect",
                ),
            )
        )

        # Rule 1: SAP_OPPOSITE_SIGN_RESCUED
        is_opposite = (
            bool(_SAP_REFUTED_RE.search(primary_status))
            or (row_exp_dir in (-1, 1) and obs_primary_sign in (-1, 1) and (row_exp_dir * obs_primary_sign < 0))
        )
        if is_opposite and _SAP_UPGRADED_VERDICT_RE.match(final_verdict):
            findings.append(
                {
                    "rule": "SAP_OPPOSITE_SIGN_RESCUED",
                    "severity": "CRITICAL",
                    "file": scorecard_table_path.name,
                    "line": r_idx,
                    "row_id": row_id,
                    "detail": (
                        f"Row '{row_id}' has opposite-sign/REFUTED primary result "
                        f"(primary_status='{primary_status or 'OPPOSITE'}') yet final verdict is '{final_verdict}'"
                    ),
                }
            )

        # Rule 2: SAP_POST_HOC_CONFIRMED_FORBIDDEN
        tag_vals = " ".join(
            str(_get_ci_field(row, (k,)) or "")
            for k in ("analysis_type", "analysis_tier", "sap_tier", "tier", "origin", "provenance", "tag", "category", "stratum_role", "notes")
        )
        is_post_hoc_flag = str(_get_ci_field(row, ("is_post_hoc", "post_hoc")) or "").strip().lower() in {"1", "true", "yes"}
        if (is_post_hoc_flag or _SAP_POST_HOC_TAG_RE.search(tag_vals)) and _SAP_CONFIRMED_STRICT_RE.match(final_verdict):
            findings.append(
                {
                    "rule": "SAP_POST_HOC_CONFIRMED_FORBIDDEN",
                    "severity": "CRITICAL",
                    "file": scorecard_table_path.name,
                    "line": r_idx,
                    "row_id": row_id,
                    "detail": (
                        f"Post-hoc/exploratory/subgroup-rescue row '{row_id}' cannot receive "
                        f"confirmatory verdict '{final_verdict}'"
                    ),
                }
            )

        # Rule 3 & 4 tracking: MIXED_K1_IN_POOLED_COLUMN & MISSING_META_METHOD_DECLARATION
        has_pooled_val = any(_to_float(row.get(pc)) is not None for pc in pooled_cols)
        if has_pooled_val:
            k_val = _to_float(row.get(k_col)) if k_col else None
            mm_val = str(row.get(meta_method_col) or "").strip() if meta_method_col else ""
            if k_val is not None:
                if abs(k_val - 1.0) <= 1e-9:
                    k1_pooled_rows.append(r_idx)
                    if not (mm_val and _SINGLE_COHORT_METHOD_RE.search(mm_val)):
                        k1_unlabeled_rows.append(r_idx)
                elif k_val >= 2.0:
                    k2_pooled_rows.append(r_idx)
                    if not mm_val:
                        k2_missing_method_rows.append(r_idx)
                    elif k_val <= 3.0 and not re.search(
                        r"(?i)(?:knha|hksj|hartung|knapp|hakn|\bhk\b|t[_ -]?dist|profile_likelihood)",
                        mm_val,
                    ):
                        findings.append(
                            {
                                "rule": "META_K_LE3_WALD_WITHOUT_KNHA",
                                "severity": "CRITICAL",
                                "file": scorecard_table_path.name,
                                "line": r_idx,
                                "row_id": row_id,
                                "detail": (
                                    f"Meta-analysis row '{row_id}' with K={int(k_val)} <= 3 uses anti-conservative "
                                    f"Wald inference ('{mm_val}') without Knapp-Hartung (test='knha'/HKSJ)."
                                ),
                            }
                        )
            elif not mm_val:
                k2_missing_method_rows.append(r_idx)

    if k1_unlabeled_rows and k2_pooled_rows:
        findings.append(
            {
                "rule": "MIXED_K1_IN_POOLED_COLUMN",
                "severity": "CRITICAL",
                "file": scorecard_table_path.name,
                "line": k1_unlabeled_rows[0],
                "detail": (
                    f"Pooled/meta column(s) {pooled_cols} mix {len(k1_unlabeled_rows)} single-cohort (k=1) row(s) "
                    f"with {len(k2_pooled_rows)} multi-cohort (k>=2) row(s) without separate column or explicit Meta_Method labeling"
                ),
            }
        )

    if k2_missing_method_rows:
        findings.append(
            {
                "rule": "MISSING_META_METHOD_DECLARATION",
                "severity": "HIGH",
                "file": scorecard_table_path.name,
                "line": k2_missing_method_rows[0],
                "detail": (
                    f"{len(k2_missing_method_rows)} pooled/meta row(s) lack a Meta_Method declaration "
                    f"(e.g., DerSimonian-Laird, REML, Fixed-Effect IVW)"
                ),
            }
        )

    crit = sum(1 for f in findings if f["severity"] == "CRITICAL")
    high = sum(1 for f in findings if f["severity"] == "HIGH")
    return {
        "status": "SAP-VERIFIED" if (crit == 0 and high == 0) else "REJECTED",
        "critical_count": crit,
        "high_count": high,
        "rows_evaluated": len(rows),
        "findings": findings,
    }


def verify_replication_baseline_parity(replication_table_path: Path) -> Dict[str, Any]:
    """Detect strawman replication matching tables claiming matching removed a zero-baseline signal."""
    findings: List[Dict[str, Any]] = []
    if not replication_table_path.exists():
        findings.append(
            {
                "rule": "REPLICATION_TABLE_MISSING",
                "severity": "CRITICAL",
                "detail": f"Replication table not found: {replication_table_path}",
            }
        )
        return {"status": "REJECTED", "critical_count": 1, "rows_evaluated": 0, "findings": findings}

    headers, rows = _read_table_rows(replication_table_path)
    if not rows:
        findings.append(
            {
                "rule": "EMPTY_REPLICATION_TABLE",
                "severity": "CRITICAL",
                "detail": f"Replication table '{replication_table_path.name}' contains zero rows",
            }
        )
        return {"status": "REJECTED", "critical_count": 1, "rows_evaluated": 0, "findings": findings}

    base_count_candidates = (
        "unmatched_n_pos",
        "baseline_n_pos",
        "unmatched_events",
        "unmatched_sig",
        "pre_match_n_pos",
        "pre_matching_events",
        "n_pos_unmatched",
        "baseline_events",
    )
    claim_text_candidates = (
        "conclusion",
        "interpretation",
        "status",
        "verdict",
        "summary",
        "finding",
        "notes",
    )

    for r_idx, row in enumerate(rows, start=2):
        base_n = _to_float(_get_ci_field(row, base_count_candidates))
        if base_n is None or abs(base_n) > 1e-12:
            continue
        claim_blob = " ".join(str(_get_ci_field(row, (c,)) or "") for c in claim_text_candidates)
        if _STRAWMAN_MATCHING_CLAIM_RE.search(claim_blob):
            row_lbl = str(_get_ci_field(row, ("cohort", "endpoint", "biomarker", "signature", "stratum", "id")) or f"row_{r_idx}").strip()
            findings.append(
                {
                    "rule": "STRAWMAN_ZERO_BASELINE_REPLICATION",
                    "severity": "CRITICAL",
                    "file": replication_table_path.name,
                    "line": r_idx,
                    "row_id": row_lbl,
                    "detail": (
                        f"Row '{row_lbl}' has 0 positive baseline/unmatched events ({int(round(base_n))}) "
                        f"yet claims matching removed/confounded the signal ('{claim_blob.strip()[:120]}')"
                    ),
                }
            )

    crit = sum(1 for f in findings if f["severity"] == "CRITICAL")
    return {
        "status": "REPLICATION-PARITY-CLEAN" if crit == 0 else "REJECTED",
        "critical_count": crit,
        "rows_evaluated": len(rows),
        "findings": findings,
    }
