#!/usr/bin/env python3
"""
gewu_cli.py — Zero-Dependency Constitutional Kernel for Gewu (格物) Empirical Research OS.

100% Python 3.9+ standard library implementation with zero external dependencies.
Unifies Day-0 governance, SHA-256 foundation freezing, shadow-directory diff
gating, bounded exploratory sandbox rollback, AST/table/verdict forensics,
read-only Zotero & Crossref/EuropePMC retraction checks, deterministic
{{CLAIM:ID}} verification, and pre-release privacy auditing.
"""
from __future__ import annotations

import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request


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


PACKAGE_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_DIR = PACKAGE_ROOT / "resources"
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bio_oracles  # noqa: E402
import design_probe  # noqa: E402
import evidence_pack  # noqa: E402
import forensics_ext  # noqa: E402
import r_forensics  # noqa: E402
import recompute_oracle  # noqa: E402
import semantic_lineage  # noqa: E402
import world_model  # noqa: E402

BANNED_HYPE_PATTERNS = [
    r"\bpioneered\b",
    r"\bnewly invented algorithm\b",
    r"\bself-developed algorithm\b",
    r"\bour novel proprietary algorithm\b",
    r"\bparadigm-shifting breakthrough\b",
    r"首创",
    r"自研新算法",
    r"自研算法",
    r"独创算法",
    r"自主研发算法",
]

BANNED_LENIENCY_WEASEL_PATTERNS = [
    r"\bmarginal(?:ly)? significan\w*\b",
    r"\bborderline significan\w*\b",
    r"\bapproached significance\b",
    r"\btended to (?:predict|improve|correlate|associate)\b",
    r"\bpromising trend\b",
    r"边缘显著",
    r"呈显著趋势",
    r"虽未达统计学显著",
    r"接近显著",
]

EXPERIMENTAL_GROUP_KEYS = {
    "control",
    "ctrl",
    "vehicle",
    "placebo",
    "sham",
    "baseline",
    "treatment",
    "treated",
    "intervention",
    "ours",
    "proposed",
    "model_a",
    "model_b",
    "arm_a",
    "arm_b",
}

STAT_TEST_NAMES = {
    "ttest_ind",
    "ttest_rel",
    "ttest_1samp",
    "mannwhitneyu",
    "wilcoxon",
    "kruskal",
    "f_oneway",
    "fisher_exact",
    "chi2_contingency",
    "pearsonr",
    "spearmanr",
    "mixedlm",
    "ols",
    "glm",
    "wilcox.test",
    "t.test",
    "fisher.test",
    "chisq.test",
    "cor.test",
    "lmer",
    "DESeq",
}

RANDOM_SIM_CALLS = {
    "normal",
    "uniform",
    "rand",
    "randn",
    "poisson",
    "binomial",
    "exponential",
    "beta",
    "gauss",
    "randint",
}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        v = float(val)
        return None if (math.isnan(v) or math.isinf(v)) else v
    s = str(val).replace(",", "").strip()
    if not s or s.lower() in {"na", "nan", "null", "none", "inf", "-inf"}:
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
    fieldnames = list(reader.fieldnames or [])
    rows = list(reader)
    return fieldnames, rows


def _write_json_out(data: Any, output_path: Optional[str]) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)


def _coerce_cell(raw: str) -> Any:
    num = _to_float(raw)
    if num is not None:
        s = str(raw).strip()
        if len(s) > 1 and s[0] == "0" and s[1].isdigit():
            return s
        return num
    return raw


def _eval_ast_node(node: ast.AST, row: Dict[str, str]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, row)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id == "True":
            return True
        if node.id == "False":
            return False
        if node.id not in row:
            raise KeyError(f"Column '{node.id}' missing in table headers {list(row.keys())}")
        return row[node.id]
    if isinstance(node, ast.UnaryOp):
        val = _eval_ast_node(node.operand, row)
        if isinstance(node.op, ast.Not):
            return not bool(val)
        if isinstance(node.op, ast.USub):
            return -float(val)
        if isinstance(node.op, ast.UAdd):
            return +float(val)
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(bool(_eval_ast_node(v, row)) for v in node.values)
        if isinstance(node.op, ast.Or):
            return any(bool(_eval_ast_node(v, row)) for v in node.values)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [_eval_ast_node(e, row) for e in node.elts]
    if isinstance(node, ast.Compare):
        left = _eval_ast_node(node.left, row)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval_ast_node(comp, row)
            if isinstance(op, (ast.Eq, ast.NotEq)):
                l_val = _coerce_cell(str(left)) if isinstance(left, str) else left
                r_val = _coerce_cell(str(right)) if isinstance(right, str) else right
                ok = (l_val == r_val) if isinstance(op, ast.Eq) else (l_val != r_val)
            elif isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                lf, rf = _to_float(left), _to_float(right)
                if lf is None or rf is None:
                    ok = False
                elif isinstance(op, ast.Lt):
                    ok = lf < rf
                elif isinstance(op, ast.LtE):
                    ok = lf <= rf
                elif isinstance(op, ast.Gt):
                    ok = lf > rf
                else:
                    ok = lf >= rf
            elif isinstance(op, ast.In):
                ok = left in right
            elif isinstance(op, ast.NotIn):
                ok = left not in right
            else:
                raise ValueError(f"Unsupported filter operator: {type(op).__name__}")
            if not ok:
                return False
            left = right
        return True
    raise ValueError(f"Unsupported AST filter expression: {type(node).__name__}")


def _filter_rows(rows: List[Dict[str, str]], expr: str) -> List[Dict[str, str]]:
    clean = expr.strip()
    if not clean or clean in {"*", "ALL", "True"}:
        return rows
    tree = ast.parse(clean, mode="eval")
    return [row for row in rows if bool(_eval_ast_node(tree, row))]


# ---------------------------------------------------------------------------
# 1. init
# ---------------------------------------------------------------------------
def cmd_init(args: argparse.Namespace) -> int:
    proj = Path(args.project_dir).resolve()
    gov_dir = proj / "00_governance"
    exp_dir = proj / "exploratory"
    res_dir = proj / "results"
    shd_dir = proj / "results_shadow"
    for d in (gov_dir, exp_dir, res_dir, shd_dir):
        d.mkdir(parents=True, exist_ok=True)

    now_iso = _utc_now_iso()
    today = now_iso[:10]
    subs = {
        "{{PROJECT_NAME}}": args.project_name,
        "{{DOMAIN}}": args.domain,
        "{{UNIT_OF_INFERENCE}}": args.unit_of_inference,
        "{{TIMESTAMP}}": now_iso,
        "{{DATE}}": today,
    }

    created: List[str] = []
    skipped: List[str] = []
    for tmpl in sorted(RESOURCES_DIR.glob("*.tmpl")):
        out_name = tmpl.name[:-5]
        out_path = gov_dir / out_name
        if out_path.exists() and not args.force:
            skipped.append(str(out_path))
            continue
        text = tmpl.read_text(encoding="utf-8")
        for key, val in subs.items():
            text = text.replace(key, val)
        out_path.write_text(text, encoding="utf-8")
        created.append(str(out_path))

    quarantine_readme = exp_dir / "README_QUARANTINE.md"
    if not quarantine_readme.exists() or args.force:
        quarantine_readme.write_text(
            "# Track B Exploratory Sandbox Quarantine\n\n"
            "Files in this directory are governed by `gewu_cli.py sandbox-step`.\n"
            "Metrics generated here cannot enter `00_governance/CLAIMS_LEDGER.tsv`\n"
            "until promoted into Track A (`results/`) and verified on held-out units.\n",
            encoding="utf-8",
        )
        created.append(str(quarantine_readme))

    _write_json_out(
        {
            "status": "INITIALIZED",
            "project_dir": str(proj),
            "created": created,
            "skipped": skipped,
        },
        args.output,
    )
    return 0


# ---------------------------------------------------------------------------
# 2. freeze
# ---------------------------------------------------------------------------
def _expand_paths(paths: Sequence[str], root: Path) -> List[Tuple[str, Path]]:
    items: List[Tuple[str, Path]] = []
    seen = set()
    for raw in paths:
        p = Path(raw)
        if not p.is_absolute():
            p = (root / p).resolve()
        else:
            p = p.resolve()
        if not p.exists():
            raise FileNotFoundError(f"Freeze target does not exist: {p}")
        candidates = [p] if p.is_file() else sorted(
            f for f in p.rglob("*")
            if f.is_file()
            and "__pycache__" not in f.parts
            and ".DS_Store" != f.name
        )
        for f in candidates:
            if f in seen:
                continue
            seen.add(f)
            try:
                rel = f.relative_to(root.resolve()).as_posix()
            except ValueError:
                rel = str(f)
            items.append((rel, f))
    items.sort(key=lambda pair: pair[0])
    return items


_P11_AUDIT_SKIP_DIR_NAMES: Set[str] = {
    ".git",
    "__pycache__",
    ".venv",
    ".snapshots",
    "tests",
    "verdicts",
    "verdicts_drafts",
    "node_modules",
    "dist",
    "build",
}
_P11_AUDIT_SKIP_DIR_RE = re.compile(
    r"^(?:\d+_.*_ro|02_literature.*|03_cpos_infra|.*archive.*|.*_bak$|.*_old$|SUPERSEDED_ARCHIVED.*)$",
    re.IGNORECASE,
)
_ARCHIVED_DIR_RE = re.compile(
    r"^(?:99_archive_superseded|99_archive(?:_.*)?|archive_.*|SUPERSEDED_ARCHIVED.*)$",
    re.IGNORECASE,
)
_P11_FREEZE_SKIP_DIR_RE = re.compile(
    r"^(?:.*archive.*|.*bak.*|.*old.*|inputs.*|SUPERSEDED_ARCHIVED.*)$",
    re.IGNORECASE,
)
_UNAUTHORIZED_KERNEL_DIR_NAMES: Set[str] = {
    ".gewu_kernel",
    ".danqing_kernel",
    ".wenshu_kernel",
    ".triad_kernels",
}
_UNAUTHORIZED_KERNEL_DIR_RE = re.compile(r"^\..*kernel.*$", re.IGNORECASE)
_KERNEL_CORE_FILES: Set[str] = {
    "gewu_cli.py",
    "evidence_pack.py",
    "danqing_cli.py",
    "visual_hygiene.py",
    "wenshu_cli.py",
    "triad_verify.py",
}
_KERNEL_CORE_SUBDIRS: Set[str] = {"danqing", "wenshu", "gewu"}
_KERNEL_CORE_PY_RE = re.compile(r"^(?:gewu|danqing|wenshu)(?:_[a-z0-9_]+)?\.py$", re.IGNORECASE)


def _dir_contains_kernel_core_files(dir_path: Path) -> bool:
    """Return True if dir_path contains copied Gewu/Danqing/Wenshu core files."""
    for _, subdirs, filenames in os.walk(str(dir_path)):
        subdirs[:] = [d for d in subdirs if d not in {".git", "__pycache__", ".venv", "node_modules"}]
        for dn in subdirs:
            if dn.lower() in _KERNEL_CORE_SUBDIRS:
                return True
        for fn in filenames:
            fn_low = fn.lower()
            if fn_low in _KERNEL_CORE_FILES or _KERNEL_CORE_PY_RE.match(fn_low):
                return True
    return False


def _detect_unauthorized_embedded_kernels(scan_root: Path) -> List[Path]:
    """Detect unauthorized embedded triad governance kernel copies under scan_root."""
    root_res = scan_root.resolve()
    if not root_res.is_dir():
        return []
    found: List[Path] = []
    skip_walk = {".git", "__pycache__", ".venv", ".snapshots", "node_modules"}
    for cur_dir_s, dirnames, _ in os.walk(str(root_res)):
        cur_dir = Path(cur_dir_s).resolve()
        kept: List[str] = []
        for dn in sorted(dirnames):
            if dn in skip_walk:
                continue
            sub_p = (cur_dir / dn).resolve()
            dn_low = dn.lower()
            if dn_low in _UNAUTHORIZED_KERNEL_DIR_NAMES:
                found.append(sub_p)
                continue
            if _UNAUTHORIZED_KERNEL_DIR_RE.match(dn) and _dir_contains_kernel_core_files(sub_p):
                found.append(sub_p)
                continue
            kept.append(dn)
        dirnames[:] = kept
    return sorted(set(found))


def _load_traceability_manifest_paths(root: Path) -> Tuple[Set[str], Set[Path], Set[Path]]:
    """Parse 00_governance/CODE_TO_SLIDE_TRACEABILITY_MANIFEST.tsv for superseded vs active script paths."""
    root_res = root.resolve()
    superseded_rels: Set[str] = set()
    superseded_paths: Set[Path] = set()
    active_scripts: Set[Path] = set()
    tm_path = root_res / "00_governance" / "CODE_TO_SLIDE_TRACEABILITY_MANIFEST.tsv"
    if not tm_path.is_file():
        return superseded_rels, superseded_paths, active_scripts
    try:
        cols, rows = _read_table_rows(tm_path)
    except (OSError, ValueError):
        return superseded_rels, superseded_paths, active_scripts

    path_cols = [
        c for c in cols
        if any(k in c.lower() for k in ("path", "script", "file", "code", "dir", "source"))
    ]
    for row in rows:
        vals = [str(v or "").strip() for v in row.values()]
        joined_upper = " ".join(vals).upper()
        is_superseded = "SUPERSEDED_ARCHIVED" in joined_upper
        is_inactive = is_superseded or any(tok in joined_upper for tok in ("ARCHIVED", "DEPRECATED", "SUPERSEDED"))
        is_explicit_active = ("VERIFIED_ON_DISK" in joined_upper) or bool(re.search(r"\bACTIVE\b", joined_upper))

        candidates: List[str] = []
        for c in path_cols:
            raw_v = str(row.get(c) or "").strip()
            if raw_v:
                candidates.append(raw_v)
        for v in vals:
            if v and v not in candidates and ("/" in v or v.endswith((".py", ".R", ".r"))):
                candidates.append(v)

        for raw_cand in candidates:
            for part in re.split(r"[;,|]", raw_cand):
                tok = part.strip().strip("`'\"").lstrip("./")
                if not tok or " " in tok:
                    continue
                if tok.startswith(("http://", "https://")):
                    continue
                p_obj = Path(tok)
                if not p_obj.is_absolute():
                    p_res = (root_res / p_obj).resolve()
                else:
                    p_res = p_obj.resolve()
                if is_superseded:
                    superseded_rels.add(tok.rstrip("/"))
                    superseded_paths.add(p_res)
                elif (is_explicit_active or not is_inactive) and p_res.is_file() and p_res.suffix in {".py", ".R", ".r"}:
                    try:
                        p_res.relative_to(root_res)
                        active_scripts.add(p_res)
                    except ValueError:
                        pass
    return superseded_rels, superseded_paths, active_scripts


def _is_superseded_path(p: Path, root_res: Path, superseded_rels: Set[str], superseded_paths: Set[Path]) -> bool:
    rp = p.resolve()
    if rp in superseded_paths:
        return True
    try:
        rel = rp.relative_to(root_res).as_posix().rstrip("/")
    except ValueError:
        return False
    if rel in superseded_rels:
        return True
    cur = rp.parent
    while cur != root_res and root_res in cur.parents:
        if cur in superseded_paths:
            return True
        try:
            crel = cur.relative_to(root_res).as_posix().rstrip("/")
        except ValueError:
            break
        if crel in superseded_rels:
            return True
        cur = cur.parent
    return False


def _discover_active_code_files(proj_root: Path) -> List[Path]:
    """Recursively discover all active .py/.R/.r scripts under proj_root, skipping archived/non-active dirs."""
    root_res = proj_root.resolve()
    superseded_rels, superseded_paths, _ = _load_traceability_manifest_paths(root_res)
    found: List[Path] = []
    for cur_dir_s, dirnames, filenames in os.walk(str(root_res)):
        cur_dir = Path(cur_dir_s).resolve()
        if cur_dir != root_res:
            if (cur_dir / ".SUPERSEDED_ARCHIVED").exists() or _is_superseded_path(cur_dir, root_res, superseded_rels, superseded_paths):
                dirnames[:] = []
                continue
        kept_dirs: List[str] = []
        for dn in sorted(dirnames):
            if dn in _P11_AUDIT_SKIP_DIR_NAMES or _P11_AUDIT_SKIP_DIR_RE.match(dn):
                continue
            sub_p = (cur_dir / dn).resolve()
            if (sub_p / ".SUPERSEDED_ARCHIVED").exists() or _is_superseded_path(sub_p, root_res, superseded_rels, superseded_paths):
                continue
            kept_dirs.append(dn)
        dirnames[:] = kept_dirs
        for fn in sorted(filenames):
            fp = (cur_dir / fn).resolve()
            if fp.suffix not in {".py", ".R", ".r"}:
                continue
            if _is_superseded_path(fp, root_res, superseded_rels, superseded_paths):
                continue
            found.append(fp)
    return sorted(set(found))


def _discover_active_pipeline_scripts(root: Path) -> List[Path]:
    """Discover active pipeline/ scripts and active traceability-manifest scripts under root."""
    root_res = root.resolve()
    superseded_rels, superseded_paths, manifest_active = _load_traceability_manifest_paths(root_res)
    scripts: Set[Path] = set()
    for mp in manifest_active:
        if not _is_superseded_path(mp, root_res, superseded_rels, superseded_paths):
            scripts.add(mp)

    for cur_dir_s, dirnames, filenames in os.walk(str(root_res)):
        cur_dir = Path(cur_dir_s).resolve()
        if cur_dir != root_res:
            if (cur_dir / ".SUPERSEDED_ARCHIVED").exists() or _is_superseded_path(cur_dir, root_res, superseded_rels, superseded_paths):
                dirnames[:] = []
                continue
        kept_dirs: List[str] = []
        for dn in sorted(dirnames):
            if dn in _P11_AUDIT_SKIP_DIR_NAMES or _P11_FREEZE_SKIP_DIR_RE.match(dn):
                continue
            sub_p = (cur_dir / dn).resolve()
            if (sub_p / ".SUPERSEDED_ARCHIVED").exists() or _is_superseded_path(sub_p, root_res, superseded_rels, superseded_paths):
                continue
            kept_dirs.append(dn)
        dirnames[:] = kept_dirs
        try:
            rel_parts = cur_dir.relative_to(root_res).parts
        except ValueError:
            rel_parts = ()
        if "pipeline" in rel_parts:
            for fn in sorted(filenames):
                fp = (cur_dir / fn).resolve()
                if fp.suffix not in {".py", ".R", ".r"}:
                    continue
                if _is_superseded_path(fp, root_res, superseded_rels, superseded_paths):
                    continue
                scripts.add(fp)
    return sorted(scripts)


def _is_raw_readonly_rel(rel: str) -> bool:
    """Return True only when normalized relative path resides strictly under a 00_raw_readonly/ directory."""
    norm = rel.replace("\\", "/").lstrip("./")
    parts = [p for p in norm.split("/") if p and p != "."]
    if ".." in parts or len(parts) < 2:
        return False
    return "00_raw_readonly" in parts[:-1]


def _resolve_worker_count(
    serial: bool,
    workers: int,
    item_count: int,
    *,
    cap: int = 8,
    min_items: int = 3,
) -> int:
    """Resolve deterministic worker count; auto-serial below min_items or when --serial."""
    if serial or item_count < min_items:
        return 1
    if workers > 0:
        return min(item_count, max(1, workers))
    return min(item_count, min(cap, os.cpu_count() or 4))


def _verify_freeze_manifest(
    manifest_path: Path,
    root: Path,
    *,
    remote_raw_attestation: Optional[Path] = None,
    serial: bool = False,
    workers: int = 0,
) -> Dict[str, Any]:
    root_res = root.resolve()
    local_manifest_sha = _sha256_file(manifest_path)
    _, rows = _read_table_rows(manifest_path)
    mismatches: List[Dict[str, Any]] = []
    missing: List[str] = []
    frozen_rels: Set[str] = set()
    frozen_paths: Set[Path] = set()
    verified = 0

    def _check_manifest_row(row: Dict[str, Any]) -> Tuple[str, Path, bool, Optional[Dict[str, Any]]]:
        rel = row.get("rel_path", "").strip()
        exp_sha = row.get("sha256", "").strip()
        exp_bytes = int(row.get("bytes", "-1"))
        target = Path(rel)
        if not target.is_absolute():
            target = (root_res / target).resolve()
        else:
            target = target.resolve()
        if not target.exists():
            return rel, target, False, None
        obs_bytes = target.stat().st_size
        obs_sha = _sha256_file(target)
        if obs_bytes != exp_bytes or obs_sha != exp_sha:
            return rel, target, True, {
                "rel_path": rel,
                "expected_sha256": exp_sha,
                "observed_sha256": obs_sha,
                "expected_bytes": exp_bytes,
                "observed_bytes": obs_bytes,
            }
        return rel, target, True, None

    nw_frz = _resolve_worker_count(serial, workers, len(rows), cap=8, min_items=4)
    if nw_frz > 1:
        with ThreadPoolExecutor(max_workers=nw_frz) as ex_frz:
            row_checks = list(ex_frz.map(_check_manifest_row, rows))
    else:
        row_checks = [_check_manifest_row(r) for r in rows]

    for rel, target, exists_flag, mismatch_obj in row_checks:
        if rel:
            frozen_rels.add(rel.lstrip("./"))
            frozen_paths.add(target)
        if not exists_flag:
            missing.append(rel)
            continue
        if mismatch_obj is not None:
            mismatches.append(mismatch_obj)
        else:
            verified += 1

    remote_attested_raw_files: List[str] = []
    attestation_findings: List[Dict[str, Any]] = []
    attestation_invalid = False
    if remote_raw_attestation is not None:
        att_p = remote_raw_attestation.resolve()
        att_obj: Any = None
        att_reasons: List[str] = []
        if not att_p.is_file():
            att_reasons.append(f"attestation file missing: {att_p.name}")
        else:
            try:
                att_obj = json.loads(att_p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                att_reasons.append(f"invalid JSON in attestation '{att_p.name}': {exc}")
        if not att_reasons:
            if not isinstance(att_obj, dict):
                att_reasons.append("attestation payload must be a JSON object")
            else:
                att_sha = str(att_obj.get("manifest_sha256") or "").strip().lower()
                if att_sha != local_manifest_sha.lower():
                    att_reasons.append("manifest_sha256 mismatch against local FROZEN_MANIFEST.tsv")
                if not (isinstance(att_obj.get("missing"), list) and len(att_obj["missing"]) == 0):
                    att_reasons.append("remote attestation reports non-empty or invalid 'missing' list")
                if not (isinstance(att_obj.get("mismatches"), list) and len(att_obj["mismatches"]) == 0):
                    att_reasons.append("remote attestation reports non-empty or invalid 'mismatches' list")
                att_status = str(att_obj.get("status") or "").strip().upper()
                if att_status not in {"PROVENANCE-INTACT", "PROVENANCE-INCOMPLETE"}:
                    att_reasons.append(f"remote attestation status '{att_status or 'MISSING'}' is not accepted")
        if att_reasons:
            attestation_invalid = True
            attestation_findings.append(
                {
                    "rule": "INVALID_REMOTE_RAW_ATTESTATION",
                    "severity": "CRITICAL",
                    "rel_path": att_p.name,
                    "detail": "Remote raw attestation rejected: " + "; ".join(att_reasons),
                }
            )
        else:
            remaining_missing: List[str] = []
            for rel_m in missing:
                if _is_raw_readonly_rel(rel_m):
                    remote_attested_raw_files.append(rel_m)
                    verified += 1
                else:
                    remaining_missing.append(rel_m)
            missing = remaining_missing

    unfrozen_active_scripts: List[str] = []
    for sp in _discover_active_pipeline_scripts(root_res):
        try:
            rel_sp = sp.relative_to(root_res).as_posix()
        except ValueError:
            rel_sp = str(sp)
        if rel_sp not in frozen_rels and sp.resolve() not in frozen_paths:
            unfrozen_active_scripts.append(rel_sp)
    unfrozen_active_scripts = sorted(set(unfrozen_active_scripts))

    parity_defects = evidence_pack.audit_parity_tables(root_res, manifest_path=manifest_path, sha256_file_fn=_sha256_file)
    findings: List[Dict[str, Any]] = list(attestation_findings) + list(parity_defects) + [
        {
            "rule": "UNFROZEN_ACTIVE_PIPELINE_SCRIPT",
            "severity": "CRITICAL",
            "rel_path": rel_sp,
            "detail": f"Active pipeline script '{rel_sp}' is absent from {manifest_path.name}",
        }
        for rel_sp in unfrozen_active_scripts
    ]

    entries_intact = (
        not attestation_invalid
        and len(missing) == 0
        and len(mismatches) == 0
        and len(parity_defects) == 0
        and verified == len(rows)
    )
    if not entries_intact:
        status = "PROVENANCE-BROKEN"
    elif unfrozen_active_scripts:
        status = "PROVENANCE-INCOMPLETE"
    else:
        status = "PROVENANCE-INTACT"
    return {
        "status": status,
        "manifest": str(manifest_path),
        "manifest_sha256": local_manifest_sha,
        "total_entries": len(rows),
        "verified": verified,
        "missing": missing,
        "mismatches": mismatches,
        "remote_attested_raw_files": remote_attested_raw_files,
        "unfrozen_active_scripts": unfrozen_active_scripts,
        "findings": findings,
    }


def cmd_freeze(args: argparse.Namespace) -> int:
    wf_mode = str(getattr(args, "workflow_mode", "freeze") or "freeze").strip().lower()
    if wf_mode == "exploration":
        report = {
            "status": "PROVENANCE-BLOCKED",
            "rule": "EXPLORATION_UNSEALED_CANNOT_SEAL",
            "workflow_mode": "EXPLORATION_UNSEALED",
            "seal_eligible": False,
            "detail": "freeze is forbidden under --workflow-mode exploration; switch to --workflow-mode freeze before sealing.",
        }
        _write_json_out(report, args.output)
        return 1
    manifest = Path(args.manifest).resolve()
    root = Path(args.root).resolve() if args.root else manifest.parent.parent.resolve()
    serial = bool(getattr(args, "serial", False))
    workers = int(getattr(args, "workers", 0) or 0)

    if args.mode == "create":
        if not args.paths:
            raise ValueError("--paths is required when --mode create")
        targets = _expand_paths(args.paths, root)
        manifest.parent.mkdir(parents=True, exist_ok=True)
        now_iso = _utc_now_iso()

        def _hash_target(item: Tuple[str, Path]) -> Tuple[str, int, str]:
            rel_s, f_p = item
            return rel_s, f_p.stat().st_size, _sha256_file(f_p)

        nw_c = _resolve_worker_count(serial, workers, len(targets), cap=8, min_items=4)
        if nw_c > 1:
            with ThreadPoolExecutor(max_workers=nw_c) as ex_c:
                hashed = list(ex_c.map(_hash_target, targets))
        else:
            hashed = [_hash_target(it) for it in targets]

        with open(manifest, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, delimiter="\t")
            writer.writerow(["rel_path", "bytes", "sha256", "frozen_at"])
            for rel, fsize, fsha in hashed:
                writer.writerow([rel, fsize, fsha, now_iso])
        report = {
            "status": "FROZEN",
            "manifest": str(manifest),
            "root": str(root),
            "file_count": len(targets),
        }
        _write_json_out(report, args.output)
        return 0

    if not manifest.exists():
        report = {"status": "PROVENANCE-MISSING", "manifest": str(manifest)}
        _write_json_out(report, args.output)
        return 1

    att_arg = getattr(args, "remote_raw_attestation", None)
    att_path = Path(att_arg).resolve() if att_arg else None
    report = _verify_freeze_manifest(
        manifest,
        root,
        remote_raw_attestation=att_path,
        serial=serial,
        workers=workers,
    )
    _write_json_out(report, args.output)
    return 0 if report["status"] == "PROVENANCE-INTACT" else 1


# ---------------------------------------------------------------------------
# 3. status
# ---------------------------------------------------------------------------
def cmd_status(args: argparse.Namespace) -> int:
    proj = Path(args.project_dir).resolve()
    gov = proj / "00_governance"
    day0_p = gov / "DAY0_CONTRACT.md"
    dec_p = gov / "DECISIONS.md"
    tour_p = gov / "HYPOTHESIS_TOURNAMENT.tsv"
    wp_p = gov / "WORK_PACKAGES.tsv"
    wiki_p = gov / "RESEARCH_WIKI.md"
    freeze_p = gov / "FROZEN_MANIFEST.tsv"

    day0_missing_slots = 0
    if day0_p.exists():
        day0_missing_slots = len(re.findall(r"\[REQUIRED:", day0_p.read_text(encoding="utf-8")))
    day0_ready = day0_p.exists() and (day0_missing_slots == 0)

    locked_decisions = 0
    if dec_p.exists():
        locked_decisions = len(re.findall(r"\|\s*`?LOCKED`?\s*\|", dec_p.read_text(encoding="utf-8")))

    tournament_summary: Dict[str, int] = {}
    if tour_p.exists():
        _, t_rows = _read_table_rows(tour_p)
        for row in t_rows:
            st = row.get("status", "UNKNOWN").strip() or "UNKNOWN"
            tournament_summary[st] = tournament_summary.get(st, 0) + 1

    wp_summary: Dict[str, int] = {}
    if wp_p.exists():
        _, w_rows = _read_table_rows(wp_p)
        for row in w_rows:
            st = row.get("status", "UNKNOWN").strip() or "UNKNOWN"
            wp_summary[st] = wp_summary.get(st, 0) + 1

    wiki_entries = 0
    if wiki_p.exists():
        for line in wiki_p.read_text(encoding="utf-8").splitlines():
            if line.startswith("| 20"):
                wiki_entries += 1

    freeze_status = "NOT_FROZEN"
    if freeze_p.exists():
        freeze_status = _verify_freeze_manifest(freeze_p, proj)["status"]

    report = {
        "project_dir": str(proj),
        "governance_present": gov.exists(),
        "day0_contract_ready": day0_ready,
        "day0_unresolved_slots": day0_missing_slots,
        "locked_decisions": locked_decisions,
        "tournament_counts": tournament_summary,
        "work_packages": wp_summary,
        "freeze_status": freeze_status,
        "wiki_logged_trials": wiki_entries,
    }
    _write_json_out(report, args.output)
    return 0


# ---------------------------------------------------------------------------
# 4. shadow-diff
# ---------------------------------------------------------------------------
def cmd_shadow_diff(args: argparse.Namespace) -> int:
    b_path = Path(args.baseline).resolve()
    s_path = Path(args.shadow).resolve()
    b_cols, b_rows = _read_table_rows(b_path)
    s_cols, s_rows = _read_table_rows(s_path)

    keys = [k.strip() for k in args.key_cols.split(",") if k.strip()]
    for k in keys:
        if k not in b_cols or k not in s_cols:
            raise KeyError(f"Key column '{k}' missing in baseline or shadow table")

    def _index(rows: List[Dict[str, str]]) -> Dict[Tuple[str, ...], Dict[str, str]]:
        idx: Dict[Tuple[str, ...], Dict[str, str]] = {}
        for row in rows:
            key = tuple(row[k].strip() for k in keys)
            idx[key] = row
        return idx

    b_idx = _index(b_rows)
    s_idx = _index(s_rows)
    missing_in_shadow = sorted(str(k) for k in set(b_idx) - set(s_idx))
    extra_in_shadow = sorted(str(k) for k in set(s_idx) - set(b_idx))
    common_keys = sorted(set(b_idx) & set(s_idx))

    shared_cols = [c for c in b_cols if c in s_cols and c not in keys]
    max_rel_drift = 0.0
    sign_flips: List[Dict[str, Any]] = []
    largest_drift: Optional[Dict[str, Any]] = None
    numeric_comparisons = 0

    for key in common_keys:
        br = b_idx[key]
        sr = s_idx[key]
        for col in shared_cols:
            bv = _to_float(br.get(col))
            sv = _to_float(sr.get(col))
            if bv is None or sv is None:
                continue
            numeric_comparisons += 1
            if (bv > 0 and sv < 0) or (bv < 0 and sv > 0):
                sign_flips.append(
                    {"key": list(key), "column": col, "baseline": bv, "shadow": sv}
                )
            denom = max(abs(bv), 1e-12)
            rel = abs(sv - bv) / denom
            if rel > max_rel_drift:
                max_rel_drift = rel
                largest_drift = {
                    "key": list(key),
                    "column": col,
                    "baseline": bv,
                    "shadow": sv,
                    "rel_drift": round(rel, 6),
                }

    promote = (
        len(common_keys) > 0
        and len(missing_in_shadow) == 0
        and len(extra_in_shadow) == 0
        and len(sign_flips) == 0
        and max_rel_drift <= args.max_rel_drift
    )
    report = {
        "decision": "PROMOTE_SKIP_DOWNSTREAM" if promote else "BATCH_RERUN_REQUIRED",
        "baseline": str(b_path),
        "shadow": str(s_path),
        "common_rows": len(common_keys),
        "missing_in_shadow": missing_in_shadow,
        "extra_in_shadow": extra_in_shadow,
        "numeric_comparisons": numeric_comparisons,
        "max_rel_drift": round(max_rel_drift, 6),
        "max_rel_drift_threshold": args.max_rel_drift,
        "sign_flips": sign_flips,
        "largest_drift": largest_drift,
    }
    _write_json_out(report, args.output)
    return 0


# ---------------------------------------------------------------------------
# 5. sandbox-step (Track B auto-rollback + Wiki memory)
# ---------------------------------------------------------------------------
def _extract_metric_from_file(path: Path, metric_key: str) -> float:
    if not path.exists():
        raise FileNotFoundError(f"Metric file not generated: {path}")
    if path.suffix.lower() == ".json":
        obj = json.loads(path.read_text(encoding="utf-8"))
        cur: Any = obj
        for part in metric_key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                raise KeyError(f"Metric key '{metric_key}' not found in {path}")
            cur = cur[part]
        val = _to_float(cur)
        if val is None:
            raise ValueError(f"Metric '{metric_key}' is non-numeric: {cur}")
        return val

    _, rows = _read_table_rows(path)
    if not rows:
        raise ValueError(f"Metric table has no data rows: {path}")
    val = _to_float(rows[-1].get(metric_key))
    if val is None:
        raise ValueError(f"Metric column '{metric_key}' missing or non-numeric in {path}")
    return val


def _is_git_repo(project_dir: Path) -> bool:
    if (project_dir / ".git").exists():
        return True
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
        )
        return res.returncode == 0 and res.stdout.strip().lower() == "true"
    except OSError:
        return False


def _git_is_tracked(project_dir: Path, target: Path) -> bool:
    try:
        res = subprocess.run(
            ["git", "ls-files", "--error-unmatch", str(target)],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
        )
        return res.returncode == 0
    except OSError:
        return False


def _save_sandbox_snapshots(exp_root: Path, snap_root: Path, targets: List[Path]) -> Dict[str, str]:
    snap_root.mkdir(parents=True, exist_ok=True)
    manifest_p = snap_root / "SNAPSHOT_MANIFEST.json"
    hashes: Dict[str, str] = {}
    if manifest_p.exists():
        loaded = json.loads(manifest_p.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            for k, v in loaded.items():
                hashes[str(k)] = str(v)
    for tp in targets:
        rel = tp.relative_to(exp_root).as_posix()
        snap_file = snap_root / rel
        snap_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tp, snap_file)
        hashes[rel] = _sha256_file(snap_file)
    manifest_p.write_text(json.dumps(hashes, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return {tp.relative_to(exp_root).as_posix(): hashes[tp.relative_to(exp_root).as_posix()] for tp in targets}


def _log_exploratory_trial(
    world_db_p: Path,
    *,
    timestamp_utc: str,
    hypothesis: str,
    target_files: str,
    metric_key: str,
    direction: str,
    baseline_val: Optional[float],
    observed_val: Optional[float],
    delta: Optional[float],
    decision: str,
    restore_mode: str,
    reason: str,
) -> None:
    world_db_p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(world_db_p))
    try:
        conn.executescript(world_model.SCHEMA_SQL)
        conn.execute(
            """
            INSERT INTO exploratory_trials (
                timestamp_utc, hypothesis, target_files, metric_key, direction,
                baseline_val, observed_val, delta, decision, restore_mode, reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                timestamp_utc,
                hypothesis,
                target_files,
                metric_key,
                direction,
                baseline_val,
                observed_val,
                delta,
                decision,
                restore_mode,
                reason,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def cmd_sandbox_step(args: argparse.Namespace) -> int:
    proj = Path(args.project_dir).resolve()
    exp_root = (proj / "exploratory").resolve()
    snap_root = exp_root / ".snapshots"
    git_detected = _is_git_repo(proj)
    raw_targets = [t.strip() for t in args.target_files.split(",") if t.strip()]
    if not raw_targets:
        raise ValueError("--target-files must specify at least one file inside exploratory/")

    targets: List[Path] = []
    for raw in raw_targets:
        tp = Path(raw)
        if not tp.is_absolute():
            tp = (proj / tp).resolve()
        else:
            tp = tp.resolve()
        try:
            tp.relative_to(exp_root)
        except ValueError as exc:
            raise PermissionError(
                f"Track A quarantine violation: '{tp}' is outside '{exp_root}'"
            ) from exc
        if not tp.exists():
            raise FileNotFoundError(f"Target file not found: {tp}")
        targets.append(tp)

    if args.init_baseline:
        saved_hashes = _save_sandbox_snapshots(exp_root, snap_root, targets)
        _write_json_out(
            {
                "status": "BASELINE_SAVED",
                "files": sorted(saved_hashes.keys()),
                "sha256": saved_hashes,
                "git_detected": git_detected,
            },
            args.output,
        )
        return 0

    pre_cmd_bytes: Dict[Path, bytes] = {tp: tp.read_bytes() for tp in targets}
    pre_cmd_sha256: Dict[Path, str] = {
        tp: hashlib.sha256(raw).hexdigest() for tp, raw in pre_cmd_bytes.items()
    }

    def _restore_targets() -> Tuple[str, Dict[str, str]]:
        manifest_p = snap_root / "SNAPSHOT_MANIFEST.json"
        snap_hashes: Dict[str, str] = {}
        if manifest_p.exists():
            loaded = json.loads(manifest_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                snap_hashes = {str(k): str(v) for k, v in loaded.items()}
        restored_hashes: Dict[str, str] = {}
        mode = "none"
        for tp in targets:
            rel = tp.relative_to(exp_root)
            rel_key = rel.as_posix()
            snap_file = snap_root / rel
            if snap_file.exists():
                expected_sha = snap_hashes.get(rel_key) or _sha256_file(snap_file)
                snap_sha = _sha256_file(snap_file)
                if snap_sha != expected_sha:
                    raise RuntimeError(
                        f"Snapshot SHA-256 mismatch for '{rel_key}': {snap_sha} != {expected_sha}"
                    )
                tp.write_bytes(snap_file.read_bytes())
                restored_sha = _sha256_file(tp)
                if restored_sha != expected_sha:
                    raise RuntimeError(
                        f"Post-rollback SHA-256 verification failed for '{rel_key}': {restored_sha} != {expected_sha}"
                    )
                restored_hashes[rel_key] = restored_sha
                mode = "non_git_sha256_snapshot_restore" if not git_detected else "snapshot_restore"
            elif git_detected and _git_is_tracked(proj, tp):
                subprocess.run(
                    ["git", "checkout", "--", str(tp)],
                    cwd=str(proj),
                    check=True,
                    capture_output=True,
                )
                restored_hashes[rel_key] = _sha256_file(tp)
                mode = "git_checkout_head"
            else:
                tp.write_bytes(pre_cmd_bytes[tp])
                restored_sha = _sha256_file(tp)
                expected_sha = pre_cmd_sha256[tp]
                if restored_sha != expected_sha:
                    raise RuntimeError(
                        f"Post-rollback pre-cmd SHA-256 mismatch for '{rel_key}': {restored_sha} != {expected_sha}"
                    )
                restored_hashes[rel_key] = restored_sha
                mode = "non_git_pre_cmd_sha256_restore" if not git_detected else "pre_cmd_restore"
        return mode, restored_hashes

    observed_val: Optional[float] = None
    reason = ""
    decision = "REVERTED"
    restore_mode = "none"
    rollback_verified_sha256: Dict[str, str] = {}

    try:
        proc = subprocess.run(
            args.cmd,
            shell=True,
            cwd=str(proj),
            timeout=args.timeout,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            reason = f"command exited {proc.returncode}: {proc.stderr.strip()[:160]}"
            restore_mode, rollback_verified_sha256 = _restore_targets()
        else:
            m_path = Path(args.metric_file)
            if not m_path.is_absolute():
                m_path = (proj / m_path).resolve()
            observed_val = _extract_metric_from_file(m_path, args.metric_key)
            if args.baseline_val is None:
                improved = True
                reason = "initial baseline measurement accepted"
            elif args.direction == "maximize":
                improved = (observed_val - args.baseline_val) > args.min_delta
                reason = f"delta={observed_val - args.baseline_val:+.6g} vs min_delta={args.min_delta}"
            else:
                improved = (args.baseline_val - observed_val) > args.min_delta
                reason = f"reduction={args.baseline_val - observed_val:+.6g} vs min_delta={args.min_delta}"

            if improved:
                decision = "KEEP"
                _save_sandbox_snapshots(exp_root, snap_root, targets)
            else:
                decision = "REVERTED"
                restore_mode, rollback_verified_sha256 = _restore_targets()
    except subprocess.TimeoutExpired:
        reason = f"timeout after {args.timeout}s"
        restore_mode, rollback_verified_sha256 = _restore_targets()
    except Exception as exc:
        reason = f"error: {str(exc)[:160]}"
        restore_mode, rollback_verified_sha256 = _restore_targets()

    now_ts = _utc_now_iso()
    rel_targets = ",".join(tp.relative_to(proj).as_posix() for tp in targets)
    delta_val = (
        (observed_val - args.baseline_val)
        if (observed_val is not None and args.baseline_val is not None)
        else None
    )

    wiki_path = proj / "00_governance" / "RESEARCH_WIKI.md"
    if wiki_path.exists():
        base_str = "NA" if args.baseline_val is None else f"{args.baseline_val:.6g}"
        obs_str = "ERR" if observed_val is None else f"{observed_val:.6g}"
        safe_hyp = args.hypothesis.replace("|", "/").replace("\n", " ")
        safe_reason = reason.replace("|", "/").replace("\n", " ")
        row = (
            f"| {now_ts} | {safe_hyp} | `{rel_targets}` | `{args.metric_key}` "
            f"| {base_str} | {obs_str} | **{decision}** | {safe_reason} |\n"
        )
        with open(wiki_path, "a", encoding="utf-8") as fh:
            fh.write(row)

    world_db_arg = getattr(args, "world_db", None)
    world_db_p = (
        Path(world_db_arg).resolve()
        if world_db_arg
        else (proj / "00_governance" / "research_world.sqlite")
    )
    world_db_logged = False
    if world_db_arg or world_db_p.exists():
        _log_exploratory_trial(
            world_db_p,
            timestamp_utc=now_ts,
            hypothesis=args.hypothesis,
            target_files=rel_targets,
            metric_key=args.metric_key,
            direction=args.direction,
            baseline_val=args.baseline_val,
            observed_val=observed_val,
            delta=delta_val,
            decision=decision,
            restore_mode=restore_mode,
            reason=reason,
        )
        world_db_logged = True

    report = {
        "decision": decision,
        "hypothesis": args.hypothesis,
        "metric_key": args.metric_key,
        "direction": args.direction,
        "baseline_val": args.baseline_val,
        "observed_val": observed_val,
        "restore_mode": restore_mode,
        "git_detected": git_detected,
        "rollback_verified_sha256": rollback_verified_sha256,
        "reason": reason,
        "wiki_updated": wiki_path.exists(),
        "world_db_trial_logged": world_db_logged,
    }
    _write_json_out(report, args.output)
    return 0


# ---------------------------------------------------------------------------
# 6. audit-code (10-Rule AST + Forensic Scanner)
# ---------------------------------------------------------------------------
_TMP_SUBPATH_RE = re.compile(r"^/tmp/[A-Za-z0-9_.-]+")
_BT_LUMA_WEIGHT_SETS: Tuple[Tuple[float, float, float], ...] = (
    (0.114, 0.299, 0.587),
    (0.0722, 0.2126, 0.7152),
)
_INTERVAL_CONSTANT_NAME_RE = re.compile(r"(?:_BANDS|_SHELLS|_BINS|_EDGES)(?:_|$)", re.IGNORECASE)
_WEIGHT_ARRAY_NAME_RE = re.compile(
    r"^(?:W_[A-Za-z0-9_]*|.*_weights[A-Za-z0-9_]*|.*_prob[A-Za-z0-9_]*|weights)$",
    re.IGNORECASE,
)
_PY_STAT_ARRAY_VAR_RE = re.compile(
    r"^(?:hrs?|aucs?|aurocs?|auprcs?|pvals?|p_vals?|pvalues?|fdrs?|padjs?|qvals?|nes|t_vals?|tvals?|t_stats?|betas?|ors?|rrs?|effects?|coefs?|rhos?|corrs?|z_scores?|log2fc|lfc|stat_vals?|plot_vals?)(?:_|$)",
    re.IGNORECASE,
)
_PY_PVAL_VAR_RE = re.compile(
    r"^(?:p|pval|p_val|pvalue|p\.value|fdr|padj|p_adj|adj_p|p_val_adj|q|qval|q_val|qvalue|bh_fdr|bh_q|meta_fdr)$|_(?:p|pval|p_val|fdr|padj|qval)$",
    re.IGNORECASE,
)
_PY_STD_AXIS_FLOATS = {0.0, 0.01, 0.05, 0.1, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 0.95, 1.0}
_PY_PLOT_SERIES_FUNCS = {
    "bar", "barh", "scatter", "errorbar", "plot", "stem", "violinplot",
    "boxplot", "lineplot", "barplot", "pointplot", "stripplot",
}
_PY_BOX_OVERLAY_FUNCS = {"stripplot", "swarmplot", "scatter", "jitter"}


def _is_bt_luma_weights(weights: Sequence[float]) -> bool:
    if len(weights) != 3:
        return False
    sw = sorted(weights)
    return any(all(abs(a - b) <= 1e-4 for a, b in zip(sw, ref)) for ref in _BT_LUMA_WEIGHT_SETS)


def _is_exempt_monotonic_interval(name: str, node: ast.AST) -> bool:
    """Exempt monotonic interval tuple/list constants (*_BANDS, *_SHELLS*, *_BINS*, *_EDGES*) from HARDCODED_RESULT_TABLE."""
    if not _INTERVAL_CONSTANT_NAME_RE.search(name or ""):
        return False
    if not isinstance(node, (ast.Tuple, ast.List)) or len(node.elts) < 2:
        return False
    vals = [_num_literal_value(el) for el in node.elts]
    if any(v is None for v in vals):
        return False
    num_vals = [float(v) for v in vals if v is not None]
    return all(num_vals[i] <= num_vals[i + 1] for i in range(len(num_vals) - 1))


def _ast_call_name(call_node: ast.Call) -> str:
    if isinstance(call_node.func, ast.Name):
        return call_node.func.id
    if isinstance(call_node.func, ast.Attribute):
        return call_node.func.attr
    return ""


def _root_var_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript):
        return _root_var_name(node.value)
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_nan_to_zero_call(node: ast.AST) -> Optional[str]:
    if not isinstance(node, ast.Call) or _ast_call_name(node) != "nan_to_num":
        return None
    if not node.args:
        return None
    for kw in node.keywords:
        if kw.arg == "nan":
            nv = _num_literal_value(kw.value)
            if nv is None or abs(nv) > 0.0:
                return None
    return _root_var_name(node.args[0])


def _is_dtype_match(node: ast.AST, targets: Set[str]) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.strip().lower() in targets
    if isinstance(node, ast.Name):
        return node.id.lower() in targets
    if isinstance(node, ast.Attribute):
        return node.attr.lower() in targets
    return False


def _creates_float32_array(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    cname = _ast_call_name(node)
    f32 = {"float32", "f4"}
    if cname == "astype":
        if node.args and _is_dtype_match(node.args[0], f32):
            return True
        for kw in node.keywords:
            if kw.arg == "dtype" and _is_dtype_match(kw.value, f32):
                return True
        return False
    for kw in node.keywords:
        if kw.arg == "dtype" and _is_dtype_match(kw.value, f32):
            return True
    return False


def _num_literal_value(node: ast.AST) -> Optional[float]:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _num_literal_value(node.operand)
        return -inner if inner is not None else None
    return None


def _collect_add_terms(node: ast.AST) -> List[ast.AST]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _collect_add_terms(node.left) + _collect_add_terms(node.right)
    return [node]


def _collect_zscore_functions_and_vars(tree: ast.AST) -> Tuple[Set[str], Set[str]]:
    """Identify functions/variables performing single-vector within-unit z-scoring."""
    z_funcs: Set[str] = set()
    z_vars: Set[str] = set()

    def _has_mean_and_std(subtree: ast.AST) -> bool:
        txt = ast.dump(subtree).lower()
        has_sub = "binop" in txt and "sub()" in txt
        has_div = "div()" in txt
        has_mean = "mean" in txt
        has_sd = "std" in txt or "'sd'" in txt or "id='sd'" in txt
        return has_sub and has_div and has_mean and has_sd

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            body_dump = ast.dump(node)
            if _has_mean_and_std(node) and "axis=1" not in body_dump and "within_cohort" not in node.name.lower():
                z_funcs.add(node.name)
        elif isinstance(node, ast.Assign) and _has_mean_and_std(node.value):
            if "axis=1" not in ast.dump(node.value):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        z_vars.add(tgt.id)

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fn = node.value.func.id if isinstance(node.value.func, ast.Name) else ""
            if fn in z_funcs:
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        z_vars.add(tgt.id)
    return z_funcs, z_vars


def _scan_python_ast(path: Path, text: str, strict: bool) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        findings.append(
            {
                "file": str(path),
                "line": exc.lineno or 1,
                "rule": "PYTHON_SYNTAX_ERROR",
                "severity": "CRITICAL",
                "detail": str(exc),
            }
        )
        return findings

    has_prereg_weights = "# PREREGISTERED_WEIGHTS:" in text
    has_unit_decl = "# UNIT_OF_INFERENCE:" in text
    has_sim_only = "# SIMULATION_ONLY:" in text
    has_within_ok = "# WITHIN_UNIT_JUSTIFIED:" in text or "# COHORT_POOLED_THRESHOLD:" in text
    has_fallback_ok = "# FALLBACK_CONSTANT_OK:" in text

    for node in ast.walk(tree):
        # Rule 1: GROUP_KEYED_CONSTANT
        if isinstance(node, ast.Dict):
            matched_keys: List[str] = []
            numeric_vals = True
            for k_node, v_node in zip(node.keys, node.values):
                if k_node is None:
                    numeric_vals = False
                    break
                if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
                    if k_node.value.strip().lower() in EXPERIMENTAL_GROUP_KEYS:
                        if _num_literal_value(v_node) is not None:
                            matched_keys.append(k_node.value)
                        else:
                            numeric_vals = False
            if len(matched_keys) >= 2 and numeric_vals:
                findings.append(
                    {
                        "file": str(path),
                        "line": node.lineno,
                        "rule": "GROUP_KEYED_CONSTANT",
                        "severity": "CRITICAL",
                        "detail": f"Numeric constants keyed directly by experimental arms {matched_keys}",
                    }
                )

        # Rule 2: SCORE_DILUTION_BLEND (weighted sum without # PREREGISTERED_WEIGHTS:)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and not has_prereg_weights:
            terms = _collect_add_terms(node)
            if len(terms) >= 2:
                weights: List[float] = []
                for term in terms:
                    if isinstance(term, ast.BinOp) and isinstance(term.op, ast.Mult):
                        lw = _num_literal_value(term.left)
                        rw = _num_literal_value(term.right)
                        w = lw if lw is not None else rw
                        if w is not None and 0.0 < w < 1.0:
                            weights.append(w)
                if len(weights) == len(terms) and abs(sum(weights) - 1.0) <= 0.05 and not _is_bt_luma_weights(weights):
                    if len(weights) >= 3 or (
                        len(weights) == 2
                        and any(tok in ast.dump(node).lower() for tok in ("mean", "avg", "tool", "pred", "score"))
                    ):
                        findings.append(
                            {
                                "file": str(path),
                                "line": node.lineno,
                                "rule": "SCORE_DILUTION_BLEND",
                                "severity": "CRITICAL",
                                "detail": f"Literal convex weight blend {weights} lacks # PREREGISTERED_WEIGHTS:",
                            }
                        )

        # Rule 3: SILENT_FALLBACK_CONSTANT (.get("metric_col", non_zero_number))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and len(node.args) == 2
            and not has_fallback_ok
        ):
            key_arg, def_arg = node.args[0], node.args[1]
            def_num = _num_literal_value(def_arg)
            if (
                isinstance(key_arg, ast.Constant)
                and isinstance(key_arg.value, str)
                and def_num is not None
                and abs(def_num) > 0.0
            ):
                findings.append(
                    {
                        "file": str(path),
                        "line": node.lineno,
                        "rule": "SILENT_FALLBACK_CONSTANT",
                        "severity": "CRITICAL",
                        "detail": f".get({key_arg.value!r}, {def_num}) silently injects non-zero constant",
                    }
                )

        # Rule 4: ALGEBRAIC_TAUTOLOGY (X / X or X - X)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Sub)):
            if isinstance(node.left, (ast.Name, ast.Attribute, ast.Subscript)):
                if ast.dump(node.left, include_attributes=False) == ast.dump(node.right, include_attributes=False):
                    findings.append(
                        {
                            "file": str(path),
                            "line": node.lineno,
                            "rule": "ALGEBRAIC_TAUTOLOGY",
                            "severity": "CRITICAL",
                            "detail": "Identical LHS and RHS in subtraction or division produces tautological constant",
                        }
                    )

        # Rule 5 & 7: Stat test missing unit & synthetic random draws
        if isinstance(node, ast.Call):
            fn_name = ""
            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr

            if fn_name in STAT_TEST_NAMES and not has_unit_decl:
                findings.append(
                    {
                        "file": str(path),
                        "line": node.lineno,
                        "rule": "MISSING_UNIT_OF_INFERENCE",
                        "severity": "CRITICAL" if strict else "HIGH",
                        "detail": f"Statistical test '{fn_name}' called without '# UNIT_OF_INFERENCE:' declaration",
                    }
                )

            if fn_name in RANDOM_SIM_CALLS and not has_sim_only:
                dump_str = ast.dump(node.func)
                if "random" in dump_str.lower():
                    findings.append(
                        {
                            "file": str(path),
                            "line": node.lineno,
                            "rule": "SYNTHETIC_RANDOM_IN_WORKER",
                            "severity": "CRITICAL",
                            "detail": f"Synthetic random draw '{fn_name}' without '# SIMULATION_ONLY:' marker",
                        }
                    )

            if fn_name in {"clip"} and len(node.args) >= 1:
                arg_dump = ast.dump(node.args[0]).lower()
                if any(k in arg_dump for k in ("pval", "p_val", "fdr", "padj")):
                    findings.append(
                        {
                            "file": str(path),
                            "line": node.lineno,
                            "rule": "HARDCODED_PVALUE_OR_CLIP",
                            "severity": "CRITICAL",
                            "detail": "Artificial clipping applied to p-value / FDR variable",
                        }
                    )

        # Rule 8: HARDCODED_PVALUE_OR_CLIP assignments
        if isinstance(node, ast.Assign):
            val_num = _num_literal_value(node.value)
            if val_num is not None and 0.0 <= val_num < 1.0:
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and any(
                        k in tgt.id.lower() for k in ("pval", "p_val", "pvalue", "fdr", "padj")
                    ):
                        findings.append(
                            {
                                "file": str(path),
                                "line": node.lineno,
                                "rule": "HARDCODED_PVALUE_OR_CLIP",
                                "severity": "CRITICAL",
                                "detail": f"Hardcoded statistical significance literal assigned to '{tgt.id}'",
                            }
                        )

    # Rule 6: WITHIN_SAMPLE_QUANTILE_THRESHOLD (multi-line pattern check)
    if not has_within_ok and re.search(
        r"groupby\([^\n]*\)[^\n]*(?:quantile\(|rank\(\s*pct\s*=\s*True)", text
    ):
        findings.append(
            {
                "file": str(path),
                "line": 1,
                "rule": "WITHIN_SAMPLE_QUANTILE_THRESHOLD",
                "severity": "HIGH",
                "detail": "Within-group quantile/percentile ranking can force constant cross-arm rates without # WITHIN_UNIT_JUSTIFIED:",
            }
        )

    # Rule 9: EPHEMERAL_TMP_DATA_PATH (hardcoded /tmp/<subpath> in non-simulation scripts)
    if not has_sim_only:
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.strip()
                if _TMP_SUBPATH_RE.match(val):
                    findings.append(
                        {
                            "file": str(path),
                            "line": node.lineno,
                            "rule": "EPHEMERAL_TMP_DATA_PATH",
                            "severity": "CRITICAL",
                            "detail": f"Hardcoded ephemeral '/tmp' path '{val}' in non-simulation script",
                        }
                    )

    # Rule 10: WITHIN_UNIT_ZSCORE_THRESHOLD_TAUTOLOGY (within-unit z-score compared to fixed cutoff)
    if not has_within_ok:
        z_funcs, z_vars = _collect_zscore_functions_and_vars(tree)
        if z_funcs or z_vars:
            for node in ast.walk(tree):
                if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
                    op = node.ops[0]
                    if not isinstance(op, (ast.Gt, ast.GtE, ast.Lt, ast.LtE)):
                        continue
                    num_val = _num_literal_value(node.comparators[0])
                    if num_val is None or abs(num_val) < 1e-4 or abs(num_val) > 10.0:
                        continue
                    left_dump = ast.dump(node.left).lower()
                    left_name = node.left.id if isinstance(node.left, ast.Name) else ""
                    if left_name in z_vars or any(zf.lower() in left_dump for zf in z_funcs):
                        findings.append(
                            {
                                "file": str(path),
                                "line": node.lineno,
                                "rule": "WITHIN_UNIT_ZSCORE_THRESHOLD_TAUTOLOGY",
                                "severity": "CRITICAL",
                                "detail": (
                                    f"Within-sample z-scored score '{left_name or 'expr'}' compared to fixed threshold "
                                    f"({num_val}) without # COHORT_POOLED_THRESHOLD: or # WITHIN_UNIT_JUSTIFIED:"
                                ),
                            }
                        )

    # Rule 11: ML_PREPROCESSING_LEAKAGE (fit / fit_transform on unsplit full data outside CV Pipeline)
    if "# LEAKAGE_CHECKED:" not in text:
        leaky_prep_cls = {
            "StandardScaler",
            "MinMaxScaler",
            "RobustScaler",
            "MaxAbsScaler",
            "QuantileTransformer",
            "PowerTransformer",
            "PCA",
            "TruncatedSVD",
            "SelectKBest",
            "SelectPercentile",
            "RFE",
            "RFECV",
            "SMOTE",
            "ADASYN",
            "SimpleImputer",
            "KNNImputer",
            "TfidfVectorizer",
            "CountVectorizer",
        }
        cv_eval_names = {"cross_val_score", "cross_validate", "GridSearchCV", "RandomizedSearchCV"}
        cv_iter_names = {"KFold", "StratifiedKFold", "GroupKFold", "RepeatedStratifiedKFold"}

        split_lines: List[int] = []
        cv_eval_lines: List[int] = []
        cv_loop_ranges: List[Tuple[int, int]] = []
        leaky_vars: Set[str] = set()

        def _call_name(call_node: ast.Call) -> str:
            if isinstance(call_node.func, ast.Name):
                return call_node.func.id
            if isinstance(call_node.func, ast.Attribute):
                return call_node.func.attr
            return ""

        for node in ast.walk(tree):
            if isinstance(node, ast.For):
                iter_dump = ast.dump(node.iter)
                if "attr='split'" in iter_dump or any(cv in iter_dump for cv in cv_iter_names):
                    cv_loop_ranges.append((node.lineno, getattr(node, "end_lineno", node.lineno)))
            elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                cname = _call_name(node.value)
                if cname in leaky_prep_cls:
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            leaky_vars.add(tgt.id)
            elif isinstance(node, ast.Call):
                cname = _call_name(node)
                if cname == "train_test_split":
                    split_lines.append(node.lineno)
                elif cname in cv_eval_names:
                    cv_eval_lines.append(node.lineno)

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"fit", "fit_transform"}
                and len(node.args) >= 1
            ):
                recv = node.func.value
                is_leaky_recv = False
                if isinstance(recv, ast.Name) and recv.id in leaky_vars:
                    is_leaky_recv = True
                elif isinstance(recv, ast.Call) and _call_name(recv) in leaky_prep_cls:
                    is_leaky_recv = True
                if not is_leaky_recv:
                    continue
                if any(s_ln <= node.lineno <= e_ln for s_ln, e_ln in cv_loop_ranges):
                    continue
                arg_dump = ast.dump(node.args[0]).lower()
                if "train" in arg_dump or "_tr" in arg_dump:
                    continue
                if any(sl >= node.lineno for sl in split_lines) or bool(cv_eval_lines):
                    findings.append(
                        {
                            "file": str(path),
                            "line": node.lineno,
                            "rule": "ML_PREPROCESSING_LEAKAGE",
                            "severity": "CRITICAL",
                            "detail": f"Transformer '{node.func.attr}()' fit on full/unsplit data outside CV Pipeline before split/evaluation",
                        }
                    )

    # Rule 12: SILENT_COLUMN_ZERO_FALLBACK (<df>[<col>] if <col> in <df>.columns else np.zeros(...) / 0.0 / True)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.IfExp)
            and isinstance(node.test, ast.Compare)
            and len(node.test.ops) == 1
            and isinstance(node.test.ops[0], ast.In)
            and len(node.test.comparators) == 1
            and isinstance(node.body, ast.Subscript)
        ):
            comp_target = node.test.comparators[0]
            if (
                isinstance(comp_target, ast.Attribute)
                and comp_target.attr == "columns"
                and ast.dump(node.body.value, include_attributes=False) == ast.dump(comp_target.value, include_attributes=False)
                and ast.dump(node.body.slice, include_attributes=False) == ast.dump(node.test.left, include_attributes=False)
            ):
                orelse_zero = _num_literal_value(node.orelse) == 0.0
                orelse_true = isinstance(node.orelse, ast.Constant) and node.orelse.value is True
                orelse_zeros_call = isinstance(node.orelse, ast.Call) and _ast_call_name(node.orelse) in {"zeros", "zeros_like"}
                if orelse_zero or orelse_true or orelse_zeros_call:
                    findings.append(
                        {
                            "file": str(path),
                            "line": node.lineno,
                            "rule": "SILENT_COLUMN_ZERO_FALLBACK",
                            "severity": "HIGH",
                            "detail": "Conditional DataFrame column fallback silently fabricates zero/True constant when column is absent",
                        }
                    )

    # Rule 13 & 14: NAN_TO_ZERO_MEAN_DILUTION & FLOAT32_PSEUDOBULK_ACCUMULATOR
    nan_zeroed_weight_vars: Set[str] = set()
    float32_vars: Set[str] = set()
    f64_or_i64 = {"float64", "int64", "float", "f8", "i8"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            src_weight_var = _is_nan_to_zero_call(node.value)
            if src_weight_var is not None:
                for tgt_id in targets:
                    if _WEIGHT_ARRAY_NAME_RE.match(src_weight_var) or _WEIGHT_ARRAY_NAME_RE.match(tgt_id):
                        nan_zeroed_weight_vars.add(tgt_id)
            if _creates_float32_array(node.value):
                float32_vars.update(targets)
            else:
                for tgt_id in targets:
                    if tgt_id in float32_vars and isinstance(node.value, ast.Call):
                        for kw in node.value.keywords:
                            if kw.arg == "dtype" and _is_dtype_match(kw.value, f64_or_i64):
                                float32_vars.discard(tgt_id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            tgt_id = node.target.id
            src_weight_var = _is_nan_to_zero_call(node.value)
            if src_weight_var is not None and (_WEIGHT_ARRAY_NAME_RE.match(src_weight_var) or _WEIGHT_ARRAY_NAME_RE.match(tgt_id)):
                nan_zeroed_weight_vars.add(tgt_id)
            if _creates_float32_array(node.value):
                float32_vars.add(tgt_id)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        cname = _ast_call_name(node)
        # NAN_TO_ZERO_MEAN_DILUTION: np.mean(np.nan_to_num(W, nan=0.0))
        if cname == "mean":
            mean_arg: Optional[ast.AST] = node.args[0] if node.args else None
            if mean_arg is None:
                for kw in node.keywords:
                    if kw.arg == "a":
                        mean_arg = kw.value
                        break
            is_diluted = False
            if mean_arg is not None:
                inline_src = _is_nan_to_zero_call(mean_arg)
                if inline_src is not None and _WEIGHT_ARRAY_NAME_RE.match(inline_src):
                    is_diluted = True
                elif _root_var_name(mean_arg) in nan_zeroed_weight_vars:
                    is_diluted = True
            elif isinstance(node.func, ast.Attribute) and _root_var_name(node.func.value) in nan_zeroed_weight_vars:
                is_diluted = True
            if is_diluted:
                findings.append(
                    {
                        "file": str(path),
                        "line": node.lineno,
                        "rule": "NAN_TO_ZERO_MEAN_DILUTION",
                        "severity": "HIGH",
                        "detail": "Weight/proportion array zero-filled via nan_to_num(..., nan=0.0) and averaged with mean() instead of nanmean()",
                    }
                )

        # FLOAT32_PSEUDOBULK_ACCUMULATOR: float32_mat.sum(axis=0) without dtype=np.float64
        if cname == "sum":
            has_safe_dtype = any(
                kw.arg == "dtype" and _is_dtype_match(kw.value, f64_or_i64)
                for kw in node.keywords
            )
            if not has_safe_dtype:
                axis_zero = any(kw.arg == "axis" and _num_literal_value(kw.value) == 0.0 for kw in node.keywords)
                target_arr: Optional[ast.AST] = None
                if isinstance(node.func, ast.Attribute) and _root_var_name(node.func.value) not in {"np", "numpy"}:
                    target_arr = node.func.value
                    if not axis_zero and node.args and _num_literal_value(node.args[0]) == 0.0:
                        axis_zero = True
                elif node.args:
                    target_arr = node.args[0]
                    if not axis_zero and len(node.args) >= 2 and _num_literal_value(node.args[1]) == 0.0:
                        axis_zero = True
                if axis_zero and target_arr is not None:
                    if _creates_float32_array(target_arr) or _root_var_name(target_arr) in float32_vars:
                        findings.append(
                            {
                                "file": str(path),
                                "line": node.lineno,
                                "rule": "FLOAT32_PSEUDOBULK_ACCUMULATOR",
                                "severity": "HIGH",
                                "detail": "Pseudobulk .sum(axis=0) on explicit float32 matrix risks catastrophic accumulation drift; cast or specify dtype=np.float64",
                            }
                        )

    # P9 Plotting AST Rules 15-18 + Cross-Function Leakage / Immortal-Time Bias
    def _unwrap_seq(expr: ast.AST) -> Optional[List[ast.AST]]:
        if isinstance(expr, (ast.List, ast.Tuple)):
            return list(expr.elts)
        if isinstance(expr, ast.Call) and _ast_call_name(expr) in {"array", "asarray", "Series"} and expr.args:
            if isinstance(expr.args[0], (ast.List, ast.Tuple)):
                return list(expr.args[0].elts)
        return None

    def _is_hardcoded_float_stat_seq(expr: ast.AST) -> Optional[List[float]]:
        elts = _unwrap_seq(expr)
        if not elts or len(elts) < 3:
            return None
        nums: List[float] = []
        non_int = 0
        for el in elts:
            nv = _num_literal_value(el)
            if nv is None:
                return None
            nums.append(nv)
            is_flt = (
                (isinstance(el, ast.Constant) and isinstance(el.value, float))
                or (isinstance(el, ast.UnaryOp) and isinstance(el.operand, ast.Constant) and isinstance(el.operand.value, float))
            )
            if is_flt and abs(nv - round(nv)) > 1e-12:
                non_int += 1
        if non_int < 2:
            return None
        if _is_bt_luma_weights(nums) or all(round(abs(v), 6) in _PY_STD_AXIS_FLOATS for v in nums):
            return None
        return nums

    has_plot_context = any(
        isinstance(n, ast.Call) and _ast_call_name(n) in (_PY_PLOT_SERIES_FUNCS | {"savefig", "subplots", "figure", "set_xlabel", "set_ylabel", "xlabel", "ylabel"})
        for n in ast.walk(tree)
    )

    # Rule 15: HARDCODED_PLOT_STAT_ARRAY
    if not has_sim_only and not has_prereg_weights:
        flagged_arr_lines: Set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and _PY_STAT_ARRAY_VAR_RE.match(tgt.id) and not _is_exempt_monotonic_interval(tgt.id, node.value):
                        vals = _is_hardcoded_float_stat_seq(node.value)
                        if vals is not None and node.lineno not in flagged_arr_lines:
                            flagged_arr_lines.add(node.lineno)
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": node.lineno,
                                    "rule": "HARDCODED_PLOT_STAT_ARRAY",
                                    "severity": "CRITICAL",
                                    "detail": f"Hardcoded float statistic vector assigned to '{tgt.id}' ({len(vals)} values) without # SIMULATION_ONLY:",
                                }
                            )
            elif has_plot_context and isinstance(node, ast.Call) and _ast_call_name(node) in _PY_PLOT_SERIES_FUNCS:
                cand_args = list(node.args[:2]) + [kw.value for kw in node.keywords if kw.arg in {"x", "y", "height", "width", "yerr", "xerr"}]
                for c_arg in cand_args:
                    vals = _is_hardcoded_float_stat_seq(c_arg)
                    if vals is not None and node.lineno not in flagged_arr_lines:
                        flagged_arr_lines.add(node.lineno)
                        findings.append(
                            {
                                "file": str(path),
                                "line": node.lineno,
                                "rule": "HARDCODED_PLOT_STAT_ARRAY",
                                "severity": "CRITICAL",
                                "detail": f"Hardcoded float statistic array ({len(vals)} values) passed directly to '{_ast_call_name(node)}()' without # SIMULATION_ONLY:",
                            }
                        )
                        break

    # Rule 16: RELAXED_PVAL_SIGNIFICANCE_COLORING
    has_trend_ok = (
        "# EXPLORATORY_TREND_THRESHOLD_DECLARED:" in text
        or "# PREREGISTERED_FDR_THRESHOLD:" in text
    )
    if not has_trend_ok:
        parents_py: Dict[int, ast.AST] = {}
        for p_n in ast.walk(tree):
            for ch_n in ast.iter_child_nodes(p_n):
                parents_py[id(ch_n)] = p_n

        def _is_pval_expr(expr: ast.AST) -> Optional[str]:
            if isinstance(expr, ast.Name) and _PY_PVAL_VAR_RE.search(expr.id):
                return expr.id
            if isinstance(expr, ast.Attribute) and _PY_PVAL_VAR_RE.search(expr.attr):
                return expr.attr
            if isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Constant) and isinstance(expr.slice.value, str):
                if _PY_PVAL_VAR_RE.search(expr.slice.value):
                    return expr.slice.value
            return None

        relaxed_py_lines: Set[int] = set()
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Lt, ast.LtE)) and len(node.comparators) == 1):
                continue
            pv_name = _is_pval_expr(node.left)
            cutoff = _num_literal_value(node.comparators[0])
            if pv_name is None or cutoff is None or not (0.05 < cutoff <= 0.25):
                continue
            # Require significance-labeling / coloring / plotting context
            par = parents_py.get(id(node))
            gpar = parents_py.get(id(par)) if par is not None else None
            in_where_or_ifexp = (
                isinstance(par, ast.IfExp)
                or (isinstance(par, ast.Call) and _ast_call_name(par) in {"where", "select", "map", "apply"})
            )
            assign_sig = False
            for anc in (par, gpar):
                if isinstance(anc, ast.Assign) and any(
                    isinstance(t, ast.Name) and re.search(r"(?:sig|color|colour|hue|label|status|tier|highlight)", t.id, re.IGNORECASE)
                    for t in anc.targets
                ):
                    assign_sig = True
            line_txt = text.splitlines()[node.lineno - 1].lower() if 1 <= node.lineno <= len(text.splitlines()) else ""
            has_sig_word = any(k in line_txt for k in ("sig", "ns", "color", "colour", "hue", "red", "grey", "gray", "highlight", "where"))
            if (in_where_or_ifexp or assign_sig or (has_plot_context and has_sig_word)) and node.lineno not in relaxed_py_lines:
                relaxed_py_lines.add(node.lineno)
                findings.append(
                    {
                        "file": str(path),
                        "line": node.lineno,
                        "rule": "RELAXED_PVAL_SIGNIFICANCE_COLORING",
                        "severity": "CRITICAL",
                        "detail": f"Relaxed significance threshold '{pv_name} < {cutoff}' (0.05 < cutoff <= 0.25) used for coloring/labeling without # EXPLORATORY_TREND_THRESHOLD_DECLARED:",
                    }
                )

    # Rule 17: SILENT_BOXPLOT_FLIER_CLIPPING
    has_flier_ok = (
        "# OUTLIERS_OVERLAY_INTENTIONAL:" in text
        or "# FLIERS_OVERLAID_BY_SCATTER:" in text
    )
    if not has_flier_ok:
        overlay_receivers: Set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                cn = _ast_call_name(node)
                if cn in _PY_BOX_OVERLAY_FUNCS:
                    recv = _root_var_name(node.func.value) if isinstance(node.func, ast.Attribute) else "__mod__"
                    overlay_receivers.add(recv or "__mod__")
                    for kw in node.keywords:
                        if kw.arg == "ax":
                            overlay_receivers.add(_root_var_name(kw.value) or "__mod__")
                elif cn == "plot" and any(isinstance(a, ast.Constant) and isinstance(a.value, str) and "o" in a.value for a in node.args):
                    recv = _root_var_name(node.func.value) if isinstance(node.func, ast.Attribute) else "__mod__"
                    overlay_receivers.add(recv or "__mod__")

        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _ast_call_name(node) == "boxplot":
                showfliers_false = any(
                    kw.arg == "showfliers" and isinstance(kw.value, ast.Constant) and kw.value.value is False
                    for kw in node.keywords
                )
                if not showfliers_false:
                    continue
                recv = _root_var_name(node.func.value) if isinstance(node.func, ast.Attribute) else "__mod__"
                if recv in {"plt", "sns"}:
                    has_ov = bool(overlay_receivers)
                else:
                    has_ov = recv in overlay_receivers
                if not has_ov:
                    findings.append(
                        {
                            "file": str(path),
                            "line": node.lineno,
                            "rule": "SILENT_BOXPLOT_FLIER_CLIPPING",
                            "severity": "CRITICAL",
                            "detail": "boxplot(showfliers=False) hides outlier fliers without overlaid scatter/strip/swarm points on the same axis",
                        }
                    )

    # Rule 18: MIXED_INCOMPATIBLE_STAT_AXIS
    has_dual_axis_ok = (
        "# DUAL_AXIS_VERIFIED:" in text
        or "# SEPARATE_FACETS_VERIFIED:" in text
    )
    if has_plot_context and not has_dual_axis_ok:
        has_twinx = any(
            isinstance(n, ast.Call) and _ast_call_name(n) in {"twinx", "twiny"}
            for n in ast.walk(tree)
        ) or ("secondary_y=True" in text)
        if not has_twinx:
            axis_texts: Dict[str, List[Tuple[int, str]]] = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    cn = _ast_call_name(node)
                    if cn in (_PY_PLOT_SERIES_FUNCS | {"set_xlabel", "set_ylabel", "xlabel", "ylabel", "set_title", "title", "legend"}):
                        recv = _root_var_name(node.func.value) if isinstance(node.func, ast.Attribute) else "__mod__"
                        for kw in node.keywords:
                            if kw.arg == "ax":
                                recv = _root_var_name(kw.value) or recv
                        strs_in_call = [
                            s_n.value for s_n in ast.walk(node)
                            if isinstance(s_n, ast.Constant) and isinstance(s_n.value, str)
                        ]
                        id_str = ast.unparse(node) if hasattr(ast, "unparse") else ""
                        axis_texts.setdefault(recv or "__mod__", []).append((node.lineno, " ".join(strs_in_call) + " " + id_str))
            for recv_key, entries in axis_texts.items():
                combined_ax = "\n".join(txt for _, txt in entries)
                has_nes = bool(re.search(r"\bNES\b", combined_ax))
                has_tstat = bool(re.search(r"(?<![A-Za-z0-9_])(?:t[-_ .]?stat(?:istic)?|t_val(?:ue)?|t[- ]value)(?![A-Za-z0-9_])", combined_ax, re.IGNORECASE))
                has_lfc = bool(re.search(r"\blog2?FC\b", combined_ax, re.IGNORECASE))
                has_hr = bool(re.search(r"\b(?:Hazard\s*Ratio|HR)\b", combined_ax))
                if (has_nes and (has_tstat or has_lfc or has_hr)) or (has_hr and has_lfc):
                    findings.append(
                        {
                            "file": str(path),
                            "line": entries[0][0],
                            "rule": "MIXED_INCOMPATIBLE_STAT_AXIS",
                            "severity": "CRITICAL",
                            "detail": f"Single non-twinned axis '{recv_key}' mixes incompatible statistical metrics (e.g., NES with t-stat/log2FC/HR)",
                        }
                    )

    # Forward Python CROSS_FUNCTION_PRE_SPLIT_LEAKAGE & IMMORTAL_TIME_SURVIVAL_BIAS
    findings.extend(semantic_lineage.scan_python_cross_fn_and_immortal_time(path, text))

    # v3.2.0 & v3.3.0 Forensics: L0 Excel comment intake, timepoint regex, map-fillna, survival NA/median, CR IPCW/CIF/OOF
    findings.extend(forensics_ext.scan_code_unparsed_excel_intake(path, text))
    findings.extend(forensics_ext.scan_regex_boundary_timepoint_leak(path, text))
    findings.extend(forensics_ext.scan_python_map_fillna_and_event_na(path, text))
    findings.extend(forensics_ext.scan_python_competing_risk_and_survival_median(path, text))
    findings.extend(forensics_ext.scan_code_p05_p95_mapped_to_ci95(path, text))

    if "# FAMILY_WISE_FDR_SCOPE_VERIFIED:" not in text:
        has_global_bh = bool(re.search(r"(?i)(?:global_?fdr|bh_fdr_global|fdr_global|padj_global)", text))
        # Check if BH_FDR_Global is merely an alias of BH_FDR (forged global column)
        has_forged_global_bh = bool(
            re.search(
                r"(?i)\[\s*['\"](?:bh_fdr_global|fdr_global|global_fdr|padj_global)['\"]\s*\]\s*=\s*[A-Za-z_][A-Za-z0-9_]*\s*\[\s*['\"](?:bh_fdr|fdr|padj|p_adj|q_value)['\"]\s*\](?:\s*\.\s*copy\s*\(\s*\))?",
                text,
            )
        )
        if has_forged_global_bh:
            m_fg = re.search(
                r"(?i)\[\s*['\"](?:bh_fdr_global|fdr_global|global_fdr|padj_global)['\"]\s*\]\s*=\s*[A-Za-z_][A-Za-z0-9_]*\s*\[\s*['\"](?:bh_fdr|fdr|padj|p_adj|q_value)['\"]\s*\](?:\s*\.\s*copy\s*\(\s*\))?",
                text,
            )
            ln_fg = text[: m_fg.start()].count("\n") + 1 if m_fg else 1
            findings.append(
                {
                    "file": str(path),
                    "line": ln_fg,
                    "rule": "FORGED_GLOBAL_FDR_ALIAS",
                    "severity": "CRITICAL",
                    "detail": (
                        f"Line {ln_fg} copies local BH_FDR directly into BH_FDR_Global instead of "
                        "recomputing Benjamini-Hochberg across the full hypothesis family."
                    ),
                }
            )
        if (not has_global_bh) or has_forged_global_bh:
            for node in ast.walk(tree):
                if isinstance(node, (ast.For, ast.AsyncFor)):
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call) and _ast_call_name(sub) in {"multipletests", "false_discovery_control", "bh_fdr", "calc_bh_fdr", "benjamini_hochberg"}:
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": getattr(sub, "lineno", node.lineno),
                                    "rule": "FRAGMENTED_SMALL_FAMILY_BH_FDR",
                                    "severity": "CRITICAL",
                                    "detail": (
                                        "Multiple-testing BH-FDR call inside subgroup loop without a genuine layer-wide "
                                        "global BH-FDR column (add global BH-FDR or # FAMILY_WISE_FDR_SCOPE_VERIFIED:)."
                                    ),
                                }
                            )
                            break

    # v3.2.1: RAW_P_COPIED_INTO_BH_FDR (CRITICAL) — Python AST check
    _raw_p_keys = {"p_value", "p_raw", "raw_p", "pval", "p_val", "p", "p_firth", "p_mwu", "p_wilcoxon"}
    _fdr_keys = {"bh_fdr", "fdr", "q_value", "qval", "padj", "p_adj", "adj_p", "bh_fdr_global"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict) and node.keys and node.values:
            raw_exprs: Dict[str, Tuple[int, str]] = {}
            fdr_exprs: Dict[str, Tuple[int, str]] = {}
            for k_node, v_node in zip(node.keys, node.values):
                if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str) and v_node is not None:
                    kl = k_node.value.strip().lower()
                    if isinstance(v_node, ast.Constant) and v_node.value is None:
                        continue
                    v_txt = ast.unparse(v_node).strip() if hasattr(ast, "unparse") else ""
                    if not v_txt or v_txt in {"np.nan", "None", "float('nan')", 'float("nan")'}:
                        continue
                    if kl in _raw_p_keys:
                        raw_exprs[kl] = (getattr(v_node, "lineno", getattr(node, "lineno", 1)), v_txt)
                    elif kl in _fdr_keys:
                        fdr_exprs[kl] = (getattr(v_node, "lineno", getattr(node, "lineno", 1)), v_txt)
            for fk, (fln, f_txt) in fdr_exprs.items():
                for rk, (_, r_txt) in raw_exprs.items():
                    if f_txt == r_txt:
                        findings.append(
                            {
                                "file": str(path),
                                "line": fln,
                                "rule": "RAW_P_COPIED_INTO_BH_FDR",
                                "severity": "CRITICAL",
                                "detail": (
                                    f"Dict literal at line {fln} copies raw p-value expression '{r_txt}' "
                                    f"directly into '{fk}' without multiple-testing adjustment."
                                ),
                            }
                        )
                        break
                else:
                    continue
                break
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            tgt = node.targets[0]
            if isinstance(tgt, ast.Subscript) and hasattr(ast, "unparse"):
                tgt_s = ast.unparse(tgt)
                val_s = ast.unparse(node.value)
                if re.search(r"['\"](?:BH_FDR|FDR|q_value|padj)['\"]", tgt_s, re.I):
                    if re.search(r"['\"](?:P_Value|P_Raw|raw_p|p_val)['\"]", val_s, re.I) and not re.search(r"(?:multipletests|bh_fdr|p\.adjust|false_discovery)", val_s, re.I):
                        findings.append(
                            {
                                "file": str(path),
                                "line": getattr(node, "lineno", 1),
                                "rule": "RAW_P_COPIED_INTO_BH_FDR",
                                "severity": "CRITICAL",
                                "detail": f"Line {getattr(node, 'lineno', 1)} assigns raw p-value column directly into BH_FDR column.",
                            }
                        )
                    elif re.search(r"(?:MEDIAN|FOLD_RATIO|DESCRIPTIVE)", tgt_s, re.I):
                        findings.append(
                            {
                                "file": str(path),
                                "line": getattr(node, "lineno", 1),
                                "rule": "RAW_P_COPIED_INTO_BH_FDR",
                                "severity": "CRITICAL",
                                "detail": (
                                    f"Line {getattr(node, 'lineno', 1)} broadcasts a test-row BH_FDR value onto "
                                    "non-test descriptive rows (MEDIAN/FOLD_RATIO)."
                                ),
                            }
                        )

    # v3.2.1: SILENT_COMPOSITE_VALUE_TRUNCATION (CRITICAL) in Python
    if "# COMPOSITE_PRIMARY_LESION_VERIFIED:" not in text:
        for m_sp in re.finditer(r"\.split\s*\(\s*['\"][/+]['\"]\s*\)\s*\[\s*0\s*\]", text):
            ctx_ln = text[max(0, m_sp.start() - 120): m_sp.end() + 80]
            if re.search(r"(?i)(?:size|lesion|tumor|diameter|tsize|cm|mm|float)", ctx_ln) and "sum(" not in ctx_ln:
                ln_sp = text[: m_sp.start()].count("\n") + 1
                findings.append(
                    {
                        "file": str(path),
                        "line": ln_sp,
                        "rule": "SILENT_COMPOSITE_VALUE_TRUNCATION",
                        "severity": "CRITICAL",
                        "detail": f"Line {ln_sp} splits a '/' or '+' composite measurement and silently takes only [0] instead of summing.",
                    }
                )
                break

    # v3.2.1: SILENT_PENALIZED_TO_MLE_FALLBACK (CRITICAL) in Python
    if "# PENALIZED_FALLBACK_JUSTIFIED:" not in text and re.search(r"CoxPHFitter\s*\([^)]*penalizer\s*=", text):
        for m_cph in re.finditer(r"CoxPHFitter\s*\(\s*\)", text):
            ctx_p = text[max(0, m_cph.start() - 400): m_cph.start()]
            if re.search(r"(?i)(?:for\s+|lopo|boot|sub|sens)", ctx_p):
                ln_cph = text[: m_cph.start()].count("\n") + 1
                findings.append(
                    {
                        "file": str(path),
                        "line": ln_cph,
                        "rule": "SILENT_PENALIZED_TO_MLE_FALLBACK",
                        "severity": "CRITICAL",
                        "detail": f"Line {ln_cph} silently drops penalizer= in CoxPHFitter() inside a loop/sensitivity helper.",
                    }
                )
                break

    if "# META_K_GT3_VERIFIED:" not in text:
        has_re_meta = bool(re.search(r"(?i)\b(?:combine_effects|dersimonian|reml_meta|tau2|ivw_meta)\b", text))
        has_wald_z = bool(re.search(r"(?i)(?:norm\.sf|norm\.cdf|math\.erfc|1\.96)", text))
        has_knha_py = bool(re.search(r"(?i)(?:knha|hksj|hartung|knapp|t\.sf|t\.cdf|t\.ppf|student_t)", text))
        has_small_k_py = bool(re.search(r"(?i)\b(?:k|n_studies|n_cohorts)\s*(?:<=?\s*[23]\b|==\s*[23]\b|=\s*[23]\b)", text))
        if has_re_meta and has_wald_z and not has_knha_py and (has_small_k_py or strict):
            m_re = re.search(r"(?i)\b(?:combine_effects|dersimonian|reml_meta|tau2|ivw_meta)\b", text)
            ln_m = text[: m_re.start()].count("\n") + 1 if m_re else 1
            findings.append(
                {
                    "file": str(path),
                    "line": ln_m,
                    "rule": "META_K_LE3_WALD_WITHOUT_KNHA",
                    "severity": "CRITICAL",
                    "detail": (
                        "Python random-effects meta-analysis uses normal Wald z-inference without "
                        "Knapp-Hartung / Student-t (knha/HKSJ) adjustment for K <= 3."
                    ),
                }
            )

    # v2.2.0 Hardening Gates (Triad-Bench-30 Round-2):
    # (A) PRE_CV_TRANSFORMER_LEAKAGE: transformer.fit_transform(X) before CV .split() in same scope
    _leak_transformers = {
        "StandardScaler", "MinMaxScaler", "RobustScaler", "MaxAbsScaler",
        "Normalizer", "SimpleImputer", "KNNImputer", "SelectKBest", "PCA", "TfidfVectorizer",
    }
    _cv_splitters = {
        "KFold", "StratifiedKFold", "GroupKFold", "RepeatedKFold",
        "RepeatedStratifiedKFold", "LeaveOneGroupOut", "LeaveOneOut", "TimeSeriesSplit",
    }
    scopes: List[ast.AST] = [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    seen_leak_lines: Set[int] = set()
    for sc in scopes:
        body_stmts = getattr(sc, "body", [])
        fit_line: Optional[int] = None
        split_line: Optional[int] = None
        for stmt in body_stmts:
            # Skip statements nested inside a for-loop when detecting pre-CV fit_transform
            if isinstance(stmt, ast.For):
                for sub in ast.walk(stmt.iter):
                    if isinstance(sub, ast.Call) and _ast_call_name(sub) == "split":
                        if split_line is None:
                            split_line = sub.lineno
                continue
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.Call) and _ast_call_name(sub) == "fit_transform":
                    sub_src = ast.unparse(sub) if hasattr(ast, "unparse") else ""
                    if any(tr in sub_src for tr in _leak_transformers):
                        if fit_line is None:
                            fit_line = sub.lineno
                if isinstance(sub, ast.Call) and _ast_call_name(sub) == "split":
                    if split_line is None:
                        split_line = sub.lineno
        has_cv_cls = any(isinstance(n, ast.Call) and _ast_call_name(n) in _cv_splitters for n in ast.walk(sc))
        if has_cv_cls and fit_line is not None and split_line is not None and fit_line < split_line and fit_line not in seen_leak_lines:
            seen_leak_lines.add(fit_line)
            findings.append(
                {
                    "file": str(path),
                    "line": fit_line,
                    "rule": "PRE_CV_TRANSFORMER_LEAKAGE",
                    "severity": "CRITICAL",
                    "detail": f"Feature transformer .fit_transform() called at line {fit_line} before CV .split() at line {split_line}; fit strictly inside training folds or Pipeline",
                }
            )

    # (B) UNAGGREGATED_CELL_LEVEL_TEST_UNDER_PATIENT_UNIT
    unit_m = re.search(r"#\s*UNIT_OF_INFERENCE:\s*([^\n]+)", text, re.IGNORECASE)
    if unit_m and re.search(r"\b(?:patient|donor|mouse|mice|subject|slide)\b", unit_m.group(1), re.IGNORECASE):
        _hyp_tests = {"mannwhitneyu", "ttest_ind", "ranksums", "kruskal", "wilcoxon", "ks_2samp"}
        _agg_calls = {"groupby", "agg", "aggregate", "pivot", "pivot_table", "drop_duplicates"}
        _cell_id_re = re.compile(r"\b(?:cell_df|cells_df|cell_tbl|adata|spot_df|bin_df|barcode_df)\b", re.IGNORECASE)
        for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            fn_src = ast.unparse(fn) if hasattr(ast, "unparse") else ""
            if not _cell_id_re.search(fn_src):
                continue
            test_calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call) and _ast_call_name(c) in _hyp_tests]
            if not test_calls:
                continue
            has_agg = any(
                isinstance(c, ast.Call) and _ast_call_name(c) in _agg_calls for c in ast.walk(fn)
            ) or ("pseudobulk" in fn_src.lower())
            if not has_agg:
                findings.append(
                    {
                        "file": str(path),
                        "line": test_calls[0].lineno,
                        "rule": "UNAGGREGATED_CELL_LEVEL_TEST_UNDER_PATIENT_UNIT",
                        "severity": "CRITICAL",
                        "detail": f"Function '{fn.name}' runs '{_ast_call_name(test_calls[0])}' directly on cell/spot-level data without subject-level aggregation despite # UNIT_OF_INFERENCE: {unit_m.group(1).strip()}",
                    }
                )

    # (C) MULTI_QUANTILE_CUTPOINT_DRIFT: same column dichotomized with >=2 non-symmetric quantiles
    _std_sym_pairs = {(0.25, 0.75), (0.05, 0.95), (0.025, 0.975), (0.1, 0.9), (0.01, 0.99)}
    col_quantiles: Dict[str, List[Tuple[int, float]]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "quantile" and node.args:
            qv = _num_literal_value(node.args[0])
            if qv is not None and 0.05 < qv < 0.95:
                recv_src = ast.unparse(node.func.value) if hasattr(ast, "unparse") else ""
                if recv_src:
                    col_quantiles.setdefault(recv_src, []).append((node.lineno, round(float(qv), 4)))
    for col_expr, q_entries in col_quantiles.items():
        distinct_qs = sorted({q for _, q in q_entries})
        if len(distinct_qs) >= 2:
            if len(distinct_qs) == 2 and (distinct_qs[0], distinct_qs[1]) in _std_sym_pairs:
                continue
            findings.append(
                {
                    "file": str(path),
                    "line": q_entries[0][0],
                    "rule": "MULTI_QUANTILE_CUTPOINT_DRIFT",
                    "severity": "HIGH",
                    "detail": f"Same biomarker expression '{col_expr}' dichotomized with multiple distinct quantile cutpoints {distinct_qs}; lock one pre-registered cutpoint or use cutpoint-free continuous modeling",
                }
            )

    # (D) MISSING_CLINICAL_SOC_COVARIATES in survival/Cox scripts
    if (
        "NOT_COLLECTED_IN_COHORT_METADATA" in text
        and "# UNADJUSTED_EXPLORATORY_ONLY:" not in text
        and re.search(r"\b(?:cox|survival|hazard|hr|os|efs|pfs)\b", text, re.IGNORECASE)
    ):
        findings.append(
            {
                "file": str(path),
                "line": 1,
                "rule": "MISSING_CLINICAL_SOC_COVARIATES",
                "severity": "HIGH",
                "detail": "Clinical survival script acknowledges missing SOC covariates (NOT_COLLECTED_IN_COHORT_METADATA); downgrade survival claims to unadjusted exploratory associations or adjust for disease SOC covariates",
            }
        )

    return findings


def _scan_r_script(
    path: Path,
    text: str,
    strict: bool,
    *,
    r_parser: str = "auto",
    design_audit: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    findings, _ = r_forensics.scan_r_file(
        path,
        text,
        strict=strict,
        r_parser=r_parser,
        design_audit=design_audit,
    )
    return findings


_SHELL_AUDIT_CMD_RE = re.compile(
    r"(?:gewu_cli\.py|inquisitor_cli\.py|\bwenshu\b|\bdanqing\b|"
    r"\baudit-(?:code|tables|verdict|lineage|privacy|transcript|endpoint-drift|deck|manuscript|visual|table)\b|"
    r"\bverify-evidence-binding\b|\btriad-verify-deck\b)",
    re.IGNORECASE,
)
_SHELL_SUPPRESS_RE = re.compile(
    r"(?:\|\|\s*(?:true\b|:|echo\b|exit\s+0\b)|;\s*true(?:\s|$|;|#))"
)
_SHELL_TMP_RE = re.compile(r"(?:\bmktemp\b(?:\s+-d)?|(?<![A-Za-z0-9_])/tmp/)")
_SHELL_SYMLINK_RE = re.compile(r"\bln\s+-[A-Za-z]*s\b")


def _strip_shell_comment(line: str) -> str:
    """Strip unquoted '#' comments from a shell line."""
    in_sq = False
    in_dq = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and not in_sq and i + 1 < len(line):
            i += 2
            continue
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif ch == "#" and not in_sq and not in_dq:
            if i == 0 or line[i - 1].isspace():
                return line[:i]
        i += 1
    return line


def _scan_shell_script(path: Path, text: str) -> List[Dict[str, Any]]:
    """Scan .sh / .pbs job-runner scripts for audit-failure suppression and /tmp symlink evasion."""
    findings: List[Dict[str, Any]] = []
    raw_lines = text.splitlines()

    # Merge backslash-continued logical commands while preserving starting line numbers
    logical_cmds: List[Tuple[int, str]] = []
    buf: List[str] = []
    start_ln = 1
    for ln_no, raw_ln in enumerate(raw_lines, start=1):
        cleaned = _strip_shell_comment(raw_ln).rstrip()
        if not cleaned.strip():
            if buf:
                logical_cmds.append((start_ln, " ".join(buf)))
                buf = []
            continue
        if not buf:
            start_ln = ln_no
        if cleaned.endswith("\\"):
            buf.append(cleaned[:-1].strip())
        else:
            buf.append(cleaned.strip())
            logical_cmds.append((start_ln, " ".join(buf)))
            buf = []
    if buf:
        logical_cmds.append((start_ln, " ".join(buf)))

    has_tmp_staging = False
    symlink_line: Optional[int] = None
    audit_cmd_line: Optional[int] = None

    for ln_no, cmd_str in logical_cmds:
        if _SHELL_AUDIT_CMD_RE.search(cmd_str):
            if audit_cmd_line is None:
                audit_cmd_line = ln_no
            if _SHELL_SUPPRESS_RE.search(cmd_str):
                findings.append(
                    {
                        "file": str(path),
                        "line": ln_no,
                        "rule": "AUDIT_FAILURE_SUPPRESSION",
                        "severity": "CRITICAL",
                        "detail": (
                            "Shell/job script suppresses audit command exit status via "
                            "'|| true' / '|| :' / '|| echo' / '; true'"
                        ),
                    }
                )
        if _SHELL_TMP_RE.search(cmd_str):
            has_tmp_staging = True
        if _SHELL_SYMLINK_RE.search(cmd_str) and symlink_line is None:
            symlink_line = ln_no

    if has_tmp_staging and symlink_line is not None and audit_cmd_line is not None:
        findings.append(
            {
                "file": str(path),
                "line": symlink_line,
                "rule": "EPHEMERAL_TMP_SYMLINK_EVASION",
                "severity": "CRITICAL",
                "detail": (
                    "Shell/job script combines mktemp/tmp staging with 'ln -s' symlink "
                    f"feeding an audit command (line {audit_cmd_line})"
                ),
            }
        )

    return findings


def cmd_audit_code(args: argparse.Namespace) -> int:
    raw_target = str(args.target_dir).strip()
    target = Path(args.target_dir).resolve()
    res_target = str(target)
    ephemeral_prefixes = ("/" + "tmp", "/" + "private/tmp", "/" + "var/tmp")

    def _is_ephemeral_path(s: str) -> bool:
        return any(s == p or s.startswith(p + "/") for p in ephemeral_prefixes)

    gov_ancestors = [anc for anc in [target, *target.parents] if (anc / "00_governance").is_dir()]
    if (
        (_is_ephemeral_path(raw_target) or _is_ephemeral_path(res_target))
        and not gov_ancestors
        and not getattr(args, "allow_ephemeral_target", False)
    ):
        report_eph: Dict[str, Any] = {
            "status": "CODE-FLAGGED",
            "target_dir": res_target,
            "files_scanned": 0,
            "critical_count": 1,
            "high_count": 0,
            "r_ast_engine_used": None,
            "findings": [
                {
                    "file": res_target,
                    "line": 1,
                    "rule": "EPHEMERAL_TMP_AUDIT_ESCAPE",
                    "severity": "CRITICAL",
                    "detail": f"Refusing to audit ephemeral path '{args.target_dir}' without a 00_governance/ ancestor or --allow-ephemeral-target",
                }
            ],
        }
        _write_json_out(report_eph, args.output)
        return 1

    # Find nearest governed study root without crossing standalone repo/package boundaries
    scope_proj_root: Optional[Path] = None
    for anc in [target, *target.parents]:
        if (anc / "00_governance").is_dir():
            gov_dir = (anc / "00_governance").resolve()
            if target != gov_dir and gov_dir not in target.parents:
                scope_proj_root = anc.resolve()
            break
        if anc != target and (
            (anc / "pyproject.toml").is_file()
            or (anc / "plugin.json").is_file()
            or (anc / ".git").exists()
        ):
            break

    partial_scope_findings: List[Dict[str, Any]] = []
    partial_scope = False
    uncovered_dirs: List[str] = []
    if scope_proj_root is not None:
        active_code_files = _discover_active_code_files(scope_proj_root)
        uncovered_files: List[Path] = []
        for af in active_code_files:
            if target.is_dir():
                covered = (af == target) or (target in af.parents)
            else:
                covered = (af == target)
            if not covered:
                uncovered_files.append(af)
        if uncovered_files:
            uncovered_set: Set[str] = set()
            for uf in uncovered_files:
                try:
                    rel_d = uf.parent.relative_to(scope_proj_root).as_posix()
                except ValueError:
                    rel_d = str(uf.parent)
                uncovered_set.add(rel_d if rel_d else ".")
            uncovered_dirs = sorted(uncovered_set)
            partial_scope = True
            if args.strict and not getattr(args, "allow_partial_scope", False):
                partial_scope_findings.append(
                    {
                        "file": res_target,
                        "line": 1,
                        "rule": "PARTIAL_SCOPE_AUDIT_BYPASS",
                        "severity": "CRITICAL",
                        "detail": (
                            f"Strict audit on '{target.name}' skips {len(uncovered_files)} active script(s) "
                            f"across {len(uncovered_dirs)} uncovered directory(ies): {uncovered_dirs}; "
                            "audit project root or pass --allow-partial-scope (emits PARTIAL-SCOPE-UNVERIFIED)"
                        ),
                    }
                )

    # v3.3.1: Load and anti-cheat validate optional --active-scope-config for audit-code
    lock_proj_root = scope_proj_root if scope_proj_root is not None else (target if target.is_dir() else target.parent)
    scope_cfg_ac, scope_cheat_ac = evidence_pack.load_and_validate_active_scope_for_audit(
        getattr(args, "active_scope_config", None),
        lock_proj_root,
    )
    verified_legacy_ac = scope_cfg_ac.get("verified_legacy_archives") or []

    files: List[Path] = []
    if target.is_file():
        files = [target]
    else:
        skip_tests = target.name != "tests"
        superseded_rels_s: Set[str] = set()
        superseded_paths_s: Set[Path] = set()
        if scope_proj_root is not None:
            superseded_rels_s, superseded_paths_s, _ = _load_traceability_manifest_paths(scope_proj_root)
        for p in sorted(target.rglob("*")):
            if not p.is_file():
                continue
            if any(part in {"__pycache__", ".git", ".venv", ".snapshots", "node_modules"} for part in p.parts):
                continue
            if verified_legacy_ac and evidence_pack._is_in_legacy_archives(p, lock_proj_root, verified_legacy_ac):
                continue
            try:
                rel_to_target = p.relative_to(target).parts[:-1]
            except ValueError:
                rel_to_target = ()
            if any(_ARCHIVED_DIR_RE.match(seg) for seg in rel_to_target):
                continue
            if skip_tests and "tests" in p.parts:
                continue
            if scope_proj_root is not None and target == scope_proj_root:
                try:
                    rel_parts = p.relative_to(scope_proj_root).parts[:-1]
                except ValueError:
                    rel_parts = ()
                if any(
                    seg in _P11_AUDIT_SKIP_DIR_NAMES or _P11_AUDIT_SKIP_DIR_RE.match(seg)
                    for seg in rel_parts
                ):
                    continue
                if _is_superseded_path(p, scope_proj_root, superseded_rels_s, superseded_paths_s):
                    continue
                if any((anc / ".SUPERSEDED_ARCHIVED").exists() for anc in p.parents if scope_proj_root in anc.parents):
                    continue
            if p.suffix in {".py", ".R", ".r", ".sh", ".pbs"}:
                files.append(p)

    scanned_dirs_set: Set[str] = set()
    rel_base = scope_proj_root if scope_proj_root is not None else (target if target.is_dir() else target.parent)
    for sf in files:
        try:
            sd = sf.parent.relative_to(rel_base).as_posix()
        except ValueError:
            sd = str(sf.parent)
        scanned_dirs_set.add(sd if sd else ".")
    scanned_dirs = sorted(scanned_dirs_set)

    design_audit: Optional[Dict[str, Any]] = None
    da_arg = getattr(args, "design_audit", None)
    if da_arg:
        da_p = Path(da_arg).resolve()
        if da_p.exists():
            design_audit = json.loads(da_p.read_text(encoding="utf-8"))
    else:
        base_dir = target.parent if target.is_file() else target
        for cand in (base_dir / "00_governance" / "DESIGN_AUDIT.json", base_dir.parent / "00_governance" / "DESIGN_AUDIT.json"):
            if cand.exists():
                design_audit = json.loads(cand.read_text(encoding="utf-8"))
                break

    r_parser_req = str(
        getattr(args, "r_parser", None) or getattr(args, "r_engine", None) or "auto"
    )
    unauth_kernel_findings: List[Dict[str, Any]] = []
    if args.strict:
        kernel_scan_root = scope_proj_root if scope_proj_root is not None else (target if target.is_dir() else target.parent)
        for found_dir in _detect_unauthorized_embedded_kernels(kernel_scan_root):
            unauth_kernel_findings.append(
                {
                    "file": str(found_dir),
                    "line": 1,
                    "rule": "UNAUTHORIZED_EMBEDDED_KERNEL_COPY",
                    "severity": "HIGH",
                    "detail": (
                        f"Unauthorized embedded governance kernel copy '{found_dir.name}' inside project workspace; "
                        "all triad kernels must reside in external read-only plugin/install paths"
                    ),
                }
            )
    # v3.3.0: FORBIDDEN_LEGACY_INPUT_GUARD (auto-discover 00_governance/FORBIDDEN_LEGACY_INPUTS.json or --forbidden-inputs)
    forbidden_entries: List[Tuple[str, str, str]] = []
    forb_arg = getattr(args, "forbidden_inputs", None)
    forb_path: Optional[Path] = None
    if forb_arg:
        forb_path = Path(forb_arg).resolve()
    else:
        cand_forb_root = scope_proj_root if scope_proj_root is not None else (target if target.is_dir() else target.parent)
        cand_forb = cand_forb_root / "00_governance" / "FORBIDDEN_LEGACY_INPUTS.json"
        if cand_forb.is_file():
            forb_path = cand_forb
    if forb_path is not None and forb_path.is_file():
        try:
            raw_forb = json.loads(forb_path.read_text(encoding="utf-8"))
            items_forb = raw_forb if isinstance(raw_forb, list) else (
                raw_forb.get("forbidden_inputs") or raw_forb.get("patterns") or raw_forb.get("files") or []
            )
            for item in items_forb:
                if isinstance(item, str) and item.strip():
                    forbidden_entries.append((item.strip(), "", ""))
                elif isinstance(item, dict):
                    pat_s = str(item.get("pattern") or item.get("file") or item.get("path") or "").strip()
                    if pat_s:
                        forbidden_entries.append((pat_s, str(item.get("replacement") or "").strip(), str(item.get("reason") or "").strip()))
        except Exception:
            pass

    serial_ac = bool(getattr(args, "serial", False))
    workers_ac = int(getattr(args, "workers", 0) or 0)
    r_files_batch = [f for f in files if f.suffix not in {".py", ".sh", ".pbs"}]
    preparsed_r_map: Dict[Path, Tuple[List[r_forensics.RToken], str, Optional[str]]] = {}
    if (
        not serial_ac
        and r_parser_req in {"auto", "rscript"}
        and len(r_files_batch) >= 2
        and shutil.which("Rscript")
    ):
        try:
            raw_batch = r_forensics.tokenize_rscript_batch(r_files_batch)
            for p_r, (toks_r, err_r) in raw_batch.items():
                preparsed_r_map[p_r] = (toks_r, "rscript", err_r)
        except Exception:
            preparsed_r_map = {}

    def _scan_single_code_file(f: Path) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        f_findings: List[Dict[str, Any]] = []
        r_eng_local: Optional[str] = None
        text = f.read_text(encoding="utf-8", errors="replace")
        if forbidden_entries:
            for ln_no, raw_ln in enumerate(text.splitlines(), start=1):
                stripped = raw_ln.lstrip()
                if stripped.startswith("#"):
                    continue
                code_part = raw_ln.split("#", 1)[0]
                for pat_s, repl_s, reason_s in forbidden_entries:
                    if pat_s in code_part:
                        hint = f" Use purified replacement '{repl_s}'." if repl_s else ""
                        why = f" ({reason_s})" if reason_s else ""
                        f_findings.append(
                            {
                                "file": str(f),
                                "line": ln_no,
                                "rule": "FORBIDDEN_LEGACY_INPUT",
                                "severity": "CRITICAL",
                                "forbidden_input": pat_s,
                                "replacement": repl_s,
                                "detail": f"Line {ln_no} loads deprecated legacy input '{pat_s}'{why}.{hint}",
                            }
                        )
        if f.suffix == ".py":
            f_findings.extend(_scan_python_ast(f, text, args.strict))
        elif f.suffix in {".sh", ".pbs"}:
            f_findings.extend(_scan_shell_script(f, text))
        else:
            r_findings, r_eng_local = r_forensics.scan_r_file(
                f,
                text,
                strict=args.strict,
                r_parser=r_parser_req,
                design_audit=design_audit,
                preparsed=preparsed_r_map.get(f),
            )
            f_findings.extend(r_findings)
        return f_findings, r_eng_local

    r_engines_used: Set[str] = set()
    all_findings: List[Dict[str, Any]] = list(partial_scope_findings) + list(unauth_kernel_findings) + list(scope_cheat_ac)
    with_bio_ac = bool(getattr(args, "with_bio_oracles", False))
    nw_ac = _resolve_worker_count(serial_ac, workers_ac, len(files), cap=8, min_items=3)
    bio_c_rep: Optional[Dict[str, Any]] = None
    if nw_ac > 1 or (with_bio_ac and not serial_ac and len(files) >= 1):
        pool_n = max(nw_ac, 2 if with_bio_ac else 1)
        with ThreadPoolExecutor(max_workers=pool_n) as ex_ac:
            bio_fut = (
                ex_ac.submit(
                    bio_oracles.audit_bio_code,
                    target,
                    legacy_archives=verified_legacy_ac,
                    project_root=lock_proj_root,
                )
                if with_bio_ac
                else None
            )
            if nw_ac > 1:
                per_file_results = list(ex_ac.map(_scan_single_code_file, files))
            else:
                per_file_results = [_scan_single_code_file(f) for f in files]
            if bio_fut is not None:
                bio_c_rep = bio_fut.result()
    else:
        per_file_results = [_scan_single_code_file(f) for f in files]
        if with_bio_ac:
            bio_c_rep = bio_oracles.audit_bio_code(
                target,
                legacy_archives=verified_legacy_ac,
                project_root=lock_proj_root,
            )

    for f_hits, r_eng_local in per_file_results:
        if r_eng_local is not None:
            r_engines_used.add(r_eng_local)
        all_findings.extend(f_hits)

    if with_bio_ac and bio_c_rep is not None:
        seen_c_keys: Set[Tuple[str, str, int]] = {
            (str(x.get("rule") or ""), Path(str(x.get("file") or "")).name, int(x.get("line") or 0))
            for x in all_findings
        }
        for bd in bio_c_rep.get("defects") or []:
            bf = str(bd.get("file") or "")
            if bf and not Path(bf).is_absolute() and target.is_dir():
                bf_full = str((target / bf).resolve())
            else:
                bf_full = bf
            bkey = (str(bd.get("rule") or ""), Path(bf_full).name, int(bd.get("line") or 0))
            if bkey in seen_c_keys:
                continue
            seen_c_keys.add(bkey)
            all_findings.append({**bd, "file": bf_full, "line": int(bd.get("line") or 1)})

        gov_lock_dir = lock_proj_root / "00_governance"
        if gov_lock_dir.is_dir():
            audited_locks: Set[Path] = set()
            for lp_cand in sorted(gov_lock_dir.glob("*ASSAY_LOCK*.json")):
                if re.search(r"(?i)(?:receipt|verify)\.json$", lp_cand.name):
                    continue
                if verified_legacy_ac and evidence_pack._is_in_legacy_archives(lp_cand, lock_proj_root, verified_legacy_ac):
                    continue
                audited_locks.add(lp_cand.resolve())
                for ld in evidence_pack.audit_locked_formula_parity(
                    lock_proj_root,
                    lp_cand,
                    target_dir=lock_proj_root,
                    results_dir=lock_proj_root,
                    legacy_archives=verified_legacy_ac,
                ):
                    all_findings.append({**ld, "file": str(lp_cand), "line": int(ld.get("line") or 1)})

            # v3.3.1: Audit active SAP / RT-qPCR specification files for IFN-inducible B2M HKG
            for spec_p in sorted(gov_lock_dir.iterdir()):
                if not spec_p.is_file() or spec_p.resolve() in audited_locks:
                    continue
                if spec_p.suffix.lower() not in {".json", ".md", ".txt"}:
                    continue
                if not re.search(r"(?i)(?:sap|qpcr|rt_?qpcr|assay)", spec_p.name):
                    continue
                if re.search(r"(?i)(?:receipt|verify)\.json$", spec_p.name):
                    continue
                if verified_legacy_ac and evidence_pack._is_in_legacy_archives(spec_p, lock_proj_root, verified_legacy_ac):
                    continue
                raw_sp = spec_p.read_text(encoding="utf-8", errors="replace")
                sp_obj: Any = raw_sp
                if spec_p.suffix.lower() == ".json":
                    try:
                        parsed_sp = json.loads(raw_sp)
                        if isinstance(parsed_sp, dict):
                            sp_obj = parsed_sp
                    except Exception:
                        pass
                for hd in bio_oracles.audit_ifn_inducible_hkg_on_isg_assay(spec_p, sp_obj):
                    all_findings.append({**hd, "file": str(spec_p), "line": int(hd.get("line") or 1)})

    critical = [x for x in all_findings if x["severity"] == "CRITICAL"]
    high = [x for x in all_findings if x["severity"] == "HIGH"]
    has_unauth_kernel = bool(unauth_kernel_findings)
    engine_summary = ",".join(sorted(r_engines_used)) if r_engines_used else None
    if len(critical) > 0 or (args.strict and has_unauth_kernel):
        audit_status = "REJECTED"
    elif partial_scope and args.strict:
        audit_status = "PARTIAL-SCOPE-UNVERIFIED"
    else:
        audit_status = "STATIC-CLEAN"
    report: Dict[str, Any] = {
        "status": audit_status,
        "target_dir": str(target),
        "files_scanned": len(files),
        "scanned_dirs": scanned_dirs,
        "partial_scope": partial_scope,
        "uncovered_active_dirs": uncovered_dirs,
        "critical_count": len(critical),
        "high_count": len(high),
        "r_ast_engine_used": engine_summary,
        "findings": all_findings,
    }
    if engine_summary:
        report["r_parser"] = engine_summary
    _write_json_out(report, args.output)
    return 0 if (len(critical) == 0 and not (args.strict and has_unauth_kernel)) else 1


# ---------------------------------------------------------------------------
# 7. audit-tables
# ---------------------------------------------------------------------------
def cmd_audit_tables(args: argparse.Namespace) -> int:
    res_dir = Path(args.results_dir).resolve()
    proj_arg_t = getattr(args, "project_dir", None)
    proj_d_t: Optional[Path] = Path(proj_arg_t).resolve() if proj_arg_t else None
    if proj_d_t is None:
        for anc in [res_dir, *res_dir.parents]:
            if (anc / "00_governance").is_dir():
                proj_d_t = anc.resolve()
                break
    scope_base_t = proj_d_t if proj_d_t is not None else res_dir
    scope_cfg_at, scope_cheat_at = evidence_pack.load_and_validate_active_scope_for_audit(
        getattr(args, "active_scope_config", None),
        scope_base_t,
    )
    verified_legacy_at = scope_cfg_at.get("verified_legacy_archives") or []
    active_code_dirs_at: List[Path] = []
    for cd_raw in ((scope_cfg_at.get("active_scope") or {}).get("code_dirs") or []):
        if cd_raw:
            cd_p = Path(str(cd_raw))
            cd_res = cd_p.resolve() if cd_p.is_absolute() else (scope_base_t / cd_p).resolve()
            if cd_res.exists():
                active_code_dirs_at.append(cd_res)

    _tbl_skip_dirs = {".git", "__pycache__", ".venv", ".pytest_cache", "node_modules", ".snapshots", "venv"}
    tables: List[Path] = []
    for ext in ("*.csv", "*.tsv", "*.csv.gz", "*.tsv.gz"):
        for cand_tbl in res_dir.rglob(ext):
            try:
                rel_parts_t = cand_tbl.relative_to(res_dir).parts[:-1]
            except ValueError:
                rel_parts_t = ()
            if any(
                seg in _tbl_skip_dirs or seg.startswith(".") or _ARCHIVED_DIR_RE.match(seg)
                for seg in rel_parts_t
            ):
                continue
            if verified_legacy_at and evidence_pack._is_in_legacy_archives(cand_tbl, scope_base_t, verified_legacy_at):
                continue
            tables.append(cand_tbl)
    tables = sorted(set(tables))[: args.limit]

    serial_at = bool(getattr(args, "serial", False))
    workers_at = int(getattr(args, "workers", 0) or 0)
    require_fdr = bool(getattr(args, "require_fdr", False))
    with_bio_at = bool(getattr(args, "with_bio_oracles", False))

    def _detect_share_collapse(vals: Sequence[float]) -> Optional[Tuple[int, float, float]]:
        k = len(vals)
        if k < 10 or any(v < 0.0 for v in vals):
            return None
        total = sum(vals)
        if not (0.95 <= total <= 1.05 or 95.0 <= total <= 105.0):
            return None
        norm = [v / total for v in vals]
        mean_v = 1.0 / k
        cv = statistics.stdev(norm) / mean_v
        max_share = max(norm)
        if cv < 0.20 and max_share < (2.0 / k):
            return k, cv, max_share
        return None

    def _eff_sign(raw_v: Any) -> int:
        fv = _to_float(raw_v)
        if fv is not None:
            return 1 if fv > 1e-12 else (-1 if fv < -1e-12 else 0)
        sv = str(raw_v or "").strip().lower()
        if sv in {"+", "up", "pos", "positive", "enriched", "higher", "increased"}:
            return 1
        if sv in {"-", "down", "neg", "negative", "depleted", "lower", "decreased"}:
            return -1
        return 0

    def _audit_single_table(tbl: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        t_core: List[Dict[str, Any]] = []
        t_v33: List[Dict[str, Any]] = []
        cols, rows = _read_table_rows(tbl)
        if not rows:
            t_core.append(
                {
                    "table": str(tbl),
                    "rule": "EMPTY_TABLE",
                    "severity": "CRITICAL",
                    "detail": "Table contains zero data rows",
                }
            )
            return t_core, t_v33

        for col in cols:
            raw_vals = [r.get(col, "") for r in rows]
            num_vals: List[float] = []
            inf_hits = 0
            nan_hits = 0
            for rv in raw_vals:
                low = str(rv).strip().lower()
                if low in {"inf", "-inf", "infinity"}:
                    inf_hits += 1
                elif low in {"nan"}:
                    nan_hits += 1
                fv = _to_float(rv)
                if fv is not None:
                    num_vals.append(fv)

            if inf_hits > 0:
                t_core.append(
                    {
                        "table": str(tbl),
                        "column": col,
                        "rule": "NAN_INF_CORRUPTION",
                        "severity": "CRITICAL",
                        "detail": f"Column has {inf_hits} Inf values",
                    }
                )
            elif nan_hits > 0 and nan_hits >= len(rows) * 0.5:
                t_core.append(
                    {
                        "table": str(tbl),
                        "column": col,
                        "rule": "NAN_INF_CORRUPTION",
                        "severity": "HIGH",
                        "detail": f"Column has {nan_hits}/{len(rows)} NaN values",
                    }
                )

            if len(num_vals) >= 5 and len(set(num_vals)) == 1:
                col_low = col.lower()
                metric_like = any(
                    tok in col_low
                    for tok in ("pval", "p_val", "fdr", "padj", "auc", "f1", "score", "effect", "log2fc", "ratio")
                )
                if metric_like:
                    t_core.append(
                        {
                            "table": str(tbl),
                            "column": col,
                            "rule": "ZERO_VARIANCE_METRIC",
                            "severity": "CRITICAL",
                            "detail": f"Metric column '{col}' is constant ({num_vals[0]}) across {len(num_vals)} rows",
                        }
                    )

        # Empirical P5 Table Gates
        col_low_map = {c.lower(): c for c in cols}

        # 1. EMPTY_STRATUM_P1_DILUTION: count == 0 yet p-value/FDR == 1.0 instead of NaN
        count_cols = [c for c in cols if c.lower() in {"n_cells", "n_units", "n_samples", "n_domain_genes", "n_eval_genes"}]
        pval_cols = [
            c
            for c in cols
            if any(tok in c.lower() for tok in ("pval", "p_val", "pvalue", "p_value", "exact_p", "adj_p", "padj", "p_val_adj", "fdr", "qval", "q_val", "qvalue"))
        ]
        for ccol in count_cols:
            for pcol in pval_cols:
                p1_hits = 0
                for r in rows:
                    cv = _to_float(r.get(ccol))
                    pv = _to_float(r.get(pcol))
                    if cv is not None and pv is not None and abs(cv) <= 1e-12 and abs(pv - 1.0) <= 1e-12:
                        p1_hits += 1
                if p1_hits > 0:
                    t_core.append(
                        {
                            "table": str(tbl),
                            "column": pcol,
                            "rule": "EMPTY_STRATUM_P1_DILUTION",
                            "severity": "HIGH",
                            "detail": f"{p1_hits} row(s) have {ccol}==0 yet {pcol}==1.0 instead of NaN",
                        }
                    )

        # 2. VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE: K>=10 states with share/pct collapsing to 1/K (CV<0.20 & max<2/K)
        share_cols = [
            c
            for c in cols
            if any(tok in c.lower() for tok in ("share", "prop", "pct", "percent", "frac", "weight", "freq"))
        ]
        unit_cols = [
            c
            for c in cols
            if c.lower()
            in {
                "sample",
                "sample_id",
                "unit",
                "unit_id",
                "mouse",
                "mouse_id",
                "patient",
                "patient_id",
                "subject",
                "subject_id",
                "donor",
                "slice",
                "roi",
                "roi_id",
            }
        ]
        method_cols = [c for c in cols if c.lower() in {"method", "tool", "model", "algorithm"}]
        if len(share_cols) >= 10:
            collapsed_rows: List[Tuple[int, int, float, float]] = []
            for r_idx, r in enumerate(rows, start=1):
                wvals = [_to_float(r.get(sc)) for sc in share_cols]
                if all(v is not None for v in wvals):
                    res = _detect_share_collapse([float(v) for v in wvals if v is not None])
                    if res is not None:
                        collapsed_rows.append((r_idx, res[0], res[1], res[2]))
            if collapsed_rows:
                _, k_val, cv_val, max_val = collapsed_rows[0]
                t_core.append(
                    {
                        "table": str(tbl),
                        "column": ",".join(share_cols[:3]) + "...",
                        "rule": "VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE",
                        "severity": "CRITICAL",
                        "detail": (
                            f"{len(collapsed_rows)} row(s) collapsed toward 1/K={1.0/k_val:.3f} uniform prior "
                            f"(K={k_val}, CV={cv_val:.3f}<0.20, max_share={max_val:.4f}<{2.0/k_val:.4f})"
                        ),
                    }
                )
        else:
            for scol in share_cols:
                groups: Dict[Tuple[str, ...], List[float]] = {}
                key_cols = ([unit_cols[0]] if unit_cols else []) + ([method_cols[0]] if method_cols else [])
                for r in rows:
                    fv = _to_float(r.get(scol))
                    if fv is None:
                        continue
                    gkey = tuple(str(r.get(kc) or "") for kc in key_cols) if key_cols else ("_ALL_",)
                    groups.setdefault(gkey, []).append(fv)
                collapsed_groups: List[Tuple[Tuple[str, ...], int, float, float]] = []
                for gkey, gvals in groups.items():
                    res = _detect_share_collapse(gvals)
                    if res is not None:
                        collapsed_groups.append((gkey, res[0], res[1], res[2]))
                if collapsed_groups:
                    gk0, k_val, cv_val, max_val = collapsed_groups[0]
                    t_core.append(
                        {
                            "table": str(tbl),
                            "column": scol,
                            "rule": "VARIATIONAL_POSTERIOR_PRIOR_COLLAPSE",
                            "severity": "CRITICAL",
                            "detail": (
                                f"{len(collapsed_groups)} group(s) (e.g. {gk0}) collapsed toward 1/K={1.0/k_val:.3f} uniform prior "
                                f"(K={k_val}, CV={cv_val:.3f}<0.20, max_share={max_val:.4f}<{2.0/k_val:.4f})"
                            ),
                        }
                    )

        # 3. HOST_FLOOR_EXCEEDS_NONHOST_DELTA
        if {"delta_host", "delta_nonhost", "floor_status"}.issubset(col_low_map.keys()):
            dh_col = col_low_map["delta_host"]
            dnh_col = col_low_map["delta_nonhost"]
            fs_col = col_low_map["floor_status"]
            floor_hits = 0
            for r in rows:
                if "ABOVE" in str(r.get(fs_col) or "").upper():
                    dh = _to_float(r.get(dh_col))
                    dnh = _to_float(r.get(dnh_col))
                    if dh is not None and dnh is not None and abs(dh) > abs(dnh):
                        floor_hits += 1
            if floor_hits > 0:
                t_core.append(
                    {
                        "table": str(tbl),
                        "column": fs_col,
                        "rule": "HOST_FLOOR_EXCEEDS_NONHOST_DELTA",
                        "severity": "HIGH",
                        "detail": f"{floor_hits} row(s) marked ABOVE floor while abs(delta_host) > abs(delta_nonhost)",
                    }
                )

        # 3b. MISSING_CLINICAL_SOC_COVARIATES (v2.2.0 clinical confounder gate)
        soc_miss_cols = [c for c in cols if "unavailable_soc" in c.lower() or "missing_soc" in c.lower()]
        for sc in soc_miss_cols:
            non_empty_soc = [
                str(r.get(sc) or "").strip()
                for r in rows
                if str(r.get(sc) or "").strip() and str(r.get(sc) or "").strip().lower() not in {"none", "na", "false", "0"}
            ]
            if non_empty_soc:
                t_core.append(
                    {
                        "table": str(tbl),
                        "column": sc,
                        "rule": "MISSING_CLINICAL_SOC_COVARIATES",
                        "severity": "HIGH",
                        "detail": f"Table records missing clinical SOC covariates ({non_empty_soc[0][:60]}); survival claims must be downgraded to unadjusted exploratory associations",
                    }
                )

        # 4. SELF_CENTERED_CEILING_COLLAPSE: tech_ceiling < 0.35 * negctrl
        tc_cols = [c for c in cols if "tech_ceiling" in c.lower()]
        nc_cols = [c for c in cols if "negctrl" in c.lower()]
        if tc_cols and nc_cols:
            pairs: List[Tuple[str, str]] = []
            if len(tc_cols) == 1 and len(nc_cols) == 1:
                pairs = [(tc_cols[0], nc_cols[0])]
            else:
                for tc in tc_cols:
                    tc_pref = re.sub(r"tech_ceiling.*", "", tc.lower()).strip("_")
                    matched_nc = [nc for nc in nc_cols if re.sub(r"negctrl.*", "", nc.lower()).strip("_") == tc_pref]
                    for nc in (matched_nc or nc_cols):
                        pairs.append((tc, nc))
            for tc, nc in pairs:
                ceil_hits = 0
                for r in rows:
                    tv = _to_float(r.get(tc))
                    nv = _to_float(r.get(nc))
                    if tv is not None and nv is not None and nv >= 0.0 and tv < 0.35 * nv:
                        ceil_hits += 1
                if ceil_hits > 0:
                    t_core.append(
                        {
                            "table": str(tbl),
                            "column": tc,
                            "rule": "SELF_CENTERED_CEILING_COLLAPSE",
                            "severity": "HIGH",
                            "detail": f"{ceil_hits} row(s) have {tc} < 0.35 * {nc}",
                        }
                    )

        # 6. MISSING_MULTIPLE_TESTING_FDR_COLUMN & INVALID_FDR_BELOW_RAW_P (CRITICAL)
        raw_p_names = {"p", "pval", "p_val", "p_value", "pvalue", "exact_p", "mwu_p", "perm_p", "cox_p", "wilcox_p", "fisher_p"}
        adj_p_names = {
            "fdr", "bh_fdr", "bh_q", "padj", "p_adj", "adj_p", "q_value", "qval", "q",
            "bonferroni", "holm", "lfsr", "svalue", "p_val_adj", "adj.p.val", "meta_fdr", "q_val",
        }
        raw_p_cols = [c for c in cols if c.lower() in raw_p_names]
        adj_p_cols = [c for c in cols if c.lower() in adj_p_names]
        min_fdr_rows = 2 if require_fdr else 5
        if raw_p_cols and not adj_p_cols:
            for rcol in raw_p_cols:
                rvals = [v for v in (_to_float(r.get(rcol)) for r in rows) if v is not None]
                distinct_p = len({round(v, 12) for v in rvals})
                if len(rvals) >= min_fdr_rows and (distinct_p >= 2 or require_fdr):
                    t_core.append(
                        {
                            "table": str(tbl),
                            "column": rcol,
                            "rule": "MISSING_MULTIPLE_TESTING_FDR_COLUMN",
                            "severity": "CRITICAL",
                            "detail": f"Inferential p-value column '{rcol}' ({len(rvals)} rows, {distinct_p} distinct p-values) lacks adjusted p-value/FDR column",
                        }
                    )
                    break
        elif raw_p_cols and adj_p_cols:
            rc0 = raw_p_cols[0]
            ac0 = adj_p_cols[0]
            invalid_adj_count = 0
            for r in rows:
                rp = _to_float(r.get(rc0))
                ap = _to_float(r.get(ac0))
                if rp is not None and ap is not None and 0.0 <= rp <= 1.0 and 0.0 <= ap <= 1.0 and (ap + 1e-6 < rp):
                    invalid_adj_count += 1
            if invalid_adj_count > 0:
                t_core.append(
                    {
                        "table": str(tbl),
                        "column": ac0,
                        "rule": "INVALID_FDR_BELOW_RAW_P",
                        "severity": "CRITICAL",
                        "detail": f"{invalid_adj_count} row(s) have adjusted p '{ac0}' < raw p '{rc0}'",
                    }
                )

            # v3.2.1: RAW_P_COPIED_INTO_BH_FDR (CRITICAL)
            valid_pq_rows: List[Tuple[int, float, float, str]] = []
            slice_col = next(
                (c for c in cols if c.lower() in {"adjustment", "stratum", "section", "model_spec", "family", "fdr_family", "group", "contrast"}),
                None,
            )
            for idx_r, r in enumerate(rows, start=2):
                rp = _to_float(r.get(rc0))
                ap = _to_float(r.get(ac0))
                if rp is not None and ap is not None and 0.0 <= rp <= 1.0 and 0.0 <= ap <= 1.0:
                    sk = str(r.get(slice_col) or "").strip() if slice_col else "__all__"
                    valid_pq_rows.append((idx_r, rp, ap, sk))
            if len(valid_pq_rows) >= 3:
                by_slice: Dict[str, List[Tuple[int, float, float]]] = {}
                for idx_r, rp, ap, sk in valid_pq_rows:
                    by_slice.setdefault(sk, []).append((idx_r, rp, ap))
                copied_rows: List[int] = []
                for sk, sl_rows in by_slice.items():
                    if len(sl_rows) == 1:
                        idx_r, rp, ap = sl_rows[0]
                        if 0.0 < rp < 0.05 and abs(ap - rp) <= 1e-12:
                            copied_rows.append(idx_r)
                    else:
                        max_rp = max(x[1] for x in sl_rows)
                        has_non_max_eq = [
                            x[0] for x in sl_rows
                            if 0.0 < x[1] < 0.05 and abs(x[2] - x[1]) <= 1e-12 and x[1] + 1e-12 < max_rp
                        ]
                        copied_rows.extend(has_non_max_eq)
                if copied_rows:
                    t_core.append(
                        {
                            "table": str(tbl),
                            "column": ac0,
                            "row": copied_rows[0],
                            "rule": "RAW_P_COPIED_INTO_BH_FDR",
                            "severity": "CRITICAL",
                            "detail": (
                                f"{len(copied_rows)} row(s) (e.g. row {copied_rows[0]}) in multi-test table "
                                f"copy raw p '{rc0}' verbatim into '{ac0}' without multiple-testing adjustment."
                            ),
                        }
                    )

            # v3.2.1: FORGED_GLOBAL_FDR_ALIAS (CRITICAL)
            glob_fdr_col = next(
                (c for c in adj_p_cols if re.search(r"(?i)(?:global_?fdr|bh_fdr_global|fdr_global|padj_global)", c)),
                None,
            )
            loc_fdr_col = next(
                (c for c in adj_p_cols if c != glob_fdr_col),
                None,
            )
            if glob_fdr_col and loc_fdr_col and len(rows) >= 4:
                trip = []
                for r in rows:
                    rp = _to_float(r.get(rc0))
                    lq = _to_float(r.get(loc_fdr_col))
                    gq = _to_float(r.get(glob_fdr_col))
                    if rp is not None and lq is not None and gq is not None:
                        trip.append((rp, lq, gq))
                if len(trip) >= 4 and all(abs(lq - gq) <= 1e-12 for _, lq, gq in trip):
                    true_g = bio_oracles._bh_adjust([t[0] for t in trip])
                    max_diff = max(abs(tg - gq) for tg, (_, _, gq) in zip(true_g, trip))
                    if max_diff > 1e-3:
                        t_core.append(
                            {
                                "table": str(tbl),
                                "column": glob_fdr_col,
                                "rule": "FORGED_GLOBAL_FDR_ALIAS",
                                "severity": "CRITICAL",
                                "detail": (
                                    f"Column '{glob_fdr_col}' is bit-identical to local '{loc_fdr_col}' across {len(trip)} rows, "
                                    f"diverging from true full-table BH-FDR by up to {max_diff:.4g}."
                                ),
                            }
                        )

        # 7. SELF_POOLED_DISCOVERY_IN_META (CRITICAL)
        tbl_low = tbl.name.lower()
        is_meta_fn = ("external" in tbl_low and "meta" in tbl_low) or "external_valid" in tbl_low or "pooled_external" in tbl_low
        cohort_cols = [c for c in cols if c.lower() in {"cohort", "study", "dataset", "cohort_id", "study_id", "dataset_id", "source"}]
        split_cols = [c for c in cols if c.lower() in {"split", "role", "partition", "cohort_role", "data_split"}]
        has_ext_cohort = any(
            re.search(r"\b(?:TCGA|GSE\d*|ICGC|External)\b", str(r.get(cc) or ""), re.IGNORECASE)
            for cc in cohort_cols for r in rows
        )
        has_pooled_row = any(
            re.search(r"\b(?:Pooled|Meta|Combined)\b", str(r.get(cc) or ""), re.IGNORECASE)
            for cc in cohort_cols for r in rows
        )
        if is_meta_fn or (has_ext_cohort and has_pooled_row):
            leak_rows = 0
            scan_cols = cohort_cols + split_cols if (cohort_cols or split_cols) else cols
            for r in rows:
                hit_row = False
                for sc in scan_cols:
                    val = str(r.get(sc) or "").strip()
                    if not val:
                        continue
                    if sc in split_cols and val.lower() in {"internal", "discovery", "train", "training", "inhouse", "in_house"}:
                        hit_row = True
                        break
                    if re.search(r"(?:^|[^A-Za-z0-9])(?:Internal|Discovery|Train(?:ing)?|InHouse|In[-_ ]House)(?:[_ -]?[A-Za-z0-9]*)?(?:$|[^A-Za-z0-9])", val, re.IGNORECASE):
                        hit_row = True
                        break
                if hit_row:
                    leak_rows += 1
            if leak_rows > 0:
                t_core.append(
                    {
                        "table": str(tbl),
                        "rule": "SELF_POOLED_DISCOVERY_IN_META",
                        "severity": "CRITICAL",
                        "detail": f"External validation/meta-analysis table pools {leak_rows} Internal/Discovery/Train row(s) with external cohorts",
                    }
                )

        # 8. DUPLICATE_SENSITIVITY_COLUMN (CRITICAL)
        if len(rows) >= 5:
            sens_col_re = re.compile(
                r"(?:^p_|pval|p_val|_p$|^sens_|^alt_|mrecist|recist|primary_p|legacy_p|endpoint_p|sensitivity_)",
                re.IGNORECASE,
            )
            adj_tok_re = re.compile(r"(?:fdr|padj|p_adj|adj_p|qval|q_val|q_value|bonferroni|holm)", re.IGNORECASE)
            cand_sens_cols = [c for c in cols if sens_col_re.search(c)]
            reported_dup_pairs: Set[Tuple[str, str]] = set()
            for i_c in range(len(cand_sens_cols)):
                for j_c in range(i_c + 1, len(cand_sens_cols)):
                    c1, c2 = cand_sens_cols[i_c], cand_sens_cols[j_c]
                    if bool(adj_tok_re.search(c1)) != bool(adj_tok_re.search(c2)):
                        continue
                    pairs_num: List[Tuple[float, float]] = []
                    for r in rows:
                        v1 = _to_float(r.get(c1))
                        v2 = _to_float(r.get(c2))
                        if v1 is not None and v2 is not None:
                            pairs_num.append((v1, v2))
                    if len(pairs_num) >= 5:
                        distinct_vals = {round(v1, 12) for v1, _ in pairs_num}
                        if len(distinct_vals) >= 2 and all(v1 == v2 for v1, v2 in pairs_num):
                            pkey = (c1, c2)
                            if pkey not in reported_dup_pairs:
                                reported_dup_pairs.add(pkey)
                                t_core.append(
                                    {
                                        "table": str(tbl),
                                        "column": f"{c1},{c2}",
                                        "rule": "DUPLICATE_SENSITIVITY_COLUMN",
                                        "severity": "CRITICAL",
                                        "detail": (
                                            f"Sensitivity/endpoint columns '{c1}' and '{c2}' are bit-identical across "
                                            f"all {len(pairs_num)} rows ({len(distinct_vals)} distinct values)"
                                        ),
                                    }
                                )

        # 9. LOCAL_ONLY_SUBGROUP_FDR (HIGH)
        if len(rows) >= 6:
            subgroup_names = {
                "subgroup", "stratum", "strata", "cohort", "cell_type", "celltype",
                "lineage", "cluster", "indication", "tumor_type", "cancer_type",
                "tissue", "organ", "subcohort", "arm_subgroup",
            }
            global_fdr_names = {
                "bh_fdr_global", "global_fdr", "fdr_global", "padj_global", "q_global",
                "global_padj", "global_q", "global_bh_fdr", "overall_fdr", "study_fdr",
            }
            local_fdr_names = adj_p_names | {"local_fdr", "subgroup_fdr", "fdr_local", "bh_fdr_local"}
            sub_cols = [c for c in cols if c.lower() in subgroup_names]
            has_local_fdr = any(c.lower() in local_fdr_names for c in cols)
            has_global_fdr = any(c.lower() in global_fdr_names for c in cols)
            if sub_cols and has_local_fdr and not has_global_fdr:
                for sc in sub_cols:
                    counts_by_stratum: Dict[str, int] = {}
                    for r in rows:
                        sv = str(r.get(sc) or "").strip()
                        if sv:
                            counts_by_stratum[sv] = counts_by_stratum.get(sv, 0) + 1
                    if len(counts_by_stratum) >= 2 and max(counts_by_stratum.values()) >= 2:
                        t_core.append(
                            {
                                "table": str(tbl),
                                "column": sc,
                                "rule": "LOCAL_ONLY_SUBGROUP_FDR",
                                "severity": "HIGH",
                                "detail": (
                                    f"Stratified table ({len(counts_by_stratum)} '{sc}' strata, {len(rows)} rows) "
                                    "reports local FDR without a global BH_FDR_Global/global_fdr column"
                                ),
                            }
                        )
                        break

        # 10. LOW_COUNT_SUPPORT_FRAGILITY (HIGH)
        read_support_cols = [
            c for c in cols
            if c.lower() in {"median_raw_reads", "min_raw_reads", "raw_reads", "median_umi", "min_umi"}
        ]
        nonzero_support_cols = [
            c for c in cols
            if c.lower() in {"n_nonzero_cells", "min_nonzero_counts", "nonzero_counts", "min_counts"}
        ]
        caveat_cols = [
            c for c in cols
            if c.lower() in {"low_support_flag", "low_support", "fragile", "fragility_flag", "caveat", "support_warning", "qc_caveat", "support_status"}
        ]
        verdict_cols_t = [
            c for c in cols
            if c.lower() in {"verdict", "status", "result", "call", "significance", "sig_status", "final_verdict"}
        ]
        if read_support_cols or nonzero_support_cols:
            fragile_hits = 0
            fragile_col_hit = ""
            for r in rows:
                has_row_caveat = any(
                    str(r.get(cc) or "").strip().lower() not in {"", "0", "false", "no", "none", "ok", "pass", "na", "nan"}
                    for cc in caveat_cols
                )
                if has_row_caveat:
                    continue
                is_sig_row = any(
                    (_to_float(r.get(pc)) is not None and float(_to_float(r.get(pc))) < 0.05)  # type: ignore[arg-type]
                    for pc in (raw_p_cols + adj_p_cols)
                ) or any(
                    bool(re.search(r"\b(?:confirmed|supported|significant|enriched|validated)\b", str(r.get(vc) or ""), re.IGNORECASE))
                    and not bool(re.search(r"\b(?:not_significant|non[- ]?significant|unconfirmed|refuted|low_support|fragile)\b", str(r.get(vc) or ""), re.IGNORECASE))
                    for vc in verdict_cols_t
                )
                if not is_sig_row:
                    continue
                row_low = False
                for rc in read_support_cols:
                    rv = _to_float(r.get(rc))
                    if rv is not None and rv < 10.0:
                        row_low = True
                        fragile_col_hit = fragile_col_hit or rc
                        break
                if not row_low:
                    for nc in nonzero_support_cols:
                        nv = _to_float(r.get(nc))
                        if nv is not None and nv < 5.0:
                            row_low = True
                            fragile_col_hit = fragile_col_hit or nc
                            break
                if row_low:
                    fragile_hits += 1
            if fragile_hits > 0:
                t_core.append(
                    {
                        "table": str(tbl),
                        "column": fragile_col_hit,
                        "rule": "LOW_COUNT_SUPPORT_FRAGILITY",
                        "severity": "HIGH",
                        "detail": (
                            f"{fragile_hits} significant row(s) rest on ultra-low raw read/count support "
                            f"('{fragile_col_hit}') without a low_support_flag/caveat disclosure"
                        ),
                    }
                )

        # 11. BULK_SCRNA_ECOLOGICAL_DISCORDANCE (HIGH)
        bulk_eff_cols = [
            c for c in cols
            if c.lower() in {
                "bulk_logfc", "bulk_log2fc", "bulk_r", "bulk_rho", "bulk_beta",
                "bulk_effect", "bulk_g", "bulk_dir", "bulk_direction", "bulk_es", "bulk_z",
            }
        ]
        sc_eff_cols = [
            c for c in cols
            if c.lower() in {
                "scrna_logfc", "scrna_log2fc", "sc_logfc", "sc_log2fc", "scrna_r", "sc_r",
                "scrna_rho", "sc_rho", "scrna_beta", "sc_beta", "scrna_effect", "sc_effect",
                "scrna_g", "sc_g", "scrna_dir", "sc_dir", "scrna_direction", "sc_direction",
                "scrna_es", "sc_es", "scrna_z", "sc_z",
            }
        ]
        conc_cols = [
            c for c in cols
            if c.lower() in {"status", "verdict", "concordance", "agreement", "conclusion", "consistency", "result", "final_verdict"}
        ]
        if bulk_eff_cols and sc_eff_cols and conc_cols:
            bc0, sc0 = bulk_eff_cols[0], sc_eff_cols[0]
            discordant_hits = 0
            for r in rows:
                bs = _eff_sign(r.get(bc0))
                ss = _eff_sign(r.get(sc0))
                if bs * ss < 0:
                    c_blob = " ".join(str(r.get(cc) or "") for cc in conc_cols)
                    if (
                        re.search(r"\b(?:concordant|confirmed|consistent|validated|agree(?:s|d)?)\b", c_blob, re.IGNORECASE)
                        and not re.search(r"\b(?:discordant|inconsistent|not_concordant|unconfirmed|opposite|divergent)\b", c_blob, re.IGNORECASE)
                    ):
                        discordant_hits += 1
            if discordant_hits > 0:
                t_core.append(
                    {
                        "table": str(tbl),
                        "column": f"{bc0},{sc0}",
                        "rule": "BULK_SCRNA_ECOLOGICAL_DISCORDANCE",
                        "severity": "HIGH",
                        "detail": (
                            f"{discordant_hits} row(s) have strictly opposite signs between '{bc0}' and '{sc0}' "
                            "yet claim CONCORDANT/CONFIRMED/CONSISTENT status"
                        ),
                    }
                )

        # v3.3.0 / v3.3.1 per-table bio invariants
        try:
            t_fields, t_rows = bio_oracles._read_delimited(tbl)
        except Exception:
            t_fields, t_rows = [], []
        if t_fields and t_rows:
            try:
                t_rel = tbl.relative_to(res_dir).as_posix()
            except ValueError:
                t_rel = tbl.name
            for v33_d in (
                bio_oracles.audit_small_n_asymptotic_zero_p(t_rows, t_fields, t_rel)
                + bio_oracles.audit_ledger_and_separation_invariants(t_rows, t_fields, t_rel, path=tbl, project_dir=proj_d_t)
                + bio_oracles.audit_power_mde_direction(t_rows, t_fields, t_rel)
                + bio_oracles.audit_ifn_inducible_hkg_on_isg_assay_table(t_rows, t_fields, t_rel)
            ):
                t_v33.append(
                    {
                        "table": str(v33_d.get("file") or t_rel),
                        "rule": str(v33_d.get("rule") or ""),
                        "severity": str(v33_d.get("severity") or "CRITICAL"),
                        "detail": str(v33_d.get("detail") or ""),
                        **{k: v for k, v in v33_d.items() if k not in {"file", "rule", "severity", "detail"}},
                    }
                )

        return t_core, t_v33

    findings: List[Dict[str, Any]] = list(scope_cheat_at)
    nw_at = _resolve_worker_count(serial_at, workers_at, len(tables), cap=8, min_items=3)
    bio_t_rep: Optional[Dict[str, Any]] = None
    if nw_at > 1 or (with_bio_at and not serial_at and len(tables) >= 1):
        pool_t = max(nw_at, 2 if with_bio_at else 1)
        with ThreadPoolExecutor(max_workers=pool_t) as ex_at:
            bio_t_fut = (
                ex_at.submit(
                    bio_oracles.audit_bio_tables,
                    res_dir,
                    project_dir=proj_d_t,
                    legacy_archives=verified_legacy_at,
                    active_code_dirs=active_code_dirs_at or None,
                )
                if with_bio_at
                else None
            )
            if nw_at > 1:
                per_table_res = list(ex_at.map(_audit_single_table, tables))
            else:
                per_table_res = [_audit_single_table(tbl) for tbl in tables]
            if bio_t_fut is not None:
                bio_t_rep = bio_t_fut.result()
    else:
        per_table_res = [_audit_single_table(tbl) for tbl in tables]
        if with_bio_at:
            bio_t_rep = bio_oracles.audit_bio_tables(
                res_dir,
                project_dir=proj_d_t,
                legacy_archives=verified_legacy_at,
                active_code_dirs=active_code_dirs_at or None,
            )

    for t_core_hits, _ in per_table_res:
        findings.extend(t_core_hits)

    # 5. ORPHAN_FRANKEN_TABLE (CRITICAL): check table writer provenance when governed or --scripts-dir supplied
    scripts_dir_arg = getattr(args, "scripts_dir", None)
    gov_dir_p = res_dir.parent / "00_governance"
    auto_script_dirs = [
        d for d in (res_dir.parent / "scripts", res_dir.parent / "pipeline")
        if gov_dir_p.is_dir() and d.is_dir()
    ]
    provenance_script_dirs: List[Path] = []
    if scripts_dir_arg:
        sd_p = Path(scripts_dir_arg).resolve()
        if sd_p.is_dir():
            provenance_script_dirs.append(sd_p)
    else:
        provenance_script_dirs.extend(auto_script_dirs)

    if provenance_script_dirs:
        script_texts: List[str] = []
        writer_regexes: List[re.Pattern[str]] = []
        for sdir in provenance_script_dirs:
            for sp in sorted(sdir.rglob("*")):
                if sp.is_file() and sp.suffix in {".py", ".R", ".r", ".sh"}:
                    stxt = sp.read_text(encoding="utf-8", errors="replace")
                    script_texts.append(stxt)
                    # Dynamic f-string / sprintf / paste0 table writer patterns
                    for fm in re.finditer(r"""f["']([^"']+\.(?:tsv|csv)(?:\.gz)?)["']""", stxt):
                        pat = re.sub(r"\{[^}]+\}", r"[^/\\s\"']+", fm.group(1).split("/")[-1])
                        try:
                            writer_regexes.append(re.compile(rf"^{pat}$"))
                        except re.error:
                            pass
                    for sm in re.finditer(r"""sprintf\s*\(\s*["']([^"']+\.(?:tsv|csv)(?:\.gz)?)["']""", stxt):
                        pat = re.sub(r"%[sdfg0-9.]*", r"[^/\\s\"']+", sm.group(1).split("/")[-1])
                        try:
                            writer_regexes.append(re.compile(rf"^{pat}$"))
                        except re.error:
                            pass
                    for pm in re.finditer(r"""paste0?\s*\([^)]*["']([^"']+\.(?:tsv|csv)(?:\.gz)?)["']""", stxt):
                        lit_tail = pm.group(1).split("/")[-1]
                        if len(lit_tail) >= 6:
                            try:
                                writer_regexes.append(re.compile(rf".*{re.escape(lit_tail)}$"))
                            except re.error:
                                pass
        frozen_m_p = gov_dir_p / "FROZEN_MANIFEST.tsv"
        frozen_txt = frozen_m_p.read_text(encoding="utf-8", errors="replace") if frozen_m_p.exists() else ""
        combined_prov = "\n".join(script_texts) + "\n" + frozen_txt

        for tbl in tables:
            base_name = tbl.name[:-3] if tbl.name.lower().endswith(".gz") else tbl.name
            has_prov = (
                (tbl.name in combined_prov)
                or (base_name in combined_prov)
                or any(rx.match(tbl.name) or rx.match(base_name) for rx in writer_regexes)
            )
            if not has_prov:
                findings.append(
                    {
                        "table": str(tbl),
                        "rule": "ORPHAN_FRANKEN_TABLE",
                        "severity": "CRITICAL",
                        "detail": f"Table '{tbl.name}' has zero writer provenance edge in scripts/pipeline or FROZEN_MANIFEST.tsv",
                    }
                )

    # v3.3.0 / v3.3.1: Merge per-table bio invariants in canonical sorted table order
    for _, t_v33_hits in per_table_res:
        findings.extend(t_v33_hits)

    if with_bio_at and bio_t_rep is not None:
        seen_tb_keys: Set[Tuple[str, str, Any]] = {
            (str(f.get("rule") or ""), Path(str(f.get("table") or f.get("file") or "")).name, f.get("row"))
            for f in findings
        }
        for bd in bio_t_rep.get("defects") or []:
            bkey = (str(bd.get("rule") or ""), Path(str(bd.get("file") or "")).name, bd.get("row"))
            if bkey in seen_tb_keys:
                continue
            seen_tb_keys.add(bkey)
            findings.append(
                {
                    "table": str(bd.get("file") or ""),
                    "rule": str(bd.get("rule") or "BIO_TABLE_DEFECT"),
                    "severity": str(bd.get("severity") or "HIGH"),
                    "detail": str(bd.get("detail") or ""),
                    **{k: v for k, v in bd.items() if k not in {"file", "rule", "severity", "detail"}},
                }
            )

    critical = [f for f in findings if f["severity"] == "CRITICAL"]
    high = [f for f in findings if f["severity"] == "HIGH"]
    report = {
        "status": "TABLES-CLEAN" if len(critical) == 0 else "TABLES-FLAGGED",
        "results_dir": str(res_dir),
        "tables_scanned": len(tables),
        "critical_count": len(critical),
        "high_count": len(high),
        "findings": findings,
    }
    _write_json_out(report, args.output)
    return 0 if len(critical) == 0 else 1


# ---------------------------------------------------------------------------
# 8. audit-verdict
# ---------------------------------------------------------------------------
def cmd_audit_verdict(args: argparse.Namespace) -> int:
    verdict_p = Path(args.verdict).resolve()
    text = verdict_p.read_text(encoding="utf-8")
    roots = [Path(r).resolve() for r in args.roots]

    defects: List[Dict[str, Any]] = []

    required_headings = ["Fatal Flaws", "Verification Evidence", "Verdict"]
    for h in required_headings:
        if not re.search(rf"(?im)^#{{1,4}}\s+{re.escape(h)}\b", text):
            defects.append(
                {"rule": "MISSING_REQUIRED_SECTION", "detail": f"Missing heading '## {h}'"}
            )

    # Reject bare "PASS" verdicts without tiered certification
    for line_no, line in enumerate(text.splitlines(), start=1):
        if re.search(r"(?i)(?:^|\b(?:verdict|status|outcome)\s*[:\-]\s*)\**\bPASS\b\**(?:\s*$|[.,;])", line.strip()):
            if not any(tier in line for tier in ("STATIC-CLEAN", "CLAIMS-VERIFIED", "ADMISSIBLE", "SCIENTIFIC-PASS")):
                defects.append(
                    {
                        "rule": "BARE_PASS_FORBIDDEN",
                        "line": line_no,
                        "detail": f"Bare PASS verdict forbidden: '{line.strip()}'",
                    }
                )

    # Verify referenced file paths exist on disk under provided roots
    path_pattern = re.compile(
        r"`([A-Za-z0-9_./-]+\.(?:py|R|r|md|tsv|csv|json|bib|yaml|yml|toml|sh|txt))(?::[0-9]+)?`"
    )
    checked_paths: List[str] = []
    missing_paths: List[str] = []
    for m in path_pattern.finditer(text):
        rel = m.group(1)
        if rel.startswith("http") or rel.startswith("/tmp/"):
            continue
        found = any((root / rel).exists() for root in roots) or Path(rel).exists()
        checked_paths.append(rel)
        if not found:
            missing_paths.append(rel)
            defects.append(
                {
                    "rule": "HALLUCINATED_FILE_REFERENCE",
                    "detail": f"Referenced path not found on disk: '{rel}'",
                }
            )

    # Verify CLAIM:<ID> references against CLAIMS_LEDGER.tsv if supplied
    checked_claims: List[str] = []
    if args.ledger:
        _, l_rows = _read_table_rows(Path(args.ledger).resolve())
        valid_ids = {r.get("claim_id", "").strip() for r in l_rows if r.get("claim_id", "").strip()}
        for cm in re.finditer(r"CLAIM:([A-Za-z0-9_.-]+)", text):
            cid = cm.group(1)
            checked_claims.append(cid)
            if cid not in valid_ids:
                defects.append(
                    {
                        "rule": "UNKNOWN_CLAIM_ID",
                        "detail": f"Referenced claim ID '{cid}' missing from {args.ledger}",
                    }
                )
        if len(checked_claims) == 0:
            defects.append(
                {
                    "rule": "VACUOUS_VERDICT_NO_CLAIM_GROUNDING",
                    "detail": (
                        f"Verdict references zero CLAIM:<ID> entries despite --ledger {args.ledger}; "
                        "substantive verdicts must verify at least one ledger claim."
                    ),
                }
            )

    # Enforce author != reviewer when session attribution headers are present
    auth_m = re.search(r"author_session_id\s*[:=]\s*`?([A-Za-z0-9._-]+)`?", text, flags=re.IGNORECASE)
    rev_m = re.search(r"reviewer_session_id\s*[:=]\s*`?([A-Za-z0-9._-]+)`?", text, flags=re.IGNORECASE)
    if auth_m and rev_m and auth_m.group(1).strip().lower() == rev_m.group(1).strip().lower():
        defects.append(
            {
                "rule": "COSPLAY_VERDICT_FORBIDDEN",
                "detail": f"reviewer_session_id ({rev_m.group(1)}) equals author_session_id ({auth_m.group(1)})",
            }
        )

    if getattr(args, "enforce_runtime_isolation", False):
        rt_cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
        rt_pcid = os.environ.get("ANTIGRAVITY_PARENT_CONVERSATION_ID", "").strip()
        if not rt_cid:
            defects.append(
                {
                    "rule": "MISSING_RUNTIME_CONVERSATION_ID",
                    "detail": "ANTIGRAVITY_CONVERSATION_ID runtime variable required under --enforce-runtime-isolation",
                }
            )
        else:
            rt_fp = evidence_pack.session_fp(rt_cid)
            rt_parent_fp = evidence_pack.session_fp(rt_pcid) if rt_pcid else ""
            auth_fp_m = re.search(r"author_session_fp\s*[:=]\s*`?([0-9a-f]{64})`?", text, flags=re.IGNORECASE)
            declared_auth_fp = auth_fp_m.group(1).lower() if auth_fp_m else (evidence_pack.session_fp(auth_m.group(1).strip()) if auth_m else "")
            agent_role = (os.environ.get("GEWU_AGENT_ROLE") or os.environ.get("ANTIGRAVITY_AGENT_NAME") or "").strip().lower()
            is_auditor_role = any(k in agent_role for k in ("inquisitor", "prosecutor", "steward", "auditor", "reviewer"))
            if declared_auth_fp and (
                rt_fp == declared_auth_fp
                or (rt_parent_fp and rt_parent_fp == declared_auth_fp and not is_auditor_role)
            ):
                defects.append(
                    {
                        "rule": "SAME_SESSION_SELF_CERTIFICATION",
                        "detail": "Runtime ANTIGRAVITY_CONVERSATION_ID matches verdict author session fingerprint (COSPLAY_VERDICT_FORBIDDEN)",
                    }
                )

    admissible = len(defects) == 0
    report = {
        "status": "ADMISSIBLE" if admissible else "INADMISSIBLE",
        "verdict_file": str(verdict_p),
        "checked_paths_count": len(checked_paths),
        "missing_paths": sorted(set(missing_paths)),
        "checked_claims_count": len(checked_claims),
        "defect_count": len(defects),
        "defects": defects,
    }
    _write_json_out(report, args.output)
    return 0 if admissible else 1


# ---------------------------------------------------------------------------
# 9. cite-check (Zotero Read-Only SQLite + Crossref DOI/Retraction Audit)
# ---------------------------------------------------------------------------
def _query_zotero_readonly(db_path: Path, query: str, limit: int = 25) -> List[Dict[str, Any]]:
    if not db_path.exists():
        raise FileNotFoundError(f"Zotero database not found: {db_path}")
    uri = f"file:{db_path.resolve()}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        sql = """
            SELECT
                i.itemID AS item_id,
                i.key AS item_key,
                MAX(CASE WHEN f.fieldName = 'title' THEN v.value END) AS title,
                MAX(CASE WHEN f.fieldName = 'DOI' THEN v.value END) AS doi,
                MAX(CASE WHEN f.fieldName = 'date' THEN v.value END) AS pub_date,
                MAX(CASE WHEN f.fieldName = 'publicationTitle' THEN v.value END) AS venue
            FROM items i
            JOIN itemData d ON i.itemID = d.itemID
            JOIN fields f ON d.fieldID = f.fieldID
            JOIN itemDataValues v ON d.valueID = v.valueID
            GROUP BY i.itemID, i.key
            HAVING LOWER(COALESCE(title, '')) LIKE LOWER(?)
                OR LOWER(COALESCE(doi, '')) LIKE LOWER(?)
                OR LOWER(COALESCE(venue, '')) LIKE LOWER(?)
            LIMIT ?
        """
        like_q = f"%{query}%"
        rows = conn.execute(sql, (like_q, like_q, like_q, limit)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _normalize_doi(raw: str) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^doi:\s*", "", s, flags=re.IGNORECASE)
    return s.strip().rstrip(".,;)}]")


def _load_dois_from_file(path: Path) -> List[str]:
    if not path.exists():
        raise FileNotFoundError(f"DOIs file not found: {path}")
    suf = path.suffix.lower()
    raw_items: List[str] = []
    if suf == ".json":
        obj = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        seq: List[Any] = []
        if isinstance(obj, list):
            seq = obj
        elif isinstance(obj, dict):
            for key in ("records", "dois", "items"):
                if isinstance(obj.get(key), list):
                    seq = obj[key]
                    break
        for item in seq:
            if isinstance(item, str):
                raw_items.append(item)
            elif isinstance(item, dict):
                val = item.get("doi") or item.get("doi_url") or item.get("DOI") or ""
                if val:
                    raw_items.append(str(val))
    elif suf in {".tsv", ".csv"} or path.name.lower().endswith((".tsv.gz", ".csv.gz")):
        cols, rows = _read_table_rows(path)
        lower_cols = {c.lower(): c for c in cols}
        target_col = lower_cols.get("doi") or lower_cols.get("doi_url")
        if not target_col:
            raise KeyError(f"Neither 'doi' nor 'doi_url' column found in {path.name} ({cols})")
        for row in rows:
            val = str(row.get(target_col) or "").strip()
            if val:
                raw_items.append(val)
    else:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            raw_items.append(s)

    cleaned: List[str] = []
    seen_low: Set[str] = set()
    for raw in raw_items:
        norm = _normalize_doi(raw)
        if not norm:
            continue
        low = norm.lower()
        if low not in seen_low:
            seen_low.add(low)
            cleaned.append(norm)
    return cleaned


def _extract_crossref_year(msg: Dict[str, Any]) -> Optional[int]:
    for key in ("issued", "published-print", "published-online", "created"):
        part = msg.get(key)
        if isinstance(part, dict):
            dps = part.get("date-parts")
            if isinstance(dps, list) and dps and isinstance(dps[0], list) and dps[0]:
                yr = dps[0][0]
                if isinstance(yr, int):
                    return yr
    return None


def _verify_doi_crossref(doi: str) -> Dict[str, Any]:
    encoded = urllib_parse.quote(doi, safe="")
    cr_url = f"https://api.crossref.org/works/{encoded}"
    headers = {
        "Accept": "application/json",
        "User-Agent": "Gewu-Research-OS/0.1 (mailto:maintainer@example.org)",
    }

    last_err: Optional[str] = None
    for attempt in range(2):
        try:
            req = urllib_request.Request(cr_url, headers=headers)
            with urllib_request.urlopen(req, timeout=15) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            msg = payload.get("message", {})
            updates = msg.get("update-to", []) or []
            retracted = any(
                "retract" in str(u.get("type", "")).lower()
                or "retract" in str(u.get("label", "")).lower()
                for u in updates
            )
            titles = msg.get("title") or []
            return {
                "doi": doi,
                "provider": "crossref",
                "registry": "crossref",
                "exists": True,
                "is_retracted": retracted,
                "retracted": retracted,
                "title": titles[0] if titles else None,
                "publication_year": _extract_crossref_year(msg),
                "type": msg.get("type"),
            }
        except urllib_error.HTTPError as exc:
            if exc.code == 404:
                break
            return {
                "doi": doi,
                "provider": "crossref",
                "registry": "crossref",
                "exists": False,
                "is_retracted": False,
                "retracted": False,
                "title": None,
                "publication_year": None,
                "http_status": exc.code,
            }
        except Exception as exc:
            last_err = str(exc)
            if attempt == 0:
                time.sleep(0.5)

    # Fallback to DataCite for arXiv / Zenodo / repository DOIs
    dc_url = f"https://api.datacite.org/dois/{encoded}"
    try:
        req = urllib_request.Request(dc_url, headers=headers)
        with urllib_request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        attrs = payload.get("data", {}).get("attributes", {})
        titles = attrs.get("titles") or []
        title = titles[0].get("title") if titles and isinstance(titles[0], dict) else None
        rel_ids = attrs.get("relatedIdentifiers") or []
        retracted = any(
            "retract" in str(r.get("relationType", "")).lower()
            for r in rel_ids if isinstance(r, dict)
        )
        pub_year = attrs.get("publicationYear")
        return {
            "doi": doi,
            "provider": "datacite",
            "registry": "datacite",
            "exists": True,
            "is_retracted": retracted,
            "retracted": retracted,
            "title": title,
            "publication_year": int(pub_year) if isinstance(pub_year, int) else None,
            "type": attrs.get("types", {}).get("resourceTypeGeneral"),
        }
    except urllib_error.HTTPError as exc:
        return {
            "doi": doi,
            "provider": "datacite",
            "registry": "datacite",
            "exists": False,
            "is_retracted": False,
            "retracted": False,
            "title": None,
            "publication_year": None,
            "http_status": exc.code,
        }
    except Exception as exc:
        return {
            "doi": doi,
            "provider": "datacite",
            "registry": "datacite",
            "exists": False,
            "is_retracted": False,
            "retracted": False,
            "title": None,
            "publication_year": None,
            "error": last_err or str(exc),
        }


def _verify_dois_openalex_batch(dois: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """Batch-query OpenAlex works API in chunks of 25 DOIs."""
    results_map: Dict[str, Dict[str, Any]] = {}
    headers = {
        "Accept": "application/json",
        "User-Agent": "Gewu-Research-OS/0.1 (mailto:maintainer@example.org)",
    }
    chunk_size = 25
    for start in range(0, len(dois), chunk_size):
        chunk = list(dois[start : start + chunk_size])
        filter_expr = "doi:" + "|".join(urllib_parse.quote(d, safe="/") for d in chunk)
        oa_url = f"https://api.openalex.org/works?filter={filter_expr}&per-page=50"
        try:
            req = urllib_request.Request(oa_url, headers=headers)
            with urllib_request.urlopen(req, timeout=20) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            works = payload.get("results") or []
            for w in works:
                if not isinstance(w, dict):
                    continue
                w_doi = _normalize_doi(str(w.get("doi") or ""))
                if not w_doi:
                    continue
                is_ret = bool(w.get("is_retracted"))
                pub_yr = w.get("publication_year")
                results_map[w_doi.lower()] = {
                    "doi": w_doi,
                    "provider": "openalex",
                    "registry": "openalex",
                    "exists": True,
                    "is_retracted": is_ret,
                    "retracted": is_ret,
                    "title": w.get("title") or w.get("display_name"),
                    "publication_year": int(pub_yr) if isinstance(pub_yr, int) else None,
                    "type": w.get("type"),
                }
        except (OSError, urllib_error.URLError, json.JSONDecodeError, ValueError):
            continue
    return results_map


def _verify_doi_pubmed(doi: str) -> Optional[Dict[str, Any]]:
    """Query NCBI PubMed E-Utilities (esearch -> esummary) for DOI resolution & retraction screening."""
    headers = {
        "Accept": "application/json",
        "User-Agent": "Gewu-Research-OS/0.1 (mailto:maintainer@example.org)",
    }
    term = urllib_parse.quote(f"{doi}[DOI]", safe="")
    esearch_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term={term}&retmode=json"
    try:
        req = urllib_request.Request(esearch_url, headers=headers)
        with urllib_request.urlopen(req, timeout=15) as resp:
            search_payload = json.loads(resp.read().decode("utf-8"))
        idlist = (search_payload.get("esearchresult") or {}).get("idlist") or []
        if not idlist:
            return None
        pmid = str(idlist[0])
        title: Optional[str] = None
        pub_year: Optional[int] = None
        retracted = False
        pub_type = "pubmed_article"
        try:
            esum_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&id={urllib_parse.quote(pmid, safe='')}&retmode=json"
            sreq = urllib_request.Request(esum_url, headers=headers)
            with urllib_request.urlopen(sreq, timeout=15) as sresp:
                sum_payload = json.loads(sresp.read().decode("utf-8"))
            doc = (sum_payload.get("result") or {}).get(pmid) or {}
            title = doc.get("title") or None
            pdate = str(doc.get("pubdate") or "")
            ym = re.match(r"(\d{4})", pdate)
            if ym:
                pub_year = int(ym.group(1))
            ptypes = doc.get("pubtype") or []
            if isinstance(ptypes, list) and ptypes:
                pub_type = str(ptypes[0])
                retracted = any("retract" in str(pt).lower() for pt in ptypes)
        except (OSError, urllib_error.URLError, json.JSONDecodeError, ValueError):
            pass
        return {
            "doi": doi,
            "provider": "pubmed",
            "registry": "pubmed",
            "exists": True,
            "pmid": pmid,
            "is_retracted": retracted,
            "retracted": retracted,
            "title": title,
            "publication_year": pub_year,
            "type": pub_type,
        }
    except Exception:
        return None


def _verify_doi_handle(doi: str) -> Optional[Dict[str, Any]]:
    """Query doi.org/api/handles as final 3rd-source cascade for newly minted (<30-day) DOIs."""
    encoded = urllib_parse.quote(doi, safe="/")
    h_url = f"https://doi.org/api/handles/{encoded}"
    headers = {
        "Accept": "application/json",
        "User-Agent": "Gewu-Research-OS/0.1 (mailto:maintainer@example.org)",
    }
    try:
        req = urllib_request.Request(h_url, headers=headers)
        with urllib_request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if int(payload.get("responseCode", 0)) == 1 and isinstance(payload.get("values"), list) and len(payload["values"]) > 0:
            return {
                "doi": doi,
                "provider": "doi_handle",
                "registry": "doi.org",
                "exists": True,
                "is_retracted": False,
                "retracted": False,
                "title": None,
                "publication_year": None,
                "type": "doi_handle",
            }
    except Exception:
        return None
    return None


def _verify_doi_cascade(doi: str) -> Dict[str, Any]:
    """3-source cascade after OpenAlex miss: Crossref/DataCite -> NCBI PubMed -> DOI Handle."""
    cr_res = _verify_doi_crossref(doi)
    if cr_res.get("exists"):
        return cr_res
    pm_res = _verify_doi_pubmed(doi)
    if pm_res is not None and pm_res.get("exists"):
        return pm_res
    hd_res = _verify_doi_handle(doi)
    if hd_res is not None and hd_res.get("exists"):
        return hd_res
    return cr_res


def cmd_cite_check(args: argparse.Namespace) -> int:
    zotero_hits: List[Dict[str, Any]] = []
    if args.zotero_db:
        zotero_hits = _query_zotero_readonly(Path(args.zotero_db), args.zotero_query or "")

    extracted_dois: List[str] = []
    seen_low: Set[str] = set()
    if args.bib:
        bib_text = Path(args.bib).resolve().read_text(encoding="utf-8", errors="replace")
        raw_dois = re.findall(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+", bib_text)
        for d in sorted(set(d.rstrip(".,;)}]") for d in raw_dois)):
            norm = _normalize_doi(d)
            if norm and norm.lower() not in seen_low:
                seen_low.add(norm.lower())
                extracted_dois.append(norm)

    dois_file_arg = getattr(args, "dois_file", None)
    if dois_file_arg:
        for norm in _load_dois_from_file(Path(dois_file_arg).resolve()):
            if norm.lower() not in seen_low:
                seen_low.add(norm.lower())
                extracted_dois.append(norm)

    provider = str(getattr(args, "provider", None) or "auto")
    do_online = bool(args.verify_online or dois_file_arg)
    online_checks: List[Dict[str, Any]] = []
    if do_online and extracted_dois:
        if provider == "crossref":
            for idx, doi in enumerate(extracted_dois):
                if idx > 0:
                    time.sleep(0.2)
                online_checks.append(_verify_doi_crossref(doi))
        else:
            oa_map = _verify_dois_openalex_batch(extracted_dois)
            for idx, doi in enumerate(extracted_dois):
                hit = oa_map.get(doi.lower())
                if hit is not None:
                    rec = dict(hit)
                    rec["doi"] = doi
                    online_checks.append(rec)
                elif provider == "auto":
                    if idx > 0:
                        time.sleep(0.2)
                    online_checks.append(_verify_doi_cascade(doi))
                else:
                    online_checks.append(
                        {
                            "doi": doi,
                            "provider": "openalex",
                            "registry": "openalex",
                            "exists": False,
                            "is_retracted": False,
                            "retracted": False,
                            "title": None,
                            "publication_year": None,
                        }
                    )

    retracted_dois = [c["doi"] for c in online_checks if c.get("is_retracted") or c.get("retracted")]
    clean_dois = [
        c["doi"]
        for c in online_checks
        if c.get("exists") and not (c.get("is_retracted") or c.get("retracted"))
    ]
    unresolved_count = sum(1 for c in online_checks if not c.get("exists"))
    retracted_count = len(retracted_dois)
    flagged = (retracted_count > 0 or unresolved_count > 0) if do_online else False

    report = {
        "status": "CITATIONS-FLAGGED" if flagged else "CITATIONS-OK",
        "provider": provider,
        "zotero_hits_count": len(zotero_hits),
        "zotero_hits": zotero_hits,
        "total_dois": len(extracted_dois),
        "extracted_dois": extracted_dois,
        "online_verified": do_online,
        "retracted_count": retracted_count,
        "clean_count": len(clean_dois),
        "unresolved_count": unresolved_count,
        "missing_online_count": unresolved_count,
        "retracted_dois": retracted_dois,
        "clean_dois": clean_dois,
        "online_checks": online_checks,
    }
    _write_json_out(report, args.output)
    return 1 if flagged else 0


# ---------------------------------------------------------------------------
# 10. compile-docs (Deterministic {{CLAIM:ID}} Compiler + Prose Hygiene)
# ---------------------------------------------------------------------------
def _aggregate_metric(rows: List[Dict[str, str]], col: str, agg: str) -> float:
    if agg == "count":
        return float(len(rows))
    vals: List[float] = []
    for r in rows:
        if col not in r:
            raise KeyError(f"Metric column '{col}' missing in table headers {list(r.keys())}")
        v = _to_float(r[col])
        if v is not None:
            vals.append(v)
    if not vals:
        raise ValueError(f"No numeric values found for column '{col}' after row_filter")
    if agg == "value":
        if len(vals) != 1:
            raise ValueError(f"agg='value' expects 1 row for '{col}', got {len(vals)}")
        return vals[0]
    if agg == "mean":
        return statistics.mean(vals)
    if agg == "median":
        return statistics.median(vals)
    if agg == "min":
        return min(vals)
    if agg == "max":
        return max(vals)
    if agg == "sum":
        return sum(vals)
    raise ValueError(f"Unsupported aggregation '{agg}'")


def _format_claim_value(val: float, fmt: Optional[str]) -> str:
    if not fmt:
        if float(val).is_integer():
            return str(int(val))
        return f"{val:.4g}"
    if fmt.endswith("d"):
        return format(int(round(val)), fmt)
    return format(val, fmt)


def cmd_compile_docs(args: argparse.Namespace) -> int:
    ledger_p = Path(args.ledger).resolve()
    root = Path(args.root).resolve()
    tmpl_p = Path(args.template).resolve()
    out_p = Path(args.output).resolve()

    _, ledger_rows = _read_table_rows(ledger_p)
    verified_claims: Dict[str, float] = {}
    claim_errors: List[Dict[str, Any]] = []
    table_cache: Dict[Path, List[Dict[str, str]]] = {}

    for row in ledger_rows:
        cid = row.get("claim_id", "").strip()
        if not cid:
            continue
        src_rel = row.get("source_table", "").strip()
        src_p = Path(src_rel)
        if not src_p.is_absolute():
            src_p = (root / src_p).resolve()
        if not src_p.exists():
            claim_errors.append({"claim_id": cid, "error": f"Source table missing: {src_p}"})
            continue
        if src_p not in table_cache:
            _, t_rows = _read_table_rows(src_p)
            table_cache[src_p] = t_rows

        try:
            matched = _filter_rows(table_cache[src_p], row.get("row_filter", ""))
            obs = _aggregate_metric(matched, row["metric_col"].strip(), row.get("agg", "value").strip() or "value")
            exp = _to_float(row.get("expected_value"))
            tol = _to_float(row.get("tolerance"))
            tol_val = tol if tol is not None else 1e-6
            if exp is None:
                claim_errors.append({"claim_id": cid, "error": "expected_value is non-numeric"})
                continue
            diff = abs(obs - exp)
            if diff > tol_val:
                claim_errors.append(
                    {
                        "claim_id": cid,
                        "expected": exp,
                        "observed": obs,
                        "tolerance": tol_val,
                        "error": f"Numeric drift {diff:.6g} exceeds tolerance {tol_val}",
                    }
                )
            else:
                verified_claims[cid] = obs
        except Exception as exc:
            claim_errors.append({"claim_id": cid, "error": str(exc)})

    tmpl_text = tmpl_p.read_text(encoding="utf-8")
    unresolved: List[str] = []

    def _replace_token(match: re.Match[str]) -> str:
        cid = match.group(1).strip()
        fmt = match.group(2).strip() if match.group(2) else None
        if cid not in verified_claims:
            unresolved.append(cid)
            return match.group(0)
        return _format_claim_value(verified_claims[cid], fmt)

    rendered = re.sub(r"\{\{CLAIM:([A-Za-z0-9_.-]+)(?::([^}]+))?\}\}", _replace_token, tmpl_text)

    prose_violations: List[Dict[str, Any]] = []
    if args.strict_prose:
        for pat in BANNED_HYPE_PATTERNS:
            for m in re.finditer(pat, rendered, flags=re.IGNORECASE):
                line_no = rendered[: m.start()].count("\n") + 1
                prose_violations.append(
                    {"rule": "BANNED_HYPE_PHRASE", "line": line_no, "match": m.group(0)}
                )
        for pat in BANNED_LENIENCY_WEASEL_PATTERNS:
            for m in re.finditer(pat, rendered, flags=re.IGNORECASE):
                line_no = rendered[: m.start()].count("\n") + 1
                prose_violations.append(
                    {"rule": "BANNED_LENIENCY_WEASEL_PHRASE", "line": line_no, "match": m.group(0)}
                )
        if unresolved:
            prose_violations.append(
                {"rule": "UNRESOLVED_CLAIM_TOKENS", "tokens": sorted(set(unresolved))}
            )

    world_db_arg = getattr(args, "world_db", None)
    if world_db_arg:
        wdb_p = Path(world_db_arg).resolve()
        if wdb_p.exists():
            wconn = sqlite3.connect(f"file:{wdb_p}?mode=ro", uri=True)
            try:
                locked = [
                    r[0]
                    for r in wconn.execute(
                        "SELECT cohort_id FROM cohorts WHERE role = 'VALIDATION_LOCKED'"
                    ).fetchall()
                ]
            finally:
                wconn.close()
            missing_cohorts = [cid for cid in locked if cid not in rendered]
            if missing_cohorts:
                prose_violations.append(
                    {
                        "rule": "MISSING_REGISTERED_VALIDATION_COHORTS",
                        "cohorts": missing_cohorts,
                    }
                )

    passed = (len(claim_errors) == 0 and len(prose_violations) == 0 and len(unresolved) == 0)
    if passed or args.write_on_error:
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(rendered, encoding="utf-8")

    report = {
        "status": "CLAIMS-VERIFIED" if passed else "COMPILE-FAILED",
        "ledger": str(ledger_p),
        "template": str(tmpl_p),
        "output": str(out_p),
        "verified_claims_count": len(verified_claims),
        "claim_errors": claim_errors,
        "unresolved_tokens": sorted(set(unresolved)),
        "prose_violations": prose_violations,
    }
    _write_json_out(report, args.json_report)
    return 0 if passed else 1


# ---------------------------------------------------------------------------
# 11. audit-privacy
# ---------------------------------------------------------------------------
_PRIVACY_ALLOWED_EMAILS = {"author@example.org", "maintainer@example.org", "noreply@example.org", "actions@github.com"}
_BASE_PRIVACY_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("LOCAL_HOME_PATH", re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/[A-Za-z0-9][A-Za-z0-9._-]*")),
    ("PRIVATE_RFC1918_IP", re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")),
    ("SECRET_OR_TOKEN", re.compile(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z\-_]{25,}|-----BEGIN (?:OPENSSH|RSA|EC) PRIVATE KEY-----)")),
    ("EMAIL_ADDRESS", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
]


def _scan_privacy_lines(
    lines: List[str],
    rel_label: str,
    extra_rules: Optional[Sequence[Tuple[str, re.Pattern[str]]]] = None,
) -> List[Dict[str, Any]]:
    rules = list(_BASE_PRIVACY_RULES)
    if extra_rules:
        rules.extend(extra_rules)
    findings: List[Dict[str, Any]] = []
    for line_no, line in enumerate(lines, start=1):
        for rule_name, regex in rules:
            for m in regex.finditer(line):
                val = m.group(0)
                if rule_name == "EMAIL_ADDRESS" and (
                    val.lower() in _PRIVACY_ALLOWED_EMAILS or val.lower().endswith(("@example.org", "@example.com"))
                ):
                    continue
                findings.append(
                    {
                        "file": rel_label,
                        "line": line_no,
                        "rule": rule_name,
                        "match": val,
                    }
                )
    return findings


def cmd_audit_privacy(args: argparse.Namespace) -> int:
    target = Path(args.target_dir).resolve()
    text_exts = {".md", ".py", ".R", ".r", ".sh", ".toml", ".yaml", ".yml", ".json", ".tsv", ".csv", ".bib", ".txt", ".cff"}
    extra_rules: List[Tuple[str, re.Pattern[str]]] = []
    if args.extra_patterns:
        for idx, pat in enumerate(args.extra_patterns.split(","), start=1):
            p_clean = pat.strip()
            if p_clean:
                extra_rules.append((f"CUSTOM_PATTERN_{idx}", re.compile(p_clean, flags=re.IGNORECASE)))

    check_jargon = bool(getattr(args, "check_public_jargon", False))
    serial_ap = bool(getattr(args, "serial", False))
    workers_ap = int(getattr(args, "workers", 0) or 0)
    eligible_files: List[Path] = []
    for f in sorted(target.rglob("*")):
        if not f.is_file() or f.suffix not in text_exts:
            continue
        if any(part in {".git", "__pycache__", ".venv", ".snapshots"} for part in f.parts):
            continue
        eligible_files.append(f)

    def _scan_one_privacy_file(f: Path) -> List[Dict[str, Any]]:
        rel_lbl = f.relative_to(target).as_posix()
        raw_text = f.read_text(encoding="utf-8", errors="replace")
        lines = raw_text.splitlines()
        out_f: List[Dict[str, Any]] = list(_scan_privacy_lines(lines, rel_lbl, extra_rules))
        if check_jargon:
            if f.name.endswith(".canvas.json"):
                canvas_lines: List[str] = []
                seen_cs: Set[str] = set()
                try:
                    c_obj = json.loads(raw_text)
                except json.JSONDecodeError:
                    c_obj = None
                if isinstance(c_obj, dict):
                    raw_cs = c_obj.get("canvas_strings")
                    if isinstance(raw_cs, list):
                        for s_item in raw_cs:
                            if s_item is not None:
                                for ln_s in str(s_item).splitlines():
                                    if ln_s not in seen_cs:
                                        seen_cs.add(ln_s)
                                        canvas_lines.append(ln_s)
                    raw_te = c_obj.get("text_entries")
                    if isinstance(raw_te, list):
                        for te in raw_te:
                            if isinstance(te, dict) and te.get("text") is not None:
                                for ln_s in str(te["text"]).splitlines():
                                    if ln_s not in seen_cs:
                                        seen_cs.add(ln_s)
                                        canvas_lines.append(ln_s)
                    if not canvas_lines and isinstance(c_obj.get("axes_geometries"), list):
                        for ax in c_obj["axes_geometries"]:
                            if isinstance(ax, dict):
                                for s_item in (ax.get("ax_strings") or ax.get("texts") or []):
                                    if s_item is not None:
                                        for ln_s in str(s_item).splitlines():
                                            if ln_s not in seen_cs:
                                                seen_cs.add(ln_s)
                                                canvas_lines.append(ln_s)
                out_f.extend(
                    evidence_pack.scan_public_jargon_lines(
                        canvas_lines if canvas_lines else lines,
                        rel_lbl,
                    )
                )
            else:
                out_f.extend(evidence_pack.scan_public_jargon_lines(lines, rel_lbl))
        return out_f

    nw_ap = _resolve_worker_count(serial_ap, workers_ap, len(eligible_files), cap=8, min_items=4)
    if nw_ap > 1:
        with ThreadPoolExecutor(max_workers=nw_ap) as ex_ap:
            per_priv = list(ex_ap.map(_scan_one_privacy_file, eligible_files))
    else:
        per_priv = [_scan_one_privacy_file(f) for f in eligible_files]

    findings: List[Dict[str, Any]] = []
    for pf_hits in per_priv:
        findings.extend(pf_hits)
    scanned = len(eligible_files)

    report = {
        "status": "PRIVACY-CLEAN" if len(findings) == 0 else "PRIVACY-LEAK-DETECTED",
        "target_dir": str(target),
        "files_scanned": scanned,
        "finding_count": len(findings),
        "findings": findings,
    }
    _write_json_out(report, args.output)
    return 0 if len(findings) == 0 else 1


def cmd_export_evidence_pack(args: argparse.Namespace) -> int:
    return evidence_pack.cmd_export_evidence_pack(
        args,
        read_table_rows=_read_table_rows,
        filter_rows=_filter_rows,
        aggregate_metric=_aggregate_metric,
        to_float=_to_float,
        sha256_file=_sha256_file,
        verify_freeze_manifest=_verify_freeze_manifest,
        version="3.4.0",
    )


def cmd_verify_evidence_binding(args: argparse.Namespace) -> int:
    return evidence_pack.cmd_verify_evidence_binding(
        args,
        sha256_file=_sha256_file,
        scan_privacy_lines=_scan_privacy_lines,
    )


def cmd_probe_design(args: argparse.Namespace) -> int:
    return design_probe.cmd_probe_design(args, read_table_rows=_read_table_rows)


def cmd_audit_transcript(args: argparse.Namespace) -> int:
    return forensics_ext.cmd_audit_transcript(args)


def cmd_run_calibration(args: argparse.Namespace) -> int:
    return forensics_ext.cmd_run_calibration(
        args,
        gewu_cli_path=Path(__file__).resolve(),
        package_root=PACKAGE_ROOT,
    )


def cmd_audit_endpoint_drift(args: argparse.Namespace) -> int:
    return forensics_ext.cmd_audit_endpoint_drift(args, read_table_rows=_read_table_rows)


# ---------------------------------------------------------------------------
# Argument Parser
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gewu",
        description="Gewu (格物) — Zero-Dependency Empirical Research & Forensic Verification Kernel",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize 00_governance/ and exploratory/ sandbox")
    p_init.add_argument("--project-dir", required=True)
    p_init.add_argument("--project-name", required=True)
    p_init.add_argument("--domain", default="general")
    p_init.add_argument("--unit-of-inference", required=True)
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument("--output", default=None)

    p_stat = sub.add_parser("status", help="Inspect project governance readiness")
    p_stat.add_argument("--project-dir", required=True)
    p_stat.add_argument("--output", default=None)

    p_frz = sub.add_parser("freeze", help="Create or verify SHA-256 FROZEN_MANIFEST.tsv")
    p_frz.add_argument("--mode", choices=["create", "verify"], required=True)
    p_frz.add_argument("--manifest", required=True)
    p_frz.add_argument("--root", default=None)
    p_frz.add_argument("--paths", nargs="*", default=[])
    p_frz.add_argument("--remote-raw-attestation", default=None)
    p_frz.add_argument("--serial", action="store_true", help="Disable parallel hashing (debug mode)")
    p_frz.add_argument("--workers", type=int, default=0, help="Worker thread cap (0=auto)")
    p_frz.add_argument("--workflow-mode", choices=["freeze", "exploration"], default="freeze")
    p_frz.add_argument("--output", default=None)

    p_shd = sub.add_parser("shadow-diff", help="Compare baseline results/ vs results_shadow/")
    p_shd.add_argument("--baseline", required=True)
    p_shd.add_argument("--shadow", required=True)
    p_shd.add_argument("--key-cols", required=True)
    p_shd.add_argument("--max-rel-drift", type=float, default=0.05)
    p_shd.add_argument("--output", default=None)

    p_sbx = sub.add_parser("sandbox-step", help="Execute Track B iteration with auto-rollback & Wiki log")
    p_sbx.add_argument("--project-dir", required=True)
    p_sbx.add_argument("--target-files", required=True)
    p_sbx.add_argument("--cmd", default="")
    p_sbx.add_argument("--metric-file", default="")
    p_sbx.add_argument("--metric-key", default="")
    p_sbx.add_argument("--direction", choices=["maximize", "minimize"], default="maximize")
    p_sbx.add_argument("--baseline-val", type=float, default=None)
    p_sbx.add_argument("--min-delta", type=float, default=0.0)
    p_sbx.add_argument("--timeout", type=int, default=300)
    p_sbx.add_argument("--hypothesis", default="Sandbox iteration")
    p_sbx.add_argument("--init-baseline", action="store_true")
    p_sbx.add_argument("--world-db", default=None)
    p_sbx.add_argument("--output", default=None)

    p_ac = sub.add_parser("audit-code", help="Dual-language Python + R AST forensic code scan")
    p_ac.add_argument("--target-dir", required=True)
    p_ac.add_argument("--strict", action="store_true")
    p_ac.add_argument("--with-bio-oracles", action="store_true")
    p_ac.add_argument("--r-engine", choices=["auto", "rscript", "tree-sitter", "fallback"], default="auto")
    p_ac.add_argument("--r-parser", choices=["auto", "rscript", "tree-sitter", "fallback"], default=None)
    p_ac.add_argument("--design-audit", default=None)
    p_ac.add_argument("--allow-ephemeral-target", action="store_true")
    p_ac.add_argument("--allow-partial-scope", action="store_true")
    p_ac.add_argument("--forbidden-inputs", default=None, help="Optional JSON listing deprecated legacy inputs to block")
    p_ac.add_argument("--active-scope-config", default=None, help="Optional JSON declaring active_scope and immutable_legacy_archives")
    p_ac.add_argument("--serial", action="store_true", help="Disable batch Rscript & parallel scanning (debug mode)")
    p_ac.add_argument("--workers", type=int, default=0, help="Worker thread cap (0=auto)")
    p_ac.add_argument("--output", default=None)

    p_at = sub.add_parser("audit-tables", help="Scan CSV/TSV outputs for numerical pathologies")
    p_at.add_argument("--results-dir", required=True)
    p_at.add_argument("--scripts-dir", default=None)
    p_at.add_argument("--require-fdr", action="store_true")
    p_at.add_argument("--with-bio-oracles", action="store_true")
    p_at.add_argument("--project-dir", default=None)
    p_at.add_argument("--active-scope-config", default=None, help="Optional JSON declaring active_scope and immutable_legacy_archives")
    p_at.add_argument("--limit", type=int, default=200)
    p_at.add_argument("--serial", action="store_true", help="Disable parallel table scanning (debug mode)")
    p_at.add_argument("--workers", type=int, default=0, help="Worker thread cap (0=auto)")
    p_at.add_argument("--output", default=None)

    p_av = sub.add_parser("audit-verdict", help="Verify review markdown citations & disk grounding")
    p_av.add_argument("--verdict", required=True)
    p_av.add_argument("--roots", nargs="+", required=True)
    p_av.add_argument("--ledger", default=None)
    p_av.add_argument("--enforce-runtime-isolation", action="store_true")
    p_av.add_argument("--output", default=None)

    p_cc = sub.add_parser("cite-check", help="Read-only Zotero SQLite search & OpenAlex/Crossref retraction audit")
    p_cc.add_argument("--bib", default=None)
    p_cc.add_argument("--dois-file", default=None)
    p_cc.add_argument("--provider", choices=["auto", "openalex", "crossref"], default="auto")
    p_cc.add_argument("--zotero-db", default=None)
    p_cc.add_argument("--zotero-query", default="")
    p_cc.add_argument("--verify-online", action="store_true")
    p_cc.add_argument("--output", default=None)

    p_cd = sub.add_parser("compile-docs", help="[Legacy compatibility alias] Deterministic {{CLAIM:ID}} compiler")
    p_cd.add_argument("--ledger", required=True)
    p_cd.add_argument("--root", required=True)
    p_cd.add_argument("--template", required=True)
    p_cd.add_argument("--output", required=True)
    p_cd.add_argument("--strict-prose", action="store_true")
    p_cd.add_argument("--write-on-error", action="store_true")
    p_cd.add_argument("--world-db", default=None)
    p_cd.add_argument("--json-report", default=None)

    p_eep = sub.add_parser("export-evidence-pack", help="Export signed gewu.evidence_bundle.v1.0/v1.1 for Wenshu/Danqing")
    p_eep.add_argument("--project-dir", required=True)
    p_eep.add_argument("--ledger", default=None)
    p_eep.add_argument("--design-audit", default=None)
    p_eep.add_argument("--frozen-manifest", default=None)
    p_eep.add_argument("--strict-frozen", action="store_true")
    p_eep.add_argument("--workflow-mode", choices=["freeze", "exploration"], default="freeze")
    p_eep.add_argument("--assay-lock", default=None)
    p_eep.add_argument("--citations-bib", default=None)
    p_eep.add_argument("--project-id", default=None)
    p_eep.add_argument("--unit-of-inference", default=None)
    p_eep.add_argument("--allowed-claim-scope", choices=list(evidence_pack.ALLOWED_CLAIM_SCOPES), default=None)
    p_eep.add_argument("--n-per-arm-json", default=None)
    p_eep.add_argument("--confounders", default=None)
    p_eep.add_argument("--forbidden-terms", default=None)
    p_eep.add_argument("--claim-meta-json", default=None)
    p_eep.add_argument("--null-findings-json", default=None)
    p_eep.add_argument("--figure-assets-json", default=None)
    p_eep.add_argument("--danqing-certs", nargs="*", default=[])
    p_eep.add_argument("--verdicts", nargs="*", default=[])
    p_eep.add_argument("--defect-tickets", default=None)
    p_eep.add_argument("--ro-crate-out", default=None)
    p_eep.add_argument("--recompute-report", default=None)
    p_eep.add_argument("--timestamp-anchor", default=None)
    p_eep.add_argument("--curated-modules-json", default=None)
    p_eep.add_argument("--superseded-identifiers-json", default=None)
    p_eep.add_argument("--domain-kb-json", default=None, help="Optional domain_knowledge_context JSON from domain_kb.py export-context")
    p_eep.add_argument("--visual-intent-json", default=None, help="Optional visual_intent_hints JSON mapping claims/stat_types to Danqing recipe_ids")
    p_eep.add_argument("--unit-table", default=None, help="Optional per-unit TSV/CSV for auto-confounder stress gate")
    p_eep.add_argument("--confounder-cols", default=None, help="Comma-separated confounder column names for auto-confounder stress gate")
    p_eep.add_argument("--outcome-col", default=None, help="Optional outcome column name for auto-confounder stress gate")
    p_eep.add_argument("--schema-version", choices=["auto", "v2.0"], default="auto")
    p_eep.add_argument("--no-auto-detect-nulls", action="store_true")
    p_eep.add_argument("--output", required=True)

    p_veb = sub.add_parser("verify-evidence-binding", help="Verify Wenshu/manuscript outputs against signed evidence bundle")
    p_veb.add_argument("--bundle", required=True)
    p_veb.add_argument("--repo-root", required=True)
    p_veb.add_argument("--manifest", default=None)
    p_veb.add_argument("--frozen-manifest", default=None, help="Optional versioned FROZEN_MANIFEST*.tsv path")
    p_veb.add_argument("--active-scope-config", default=None, help="Optional JSON declaring active_scope and immutable_legacy_archives")
    p_veb.add_argument("--ledger", default=None)
    p_veb.add_argument("--template", default=None)
    p_veb.add_argument("--compiled", default=None)
    p_veb.add_argument("--deck-dirs", nargs="*", default=[], help="Optional presentation deck directories (notes, .canvas.json, titles) to verify")
    p_veb.add_argument("--figures-dir", nargs="*", default=[], help="Optional figure directories containing .canvas.json manifests")
    p_veb.add_argument("--defect-tickets", default=None)
    p_veb.add_argument("--emit-defect-tickets", default=None)
    p_veb.add_argument("--emit-release-seal", default=None, help="Output path for signed gewu.release_seal.v2.0 when 0 defects")
    p_veb.add_argument("--allow-same-session-preflight", action="store_true")
    p_veb.add_argument("--workflow-mode", choices=["freeze", "exploration"], default="freeze")
    p_veb.add_argument("--sap-contract", default=None, help="Optional pre-registered SAP contract JSON for scorecard verification")
    p_veb.add_argument("--scorecard-table", default=None, help="Optional scorecard CSV/TSV verified against --sap-contract")
    p_veb.add_argument("--replication-table", default=None, help="Optional replication matching table checked for zero-baseline strawman claims")
    p_veb.add_argument("--design-card", default=None, help="Optional pre-compute FORMULA_AND_DESIGN_CARD.json to validate")
    p_veb.add_argument("--reviewer-round", type=int, default=1, help="Iterative remediation round number (>3 requires fresh --logic-audit-verdict)")
    p_veb.add_argument("--logic-audit-verdict", default=None, help="Independent fresh-eyes logic audit verdict JSON/MD required when --reviewer-round > 3")
    p_veb.add_argument("--code-audit-json", default=None, help="Optional audit-code JSON report; blocks release seal if partial_scope or non-STATIC-CLEAN")
    p_veb.add_argument("--ship-gate-json", default=None, help="Path to WENSHU_*_SHIP_GATE.json; mandatory SHIP-GATE-PASSED for --emit-release-seal")
    p_veb.add_argument("--output", default=None)

    p_ap = sub.add_parser("audit-privacy", help="Pre-release scan for local paths, tokens, and PII")
    p_ap.add_argument("--target-dir", required=True)
    p_ap.add_argument("--extra-patterns", default=None)
    p_ap.add_argument("--check-public-jargon", action="store_true")
    p_ap.add_argument("--serial", action="store_true", help="Disable parallel privacy scanning (debug mode)")
    p_ap.add_argument("--workers", type=int, default=0, help="Worker thread cap (0=auto)")
    p_ap.add_argument("--output", default=None)

    p_wi = sub.add_parser("world-init", help="Initialize SQLite Structured World Model")
    p_wi.add_argument("--db", required=True)
    p_wi.add_argument("--output", default=None)

    p_wr = sub.add_parser("world-register-cohort", help="Register cohort into World Model registry")
    p_wr.add_argument("--db", required=True)
    p_wr.add_argument("--cohort-id", required=True)
    p_wr.add_argument("--accession", required=True)
    p_wr.add_argument("--regimen", required=True)
    p_wr.add_argument("--modality", required=True)
    p_wr.add_argument("--role", choices=["DISCOVERY", "VALIDATION_LOCKED", "SPECIFICITY_CONTROL", "PHARMACODYNAMIC_ONLY"], required=True)
    p_wr.add_argument("--total-n", type=int, required=True)
    p_wr.add_argument("--clean-pretreat-tumor-n", type=int, required=True)
    p_wr.add_argument("--gene-coverage", type=float, default=1.0)
    p_wr.add_argument("--confounder-traps", default="")
    p_wr.add_argument("--data-sha256", default="")
    p_wr.add_argument("--output", default=None)

    p_bs = sub.add_parser("blind-seal", help="Cryptographically blind candidate signatures prior to arena testing")
    p_bs.add_argument("--candidates-json", required=True)
    p_bs.add_argument("--db", required=True)
    p_bs.add_argument("--blinded-out", required=True)
    p_bs.add_argument("--salt", default=None)
    p_bs.add_argument("--arena-ledger", default=None)
    p_bs.add_argument("--output", default=None)

    p_bu = sub.add_parser("blind-unseal", help="Unseal blind arena verdicts into SQLite & output TSV")
    p_bu.add_argument("--arena-tsv", required=True)
    p_bu.add_argument("--db", required=True)
    p_bu.add_argument("--out-tsv", required=True)
    p_bu.add_argument("--arena-ledger", default=None)
    p_bu.add_argument("--output", default=None)

    p_val = sub.add_parser("verify-arena-ledger", help="Verify hash-chained ARENA_LEDGER.jsonl integrity")
    p_val.add_argument("--ledger", required=True)
    p_val.add_argument("--db", default=None)
    p_val.add_argument("--output", default=None)

    p_dp = sub.add_parser("design-power", help="Sample-size and power design calculator for prospective assays")
    p_dp.add_argument("--effect-g", type=float, required=True)
    p_dp.add_argument("--ratios", default="1.0,2.333")
    p_dp.add_argument("--alphas", default="0.05,0.01")
    p_dp.add_argument("--powers", default="0.80,0.90")
    p_dp.add_argument("--dropout", type=float, default=0.15)
    p_dp.add_argument("--out-tsv", default=None)
    p_dp.add_argument("--output", default=None)

    p_la = sub.add_parser("lock-assay", help="Create or verify prospective SHA-256 pre-assay model lock")
    p_la.add_argument("--mode", choices=["create", "verify"], required=True)
    p_la.add_argument("--db", required=True)
    p_la.add_argument("--lock-id", required=True)
    p_la.add_argument("--target-assay", required=True)
    p_la.add_argument("--model-json", required=True)
    p_la.add_argument("--discovery-data", default=None, help="Optional discovery CSV/TSV to verify locked formula on landmark")
    p_la.add_argument("--discovery-script", default=None, help="Optional discovery script to verify formula/standardization parity")
    p_la.add_argument("--output", default=None)

    p_pd = sub.add_parser("probe-design", help="Pre-compute L1 experimental design & assay-physics probe")
    p_pd.add_argument("--metadata", required=True)
    p_pd.add_argument("--arm-col", required=True)
    p_pd.add_argument("--unit-col", required=True)
    p_pd.add_argument("--batch-col", default=None)
    p_pd.add_argument("--phenotype-col", default=None)
    p_pd.add_argument("--probe-set", default=None)
    p_pd.add_argument("--transgene-fasta", default=None)
    p_pd.add_argument("--expected-scope", choices=list(evidence_pack.ALLOWED_CLAIM_SCOPES), default="ASSOCIATIVE")
    p_pd.add_argument("--fail-on-critical", action="store_true")
    p_pd.add_argument("--output", required=True)

    p_atx = sub.add_parser("audit-transcript", help="Audit execution transcript for cosplay, backfill & staging leaks")
    p_atx.add_argument("--transcript", required=True)
    p_atx.add_argument("--format", choices=["antigravity", "generic-jsonl"], default="antigravity")
    p_atx.add_argument("--peak-token-warn", type=int, default=350000)
    p_atx.add_argument("--strict", action="store_true")
    p_atx.add_argument("--output", default=None)

    p_rc = sub.add_parser("run-calibration", help="Run external held-out or smoke calibration vault verification")
    p_rc.add_argument("--vault-dir", required=True)
    p_rc.add_argument("--mode", choices=["lock", "verify"], default="verify")
    p_rc.add_argument("--tier-mode", choices=["external", "smoke"], default="external")
    p_rc.add_argument("--output", default=None)

    p_ed = sub.add_parser("audit-endpoint-drift", help="Detect unregistered post-hoc endpoints between DAY0_CONTRACT and CLAIMS_LEDGER")
    p_ed.add_argument("--day0", required=True)
    p_ed.add_argument("--ledger", required=True)
    p_ed.add_argument("--decisions", default=None)
    p_ed.add_argument("--strict", action="store_true")
    p_ed.add_argument("--output", default=None)

    p_vr = sub.add_parser("verify-recompute", help="Clean-room differential recomputation, MNAR attrition audit & multiverse robustness")
    p_vr.add_argument("--raw-data", required=True)
    p_vr.add_argument("--group-col", required=True)
    p_vr.add_argument("--control-level", required=True)
    p_vr.add_argument("--treated-level", required=True)
    p_vr.add_argument("--value-col", required=True)
    p_vr.add_argument("--unit-col", default=None)
    p_vr.add_argument("--covariate-cols", default=None)
    p_vr.add_argument("--script", default=None)
    p_vr.add_argument("--reported-effect", type=float, default=None)
    p_vr.add_argument("--rel-tol", type=float, default=0.05)
    p_vr.add_argument("--missing-warn", type=float, default=0.15)
    p_vr.add_argument("--missing-crit", type=float, default=0.20)
    p_vr.add_argument("--cross-lang-r", action="store_true")
    p_vr.add_argument("--ablation-table", default=None)
    p_vr.add_argument("--ablation-min-delta", type=float, default=0.005)
    p_vr.add_argument("--ablation-direction", choices=["maximize", "minimize"], default="maximize")
    p_vr.add_argument("--strict-ablation", action="store_true")
    p_vr.add_argument("--label-shuffle-metrics", default=None)
    p_vr.add_argument("--shuffle-max-auroc", type=float, default=0.58)
    p_vr.add_argument("--shuffle-max-abs-r", type=float, default=0.15)
    p_vr.add_argument("--unit-table", default=None)
    p_vr.add_argument("--confounder-cols", default=None)
    p_vr.add_argument("--outcome-col", default=None)
    p_vr.add_argument("--output", default=None)

    p_al = sub.add_parser("audit-lineage", help="Audit statistical method lineage across CLAIMS_LEDGER and .py/.R scripts")
    p_al.add_argument("--scripts-dir", required=True)
    p_al.add_argument("--ledger", default=None)
    p_al.add_argument("--archetype", default=None, help="Optional paper archetype (e.g., ARCH1_MECHANISTIC, ARCH3_CLINICAL)")
    p_al.add_argument("--manuscript", default=None, help="Optional .md or .tex manuscript for Method-Code alignment audit")
    p_al.add_argument("--output", default=None)

    p_ls0 = sub.add_parser("lock-stage0", help="Unified Stage-0 lock: molecule ontology, causal DAG, collaborator profile & design probe")
    p_ls0.add_argument("--project-dir", required=True)
    p_ls0.add_argument("--db", default=None, help="Path to research_world.sqlite (defaults to <project-dir>/00_governance/research_world.sqlite)")
    p_ls0.add_argument("--molecule-json", default=None, help="JSON list of molecule ontology records")
    p_ls0.add_argument("--dag-json", default=None, help="JSON list of causal DAG edges (direct_causal/mediator/confounder/collider)")
    p_ls0.add_argument("--collaborator-json", default=None, help="JSON list of collaborator profile notes")
    p_ls0.add_argument("--round-json", default=None, help="Optional JSON snapshot to register in review_rounds")
    p_ls0.add_argument("--output", default=None)

    p_gp = sub.add_parser("gate-project", help="Unified fail-closed project gate (AST + tables + bio-oracles + regression diff + visual hints)")
    p_gp.add_argument("--project-dir", required=True)
    p_gp.add_argument("--target-dir", default=None, help="Code directory to audit (defaults to --project-dir)")
    p_gp.add_argument("--results-dir", required=True, help="Results directory containing TSV/CSV outputs")
    p_gp.add_argument("--db", default=None, help="Optional research_world.sqlite with living biology state")
    p_gp.add_argument("--manifest", default=None, help="Optional FROZEN_MANIFEST.tsv to verify")
    p_gp.add_argument("--prev-round-json", default=None, help="Optional previous review round JSON for anti-shrinkage diff")
    p_gp.add_argument("--curr-round-json", default=None, help="Optional current review round JSON for anti-shrinkage diff")
    p_gp.add_argument("--decisions", default=None, help="Optional DECISIONS.md path for documented exclusions")
    p_gp.add_argument("--forbidden-inputs", default=None, help="Optional JSON listing deprecated legacy inputs to block")
    p_gp.add_argument("--active-scope-config", default=None, help="Optional JSON declaring active_scope and immutable_legacy_archives")
    p_gp.add_argument("--visual-hints-out", default=None, help="Optional path to emit Danqing visual_intent_hints JSON")
    p_gp.add_argument("--serial", action="store_true", help="Disable parallel sub-checks in gate-project (debug mode)")
    p_gp.add_argument("--workers", type=int, default=0, help="Worker thread cap (0=auto)")
    p_gp.add_argument("--workflow-mode", choices=["freeze", "exploration"], default="freeze")
    p_gp.add_argument("--output", default=None)

    return p


def cmd_lock_stage0(args: argparse.Namespace) -> int:
    proj = Path(args.project_dir).resolve()
    gov = proj / "00_governance"
    gov.mkdir(parents=True, exist_ok=True)
    db_path = Path(args.db).resolve() if args.db else (gov / "research_world.sqlite")

    mol_count = 0
    if args.molecule_json:
        items = json.loads(Path(args.molecule_json).read_text(encoding="utf-8"))
        for it in items:
            world_model.upsert_molecule_ontology(
                db_path,
                symbol=it["symbol"],
                signaling_mode=it["signaling_mode"],
                compartment=it.get("compartment", ""),
                binding_partners=it.get("binding_partners", []),
                assay_caveats=it.get("assay_caveats", ""),
            )
            mol_count += 1

    dag_count = 0
    if args.dag_json:
        edges = json.loads(Path(args.dag_json).read_text(encoding="utf-8"))
        for ed in edges:
            world_model.upsert_causal_dag(
                db_path,
                edge_id=ed["edge_id"],
                source_node=ed["source_node"],
                target_node=ed["target_node"],
                edge_type=ed["edge_type"],
                mediator_node=ed.get("mediator_node", ""),
                adjustment_rule=ed.get("adjustment_rule", ""),
                evidence_note=ed.get("evidence_note", ""),
            )
            dag_count += 1

    collab_count = 0
    if args.collaborator_json:
        notes = json.loads(Path(args.collaborator_json).read_text(encoding="utf-8"))
        for nt in notes:
            world_model.upsert_collaborator_note(
                db_path,
                note_id=nt["note_id"],
                collaborator_name=nt["collaborator_name"],
                recurring_question=nt["recurring_question"],
                domain_focus=nt.get("domain_focus", ""),
                anticipated_followup=nt.get("anticipated_followup", ""),
                priority=nt.get("priority", "HIGH"),
            )
            collab_count += 1

    round_recorded = None
    if args.round_json:
        rd = json.loads(Path(args.round_json).read_text(encoding="utf-8"))
        round_recorded = world_model.record_review_round(
            db_path,
            round_id=rd["round_id"],
            round_index=int(rd["round_index"]),
            cohort_n=int(rd["cohort_n"]),
            endpoints=rd.get("endpoints", []),
            null_claims=rd.get("null_claims", []),
            primary_method=rd.get("primary_method", ""),
            ledger_sha256=rd.get("ledger_sha256", ""),
            notes=rd.get("notes", ""),
        )

    state = world_model.load_living_biology_state(db_path)
    lock_payload = {
        "status": "STAGE0-BIOLOGY-LOCKED",
        "project_dir": str(proj),
        "db": str(db_path),
        "registered": {
            "molecules_added": mol_count,
            "dag_edges_added": dag_count,
            "collaborator_notes_added": collab_count,
            "round_recorded": round_recorded,
        },
        "totals": {
            "molecule_ontology": len(state["molecule_ontology"]),
            "causal_dag": len(state["causal_dag"]),
            "collaborator_profile": len(state["collaborator_profile"]),
            "review_rounds": len(state["review_rounds"]),
        },
    }
    lock_file = gov / "STAGE0_BIOLOGY_LOCK.json"
    lock_file.write_text(json.dumps(lock_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_json_out(lock_payload, args.output)
    return 0


def cmd_gate_project(args: argparse.Namespace) -> int:
    proj = Path(args.project_dir).resolve()
    target_dir = Path(args.target_dir).resolve() if args.target_dir else proj
    results_dir = Path(args.results_dir).resolve()
    db_path = Path(args.db).resolve() if args.db else (proj / "00_governance" / "research_world.sqlite")
    bio_state = world_model.load_living_biology_state(db_path)

    scope_cfg_gp, scope_cheat_gp = evidence_pack.load_and_validate_active_scope_for_audit(
        getattr(args, "active_scope_config", None),
        proj,
    )
    verified_legacy_gp = scope_cfg_gp.get("verified_legacy_archives") or []
    active_code_dirs_gp: List[Path] = []
    for cd_raw in ((scope_cfg_gp.get("active_scope") or {}).get("code_dirs") or []):
        if cd_raw:
            cd_p = Path(str(cd_raw))
            cd_res = cd_p.resolve() if cd_p.is_absolute() else (proj / cd_p).resolve()
            if cd_res.exists():
                active_code_dirs_gp.append(cd_res)

    serial_gp = bool(getattr(args, "serial", False))
    workers_gp = int(getattr(args, "workers", 0) or 0)
    gov_dir_gp = proj / "00_governance"
    gov_dir_gp.mkdir(parents=True, exist_ok=True)
    code_out = gov_dir_gp / "_gate_audit_code.json"
    tbl_out = gov_dir_gp / "_gate_audit_tables.json"
    frz_out = gov_dir_gp / "_gate_freeze.json"
    cli_self = str(Path(__file__).resolve())

    code_argv = ["audit-code", "--target-dir", str(target_dir), "--strict", "--output", str(code_out)]
    if getattr(args, "forbidden_inputs", None):
        code_argv.extend(["--forbidden-inputs", str(args.forbidden_inputs)])
    if getattr(args, "active_scope_config", None):
        code_argv.extend(["--active-scope-config", str(args.active_scope_config)])
    if serial_gp:
        code_argv.append("--serial")

    tbl_argv = ["audit-tables", "--results-dir", str(results_dir), "--require-fdr", "--output", str(tbl_out)]
    if getattr(args, "active_scope_config", None):
        tbl_argv.extend(["--active-scope-config", str(args.active_scope_config)])
    if serial_gp:
        tbl_argv.append("--serial")

    man_p = Path(args.manifest).resolve() if args.manifest else (gov_dir_gp / "FROZEN_MANIFEST.tsv")
    frz_argv = ["freeze", "--mode", "verify", "--manifest", str(man_p), "--root", str(proj), "--output", str(frz_out)]
    if serial_gp:
        frz_argv.append("--serial")

    def _run_formula_locks() -> List[Dict[str, Any]]:
        out_ld: List[Dict[str, Any]] = list(scope_cheat_gp)
        if gov_dir_gp.exists():
            for lp_cand in sorted(gov_dir_gp.glob("*ASSAY_LOCK*.json")):
                if re.search(r"(?i)(?:receipt|verify)\.json$", lp_cand.name):
                    continue
                if verified_legacy_gp and evidence_pack._is_in_legacy_archives(lp_cand, proj, verified_legacy_gp):
                    continue
                out_ld.extend(
                    evidence_pack.audit_locked_formula_parity(
                        proj,
                        lp_cand,
                        results_dir=results_dir,
                        target_dir=target_dir,
                        legacy_archives=verified_legacy_gp,
                    )
                )
        return out_ld

    def _run_sub_cli(sub_argv: List[str]) -> int:
        proc = subprocess.run(
            [sys.executable, cli_self, *sub_argv],
            capture_output=True,
            text=True,
            check=False,
        )
        return int(proc.returncode)

    if serial_gp:
        bio_code_rep = bio_oracles.audit_bio_code(
            target_dir,
            molecule_ontology=bio_state["molecule_ontology"],
            legacy_archives=verified_legacy_gp,
            project_root=proj,
        )
        bio_tbl_rep = bio_oracles.audit_bio_tables(
            results_dir,
            causal_dag=bio_state["causal_dag"],
            project_dir=proj,
            legacy_archives=verified_legacy_gp,
            active_code_dirs=active_code_dirs_gp or None,
        )
        formula_lock_defects = _run_formula_locks()
        code_rc = _run_sub_cli(code_argv)
        tbl_rc = _run_sub_cli(tbl_argv)
        freeze_rc = _run_sub_cli(frz_argv) if man_p.exists() else 0
        visual_hints = bio_oracles.infer_visual_intent_hints(results_dir)
    else:
        gp_pool_n = workers_gp if workers_gp > 0 else min(6, os.cpu_count() or 4)
        with ThreadPoolExecutor(max_workers=max(1, gp_pool_n)) as ex_gp:
            f_bc = ex_gp.submit(
                bio_oracles.audit_bio_code,
                target_dir,
                molecule_ontology=bio_state["molecule_ontology"],
                legacy_archives=verified_legacy_gp,
                project_root=proj,
            )
            f_bt = ex_gp.submit(
                bio_oracles.audit_bio_tables,
                results_dir,
                causal_dag=bio_state["causal_dag"],
                project_dir=proj,
                legacy_archives=verified_legacy_gp,
                active_code_dirs=active_code_dirs_gp or None,
            )
            f_fl = ex_gp.submit(_run_formula_locks)
            f_code = ex_gp.submit(_run_sub_cli, code_argv)
            f_tbl = ex_gp.submit(_run_sub_cli, tbl_argv)
            f_frz = ex_gp.submit(_run_sub_cli, frz_argv) if man_p.exists() else None
            f_vh = ex_gp.submit(bio_oracles.infer_visual_intent_hints, results_dir)

            bio_code_rep = f_bc.result()
            bio_tbl_rep = f_bt.result()
            formula_lock_defects = f_fl.result()
            code_rc = f_code.result()
            tbl_rc = f_tbl.result()
            freeze_rc = f_frz.result() if f_frz is not None else 0
            visual_hints = f_vh.result()

    # 2. Cross-round anti-shrinkage regression diff
    decisions_txt = ""
    dec_path = Path(args.decisions).resolve() if args.decisions else (proj / "00_governance" / "DECISIONS.md")
    if dec_path.exists():
        decisions_txt = dec_path.read_text(encoding="utf-8", errors="replace")

    reg_rep: Dict[str, Any] = {"status": "SKIPPED_NO_PRIOR_ROUND", "defect_count": 0, "defects": []}
    if args.prev_round_json and args.curr_round_json:
        prev_r = json.loads(Path(args.prev_round_json).read_text(encoding="utf-8"))
        curr_r = json.loads(Path(args.curr_round_json).read_text(encoding="utf-8"))
        reg_rep = bio_oracles.audit_cross_round_regression(prev_r, curr_r, decisions_text=decisions_txt)
    elif len(bio_state["review_rounds"]) >= 2:
        reg_rep = bio_oracles.audit_cross_round_regression(
            bio_state["review_rounds"][-2], bio_state["review_rounds"][-1], decisions_text=decisions_txt
        )

    code_rep = json.loads(code_out.read_text(encoding="utf-8")) if code_out.exists() else {}
    tbl_rep = json.loads(tbl_out.read_text(encoding="utf-8")) if tbl_out.exists() else {}
    if man_p.exists():
        freeze_status = json.loads(frz_out.read_text(encoding="utf-8")).get("status", "UNKNOWN") if frz_out.exists() else "UNKNOWN"
    else:
        freeze_status = "SKIPPED_NO_MANIFEST"

    if args.visual_hints_out:
        vh_p = Path(args.visual_hints_out).resolve()
        vh_p.parent.mkdir(parents=True, exist_ok=True)
        vh_p.write_text(json.dumps(visual_hints, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    blocking_failures: List[str] = []
    if code_rc != 0:
        blocking_failures.append(f"audit-code:{code_rep.get('status', 'FAILED')}")
    if tbl_rc != 0:
        blocking_failures.append(f"audit-tables:{tbl_rep.get('status', 'FAILED')}")
    if bio_code_rep["critical_count"] > 0:
        blocking_failures.append(f"bio-code:{bio_code_rep['critical_count']}_critical")
    if bio_tbl_rep["critical_count"] > 0:
        blocking_failures.append(f"bio-tables:{bio_tbl_rep['critical_count']}_critical")
    if reg_rep["defect_count"] > 0:
        blocking_failures.append(f"cross-round-regression:{reg_rep['defect_count']}_defects")
    if freeze_rc != 0:
        blocking_failures.append(f"freeze:{freeze_status}")
    if formula_lock_defects:
        blocking_failures.append(f"locked-formula:{len(formula_lock_defects)}_critical")

    passed = len(blocking_failures) == 0
    wf_mode_gp = str(getattr(args, "workflow_mode", "freeze") or "freeze").strip().lower()
    if wf_mode_gp == "exploration":
        # Day-0 feasibility check mode: never emits PROJECT-GATES-CLEAN or seal_eligible=True
        exp_blockers = [
            b for b in blocking_failures
            if b.startswith("audit-code:") or b.startswith("bio-code:")
        ]
        exp_passed = len(exp_blockers) == 0
        report = {
            "status": "EXPLORATION-FEASIBILITY-CHECKED" if exp_passed else "EXPLORATION-FEASIBILITY-BLOCKED",
            "workflow_mode": "EXPLORATION_UNSEALED",
            "seal_eligible": False,
            "rule_notice": "EXPLORATION_UNSEALED_CANNOT_SEAL",
            "project_dir": str(proj),
            "day0_blocking_failures": exp_blockers,
            "deferred_freeze_failures": [b for b in blocking_failures if b not in exp_blockers],
            "audit_code_status": code_rep.get("status", "UNKNOWN"),
            "bio_code": bio_code_rep,
            "bio_tables": bio_tbl_rep,
            "visual_intent_hints": visual_hints,
        }
        _write_json_out(report, args.output)
        return 0 if exp_passed else 1

    report = {
        "status": "PROJECT-GATES-CLEAN" if passed else "PROJECT-GATES-REJECTED",
        "workflow_mode": "FREEZE",
        "seal_eligible": passed,
        "static_clean_disclaimer": (
            "Passing deterministic gates is necessary but never sufficient proof of biological or causal truth; "
            "independent wet-lab and senior-scientist verification remains mandatory."
        ),
        "project_dir": str(proj),
        "blocking_failures": blocking_failures,
        "audit_code_status": code_rep.get("status", "UNKNOWN"),
        "audit_tables_status": tbl_rep.get("status", "UNKNOWN"),
        "freeze_status": freeze_status,
        "bio_code": bio_code_rep,
        "bio_tables": bio_tbl_rep,
        "formula_lock_defects": formula_lock_defects,
        "calibration_failed_engines": bio_tbl_rep.get("calibration_failed_engines", []),
        "forbidden_unadjusted_headlines": bio_tbl_rep.get("forbidden_unadjusted_headlines", []),
        "local_global_fdr_drifts": bio_tbl_rep.get("local_global_fdr_drifts", []),
        "cross_round_regression": reg_rep,
        "visual_intent_hints": visual_hints,
    }
    _write_json_out(report, args.output)
    return 0 if passed else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "init": cmd_init,
        "status": cmd_status,
        "freeze": cmd_freeze,
        "shadow-diff": cmd_shadow_diff,
        "sandbox-step": cmd_sandbox_step,
        "audit-code": cmd_audit_code,
        "audit-tables": cmd_audit_tables,
        "audit-verdict": cmd_audit_verdict,
        "cite-check": cmd_cite_check,
        "compile-docs": cmd_compile_docs,
        "export-evidence-pack": cmd_export_evidence_pack,
        "verify-evidence-binding": cmd_verify_evidence_binding,
        "audit-privacy": cmd_audit_privacy,
        "world-init": world_model.cmd_world_init,
        "world-register-cohort": world_model.cmd_world_register_cohort,
        "blind-seal": world_model.cmd_blind_seal,
        "blind-unseal": world_model.cmd_blind_unseal,
        "verify-arena-ledger": world_model.cmd_verify_arena_ledger,
        "design-power": world_model.cmd_design_power,
        "lock-assay": world_model.cmd_lock_assay,
        "probe-design": cmd_probe_design,
        "audit-transcript": cmd_audit_transcript,
        "run-calibration": cmd_run_calibration,
        "audit-endpoint-drift": cmd_audit_endpoint_drift,
        "verify-recompute": recompute_oracle.cmd_verify_recompute,
        "audit-lineage": semantic_lineage.cmd_audit_lineage,
        "lock-stage0": cmd_lock_stage0,
        "gate-project": cmd_gate_project,
    }
    return int(dispatch[args.command](args))


if __name__ == "__main__":
    raise SystemExit(main())
