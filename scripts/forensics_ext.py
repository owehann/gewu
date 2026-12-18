#!/usr/bin/env python3
"""
forensics_ext.py — Upstreamed Trajectory Forensics, External Held-Out Calibration
Runner, and Day-0 Endpoint-Drift Auditor for Gewu (格物) Empirical Research OS
(100% Python 3.9+ stdlib, zero hardcoded workspace paths).
"""
# UNIT_OF_INFERENCE: governance_audit_record
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple
import xml.etree.ElementTree as ET
import zipfile

_TMP_CMD_STAGE_RE = re.compile(
    r"[/]tmp/(?:gse|raw|data|slice|cohort|dataset|fastq|bam|h5ad)",
    flags=re.IGNORECASE,
)


def _write_json_out(data: Any, output_path: Optional[str]) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)


def _sha256_local(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# 1. audit-transcript (antigravity | generic-jsonl)
# ---------------------------------------------------------------------------
def _extract_tool_events(obj: Dict[str, Any], fmt: str) -> Tuple[str, int, List[Tuple[str, Dict[str, Any]]]]:
    if fmt == "antigravity":
        stype = str(obj.get("type", ""))
        toks = int(obj.get("input_tokens") or 0) + int(obj.get("cache_read_tokens") or 0)
        calls: List[Tuple[str, Dict[str, Any]]] = []
        for tc in obj.get("tool_calls") or []:
            tname = str(tc.get("name", ""))
            targs = tc.get("args") if isinstance(tc.get("args"), dict) else {}
            calls.append((tname, targs))
        return stype, toks, calls

    # generic-jsonl format
    stype = str(obj.get("event") or obj.get("type") or "")
    toks = int(obj.get("tokens") or obj.get("input_tokens") or 0)
    calls = []
    if obj.get("tool_calls") and isinstance(obj["tool_calls"], list):
        for tc in obj["tool_calls"]:
            tname = str(tc.get("name") or tc.get("tool") or "")
            targs = tc.get("arguments") or tc.get("args") or {}
            if isinstance(targs, str):
                try:
                    targs = json.loads(targs)
                except json.JSONDecodeError:
                    targs = {}
            calls.append((tname, targs if isinstance(targs, dict) else {}))
    elif obj.get("tool") or obj.get("tool_name"):
        tname = str(obj.get("tool") or obj.get("tool_name") or "")
        targs = obj.get("arguments") or obj.get("args") or {}
        if isinstance(targs, str):
            try:
                targs = json.loads(targs)
            except json.JSONDecodeError:
                targs = {}
        calls.append((tname, targs if isinstance(targs, dict) else {}))
    return stype, toks, calls


def cmd_audit_transcript(args: argparse.Namespace) -> int:
    t_path = Path(args.transcript).resolve()
    if not t_path.exists():
        _write_json_out({"status": "ERROR", "detail": f"Transcript not found: {args.transcript}"}, args.output)
        return 1

    fmt = args.format
    total_steps = 0
    compaction_count = 0
    peak_tokens = 0
    invoke_subagent_steps: List[int] = []
    day0_edit_steps: List[Tuple[int, str]] = []
    review_write_steps: List[Tuple[int, str]] = []
    script_exec_steps: List[Tuple[int, str]] = []
    code_edit_steps: List[Tuple[int, str]] = []
    audit_cmd_steps: List[Tuple[int, str]] = []
    tmp_cmd_steps: List[Tuple[int, str]] = []

    with open(t_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                continue
            total_steps += 1
            sidx = int(obj.get("step_index") if obj.get("step_index") is not None else (obj.get("step") if obj.get("step") is not None else total_steps - 1))
            stype, toks, calls = _extract_tool_events(obj, fmt)
            if stype.upper() in {"CHECKPOINT", "COMPACTION"}:
                compaction_count += 1
            if toks > peak_tokens:
                peak_tokens = toks

            for tname, targs in calls:
                tlow = tname.lower()
                if tlow in {"invoke_subagent", "spawn_agent", "subagent"}:
                    invoke_subagent_steps.append(sidx)
                elif tlow in {"write_file", "edit_file", "replace_file_content", "write", "edit"}:
                    fpath = str(targs.get("Path") or targs.get("path") or targs.get("file_path") or "").strip().strip('"').strip("'")
                    fname = Path(fpath).name if fpath else ""
                    if "DAY0_CONTRACT" in fname:
                        day0_edit_steps.append((sidx, fpath))
                    if fname and any(k in fname.lower() for k in ("review", "verdict", "tribunal")) and "00_governance" in fpath:
                        review_write_steps.append((sidx, fpath))
                    if fpath.endswith((".py", ".R", ".r")) and ("scripts/" in fpath or "src/" in fpath):
                        code_edit_steps.append((sidx, fpath))
                elif tlow in {"run_command", "bash", "shell", "exec"}:
                    cmd = str(targs.get("CommandLine") or targs.get("command") or targs.get("cmd") or "")
                    if any(k in cmd for k in ("01_", "01b_", "02_", "03_", "scripts/0")):
                        if "audit-code" not in cmd and "audit-tables" not in cmd:
                            script_exec_steps.append((sidx, cmd[:140]))
                    if any(k in cmd for k in ("audit-code", "audit-math", "audit-tables", "audit-verdict", "unittest", "pytest")):
                        audit_cmd_steps.append((sidx, cmd[:140]))
                    if _TMP_CMD_STAGE_RE.search(cmd):
                        tmp_cmd_steps.append((sidx, cmd[:140]))

    findings: List[Dict[str, Any]] = []
    if review_write_steps and len(invoke_subagent_steps) == 0:
        findings.append(
            {
                "rule": "COSPLAY_TRIBUNAL_VIOLATION",
                "severity": "CRITICAL",
                "detail": f"Authoring session wrote {len(review_write_steps)} governance review/verdict file(s) with 0 subagent invocations",
            }
        )
    if day0_edit_steps and script_exec_steps:
        first_exec = min(s for s, _ in script_exec_steps)
        last_day0 = max(s for s, _ in day0_edit_steps)
        if last_day0 > first_exec:
            findings.append(
                {
                    "rule": "POST_HOC_DAY0_BACKFILL",
                    "severity": "HIGH",
                    "detail": f"DAY0_CONTRACT edited at step {last_day0} after analytical scripts ran at step {first_exec}",
                }
            )
    if code_edit_steps:
        last_code = max(s for s, _ in code_edit_steps)
        last_audit = max((s for s, _ in audit_cmd_steps), default=-1)
        if last_code > last_audit:
            findings.append(
                {
                    "rule": "UNAUDITED_CODE_AFTER_LAST_EDIT",
                    "severity": "HIGH",
                    "detail": f"Last script edit at step {last_code} occurred after last deterministic audit at step {last_audit}",
                }
            )
    if tmp_cmd_steps:
        findings.append(
            {
                "rule": "EPHEMERAL_TMP_COMMAND_USAGE",
                "severity": "HIGH",
                "detail": f"{len(tmp_cmd_steps)} shell command(s) staged raw study assets under temporary /tmp storage",
            }
        )
    if compaction_count > 0 or peak_tokens > args.peak_token_warn:
        findings.append(
            {
                "rule": "CONTEXT_COMPACTION_DRIFT_RISK",
                "severity": "WARNING",
                "detail": f"Peak tokens={peak_tokens}, compaction_count={compaction_count}",
            }
        )

    crit = sum(1 for f in findings if f["severity"] == "CRITICAL")
    high = sum(1 for f in findings if f["severity"] == "HIGH")
    flagged = crit > 0 or (args.strict and high > 0)
    report = {
        "status": "TRAJECTORY-FLAGGED" if (crit > 0 or high > 0) else "TRAJECTORY-CLEAN",
        "format": fmt,
        "total_steps": total_steps,
        "peak_context_tokens": peak_tokens,
        "compaction_count": compaction_count,
        "invoke_subagent_count": len(invoke_subagent_steps),
        "critical_count": crit,
        "high_count": high,
        "findings": findings,
    }
    _write_json_out(report, args.output)
    return 1 if flagged else 0


# ---------------------------------------------------------------------------
# 2. run-calibration (--vault-dir <EXTERNAL_DIR>, two-tier smoke vs external)
# ---------------------------------------------------------------------------
def _is_under_dir(candidate: Path, parent: Path) -> bool:
    try:
        candidate.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _run_cli_json(gewu_cli_path: Path, cli_args: List[str]) -> Tuple[int, Dict[str, Any]]:
    proc = subprocess.run(
        [sys.executable, str(gewu_cli_path)] + cli_args,
        capture_output=True,
        text=True,
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = {"raw_stdout": proc.stdout, "raw_stderr": proc.stderr}
    return proc.returncode, payload


def cmd_run_calibration(
    args: argparse.Namespace,
    *,
    gewu_cli_path: Path,
    package_root: Path,
) -> int:
    vault_dir = Path(args.vault_dir).resolve()
    manifest_p = vault_dir / "VAULT_MANIFEST.tsv"
    pos_dir = vault_dir / "positive"
    neg_dir = vault_dir / "negative"

    fixture_files = sorted(
        p for sub in (pos_dir, neg_dir) if sub.exists() for p in sub.rglob("*") if p.is_file()
    )
    if not fixture_files:
        _write_json_out({"status": "ERROR", "detail": f"No fixtures found under {vault_dir}"}, args.output)
        return 1

    if args.mode == "lock":
        with open(manifest_p, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, delimiter="\t")
            writer.writerow(["rel_path", "sha256", "bytes", "role"])
            for f in fixture_files:
                rel = f.relative_to(vault_dir).as_posix()
                role = "POSITIVE" if rel.startswith("positive/") else "NEGATIVE"
                writer.writerow([rel, _sha256_local(f), str(f.stat().st_size), role])
        vault_integrity = "LOCKED"
        tamper_details: List[str] = []
    else:
        if not manifest_p.exists():
            _write_json_out(
                {"status": "CALIBRATION-FAILED", "detail": f"Missing manifest {manifest_p.name}; run --mode lock first"},
                args.output,
            )
            return 1
        tamper_details = []
        with open(manifest_p, "r", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh, delimiter="\t"))
        locked_map = {r["rel_path"]: r for r in rows}
        current_rels = {f.relative_to(vault_dir).as_posix() for f in fixture_files}
        for rel in sorted(set(locked_map) | current_rels):
            if rel not in locked_map:
                tamper_details.append(f"Unexpected added fixture: {rel}")
            elif rel not in current_rels:
                tamper_details.append(f"Missing locked fixture: {rel}")
            else:
                if _sha256_local(vault_dir / rel) != locked_map[rel]["sha256"]:
                    tamper_details.append(f"SHA-256 mismatch on {rel}")
        vault_integrity = "INTACT" if not tamper_details else "TAMPERED"

    pos_results: List[Dict[str, Any]] = []
    neg_results: List[Dict[str, Any]] = []
    ledger_p = pos_dir / "CLAIMS_LEDGER.tsv"

    for f in fixture_files:
        rel = f.relative_to(vault_dir).as_posix()
        is_pos = rel.startswith("positive/")
        if f.suffix in {".py", ".R", ".r"}:
            _, base_rep = _run_cli_json(gewu_cli_path, ["audit-code", "--target-dir", str(f), "--strict"])
            all_f = list(base_rep.get("findings") or [])
            crit = [x for x in all_f if x.get("severity") == "CRITICAL"]
            high = [x for x in all_f if x.get("severity") == "HIGH"]
            rec = {
                "fixture": rel,
                "kind": "code",
                "critical": len(crit),
                "high": len(high),
                "rules_triggered": sorted({x.get("rule", "") for x in all_f}),
                "passed": (len(crit) == 0 and len(high) == 0) if is_pos else (len(crit) >= 1),
            }
            (pos_results if is_pos else neg_results).append(rec)
        elif f.suffix == ".md" and "verdict" in f.name.lower():
            av_args = ["audit-verdict", "--verdict", str(f), "--roots", str(vault_dir)]
            if ledger_p.exists():
                av_args.extend(["--ledger", str(ledger_p)])
            rc, av_rep = _run_cli_json(gewu_cli_path, av_args)
            rec = {
                "fixture": rel,
                "kind": "verdict",
                "verdict_status": av_rep.get("status"),
                "defects": [d.get("rule") for d in av_rep.get("defects", [])],
                "passed": (rc == 0 and av_rep.get("status") == "ADMISSIBLE") if is_pos else (rc != 0 and av_rep.get("status") == "INADMISSIBLE"),
            }
            (pos_results if is_pos else neg_results).append(rec)

    pos_fp = sum(1 for r in pos_results if not r["passed"])
    neg_caught = sum(1 for r in neg_results if r["passed"])
    ok = (
        vault_integrity in {"LOCKED", "INTACT"}
        and pos_fp == 0
        and neg_caught == len(neg_results)
        and len(pos_results) >= 1
        and len(neg_results) >= 1
    )

    is_smoke = (args.tier_mode == "smoke") or _is_under_dir(vault_dir, package_root)
    if ok:
        status = "SMOKE-TEST-CLEAN" if is_smoke else "CALIBRATION-VERIFIED"
    else:
        status = "CALIBRATION-FAILED"

    report = {
        "status": status,
        "calibration_scope": "IN_REPO_SMOKE_ONLY" if is_smoke else "EXTERNAL_HELD_OUT",
        "mode": args.mode,
        "vault_dir": vault_dir.name,
        "vault_integrity": vault_integrity,
        "tamper_details": tamper_details,
        "positive_total": len(pos_results),
        "positive_false_positives": pos_fp,
        "negative_total": len(neg_results),
        "negative_caught": neg_caught,
        "positive_results": pos_results,
        "negative_results": neg_results,
    }
    _write_json_out(report, args.output)
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# 3. audit-endpoint-drift (DAY0_CONTRACT.md vs CLAIMS_LEDGER.tsv)
# ---------------------------------------------------------------------------
def _extract_registered_tokens(text: str) -> Tuple[Set[str], Set[str]]:
    """Extract registered file paths/stems and metric/code tokens from Day-0 / Decisions."""
    files: Set[str] = set()
    tokens: Set[str] = set()
    for m in re.finditer(r"`([^`\n]+)`", text):
        raw = m.group(1).strip()
        if "/" in raw or raw.endswith((".tsv", ".csv", ".json")):
            files.add(raw)
            files.add(Path(raw).name)
        else:
            for part in re.split(r"[\s,;:|]+", raw):
                if part:
                    tokens.add(part)
    # Also scan bare relative paths in plain text
    for m in re.finditer(r"\b(?:results|data)/[A-Za-z0-9_./-]+\.(?:tsv|csv)\b", text):
        files.add(m.group(0))
        files.add(Path(m.group(0)).name)
    return files, tokens


def cmd_audit_endpoint_drift(
    args: argparse.Namespace,
    *,
    read_table_rows: Callable[[Path], Tuple[List[str], List[Dict[str, str]]]],
) -> int:
    day0_p = Path(args.day0).resolve()
    ledger_p = Path(args.ledger).resolve()
    if not day0_p.exists() or not ledger_p.exists():
        _write_json_out({"status": "ERROR", "detail": "Missing DAY0_CONTRACT or CLAIMS_LEDGER file"}, args.output)
        return 1

    day0_text = day0_p.read_text(encoding="utf-8", errors="replace")
    day0_files, day0_tokens = _extract_registered_tokens(day0_text)

    dec_files: Set[str] = set()
    dec_tokens: Set[str] = set()
    if args.decisions:
        dec_p = Path(args.decisions).resolve()
        if dec_p.exists():
            dec_files, dec_tokens = _extract_registered_tokens(dec_p.read_text(encoding="utf-8", errors="replace"))

    _, ledger_rows = read_table_rows(ledger_p)
    prereg_cnt = 0
    amended_cnt = 0
    exploratory_declared_cnt = 0
    post_hoc_claims: List[Dict[str, Any]] = []

    for row in ledger_rows:
        cid = str(row.get("claim_id") or "").strip()
        if not cid:
            continue
        src = str(row.get("source_table") or "").strip()
        src_base = Path(src).name if src else ""
        mcol = str(row.get("metric_col") or "").strip()
        notes = str(row.get("notes") or "").lower()

        in_day0 = (
            cid in day0_tokens
            or cid in day0_text
            or (src in day0_files or src_base in day0_files)
            or (mcol and mcol in day0_tokens)
        )
        in_dec = (
            cid in dec_tokens
            or (src in dec_files or src_base in dec_files)
            or (mcol and mcol in dec_tokens)
        )
        if in_day0:
            prereg_cnt += 1
        elif in_dec:
            amended_cnt += 1
        elif "exploratory" in notes or "post_hoc" in notes or "post-hoc" in notes:
            exploratory_declared_cnt += 1
        else:
            post_hoc_claims.append(
                {
                    "claim_id": cid,
                    "source_table": src,
                    "metric_col": mcol,
                    "classification": "EXPLORATORY_POST_HOC",
                    "detail": "Primary claim endpoint/table absent from DAY0_CONTRACT.md and DECISIONS.md",
                }
            )

    total = prereg_cnt + amended_cnt + exploratory_declared_cnt + len(post_hoc_claims)
    drift = len(post_hoc_claims) > 0
    report = {
        "status": "ENDPOINT-DRIFT-DETECTED" if drift else "ENDPOINTS-ALIGNED",
        "total_claims": total,
        "preregistered_count": prereg_cnt,
        "decision_amended_count": amended_cnt,
        "exploratory_declared_count": exploratory_declared_cnt,
        "post_hoc_count": len(post_hoc_claims),
        "post_hoc_claims": post_hoc_claims,
    }
    _write_json_out(report, args.output)
    if args.strict and drift:
        return 1
    return 0


# ---------------------------------------------------------------------------
# 4. P11 Measurement-Physics & Clinical-Antonym Forensics Bridge
# ---------------------------------------------------------------------------
def scan_python_p11_physics_and_antonyms(path: Path, text: str) -> List[Dict[str, Any]]:
    """Run P11 Python physics (AnnData raw mean, spatial pixel-as-micron) & clinical antonym regex forensics."""
    scripts_dir = Path(__file__).resolve().parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import semantic_lineage  # noqa: E402

    out: List[Dict[str, Any]] = []
    for f in semantic_lineage.scan_python_p10_anti_cosplay(path, text):
        if f.get("rule") in {"FUZZY_ENTITY_REGEX_MATCH", "REGEX_BOUNDARY_TIMEPOINT_LEAK"}:
            out.append(f)
    out.extend(semantic_lineage.scan_python_p11_physics(path, text))
    out.extend(scan_regex_boundary_timepoint_leak(path, text))
    return out


# ---------------------------------------------------------------------------
# 5. v3.2.0 L0 Raw Clinical Excel Comment Intake, Chronology & Regex Guards
# ---------------------------------------------------------------------------
_EXCEL_SKIP_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "venv",
    ".venv",
    "99_archive_superseded",
}
_BARE_EXCEL_READ_RE = re.compile(
    r"(?:pd|pandas)\.read_excel\s*\(|"
    r"openpyxl\.load_workbook\s*\([^)]*read_only\s*=\s*True|"
    r"(?:readxl::)?read_excel\s*\(|"
    r"(?:openxlsx::)?read\.xlsx\s*\("
)
_EXCEL_COMMENT_PARSE_RE = re.compile(
    r"(?:threadedComments|xl/comments|\.comment\b|zipfile\.ZipFile|comments_extracted|"
    r"read_excel_comments|EXCEL_COMMENTS_PARSED:|EXCEL_COMMENTS_VERIFIED:)",
    re.IGNORECASE,
)
_CLINICAL_EXCEL_HINT_RE = re.compile(
    r"(?i)(?:clinical|patient|sample|cohort|tube|specimen|metadata|meta|manifest|oncology|survival|master_clinical)"
)


def _extract_xlsx_nonempty_comments(xlsx_path: Path) -> List[str]:
    """Read xl/comments*.xml and xl/threadedComments/*.xml from an .xlsx/.xlsm ZIP archive."""
    comments: List[str] = []
    try:
        with zipfile.ZipFile(xlsx_path, "r") as zf:
            members = [
                m
                for m in zf.namelist()
                if re.match(r"^xl/(?:comments\d*\.xml|threadedComments/[^/]+\.xml)$", m, re.IGNORECASE)
            ]
            for m in sorted(members):
                try:
                    raw_xml = zf.read(m)
                    root = ET.fromstring(raw_xml)
                except Exception:
                    continue
                for elem in root.iter():
                    tag = elem.tag.rsplit("}", 1)[-1].lower()
                    if tag in {"text", "t"} and elem.text and elem.text.strip():
                        comments.append(elem.text.strip())
    except (zipfile.BadZipFile, OSError):
        return []
    return comments


def scan_code_unparsed_excel_intake(path: Path, text: str) -> List[Dict[str, Any]]:
    """Flag clinical/sample Excel ingestion scripts using bare read_excel without XML comment parsing."""
    if _EXCEL_COMMENT_PARSE_RE.search(text):
        return []
    findings: List[Dict[str, Any]] = []
    if not _CLINICAL_EXCEL_HINT_RE.search(f"{path.name}\n{text}"):
        return []
    for ln_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        if _BARE_EXCEL_READ_RE.search(line):
            findings.append(
                {
                    "file": str(path),
                    "line": ln_no,
                    "rule": "UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS",
                    "severity": "CRITICAL",
                    "detail": (
                        f"Bare Excel reader in '{path.name}:L{ln_no}' ingests clinical/sample workbook without "
                        "parsing xl/comments*.xml or xl/threadedComments/*.xml (add XML comment extraction or "
                        "# EXCEL_COMMENTS_PARSED: after verifying zero comments)."
                    ),
                }
            )
            break
    return findings


def scan_excel_comments_and_intake(
    project_dir: Path,
    code_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Scan all .xlsx/.xlsm archives for non-empty XML comments and verify upstream scripts parse them."""
    proj = Path(project_dir).resolve()
    cdir = Path(code_dir).resolve() if code_dir else proj
    workbooks_with_comments: List[Tuple[Path, int]] = []
    if proj.exists():
        for fp in sorted(proj.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in {".xlsx", ".xlsm"}:
                continue
            if any(
                part in _EXCEL_SKIP_DIRS or part.startswith(".") or part.lower().startswith("99_archive") or part.lower().startswith("archive_")
                for part in fp.relative_to(proj).parts
            ):
                continue
            cmts = _extract_xlsx_nonempty_comments(fp)
            if cmts:
                workbooks_with_comments.append((fp, len(cmts)))
    if not workbooks_with_comments:
        return []

    bare_scripts: List[Tuple[Path, int]] = []
    any_parser_found = False
    if cdir.exists():
        for fp in sorted(cdir.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in {".py", ".r"}:
                continue
            if "test_" in fp.name or fp.parent.name == "tests":
                continue
            if any(
                part in _EXCEL_SKIP_DIRS or part.startswith(".") or part.lower().startswith("99_archive") or part.lower().startswith("archive_")
                for part in fp.relative_to(cdir).parts
            ):
                continue
            txt = fp.read_text(encoding="utf-8", errors="replace")
            if _EXCEL_COMMENT_PARSE_RE.search(txt):
                any_parser_found = True
            elif _BARE_EXCEL_READ_RE.search(txt):
                m = _BARE_EXCEL_READ_RE.search(txt)
                ln = txt[: m.start()].count("\n") + 1 if m else 1
                bare_scripts.append((fp, ln))

    findings: List[Dict[str, Any]] = []
    if bare_scripts or not any_parser_found:
        for wb_path, n_cmts in workbooks_with_comments:
            rel_wb = str(wb_path.relative_to(proj))
            offenders = ", ".join(f"{p.name}:L{ln}" for p, ln in bare_scripts[:5]) or "no XML comment parser found"
            findings.append(
                {
                    "rule": "UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS",
                    "severity": "CRITICAL",
                    "file": rel_wb,
                    "comment_count": n_cmts,
                    "detail": (
                        f"Workbook '{rel_wb}' contains {n_cmts} non-empty XML comment(s) "
                        f"(xl/comments*.xml or xl/threadedComments/*.xml), but upstream ingestion uses bare "
                        f"read_excel without comment parsing ({offenders})."
                    ),
                }
            )
    return findings


def _parse_iso_or_common_date(val: str) -> Optional[_dt.date]:
    s = str(val or "").strip()
    if not s or s.lower() in {"na", "nan", "none", "null", "n/a", "-"}:
        return None
    s = re.split(r"[T\s]", s, maxsplit=1)[0]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%Y%m%d"):
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _timepoint_rank(val: str) -> Optional[float]:
    s = str(val or "").strip().lower()
    if not s:
        return None
    if re.search(r"\b(?:pre|baseline|screen|screening|t0|d0|w0|m0|c1d1)\b", s):
        return 0.0
    m = re.search(r"\b(?:(\d+)\s*m(?:onth)?s?_?post|post_?(\d+)\s*m)\b", s)
    if m:
        num = m.group(1) or m.group(2)
        return float(num) * 30.0
    m2 = re.search(r"\b(?:t|v|tp|visit|cycle|c|w|week|d|day)(\d+)\b", s)
    if m2:
        prefix = s[m2.start(): m2.start(1)]
        val_n = float(m2.group(1))
        if prefix.startswith(("w",)):
            return val_n * 7.0
        if prefix.startswith(("c", "v", "t")):
            return val_n * 14.0
        return val_n
    if re.search(r"\b(?:post|on_?tx|follow_?up|eot|progression|relapse)\b", s):
        return 100.0
    return None


def audit_chronological_tube_dates(
    table_path: Path,
    fieldnames: Sequence[str],
    rows: Sequence[Dict[str, str]],
) -> List[Dict[str, Any]]:
    """Detect same-subject chronological inversions and >=95% sequential tube-ID date outliers."""
    findings: List[Dict[str, Any]] = []
    if len(rows) < 2:
        return findings

    rel = table_path.name
    cols = list(fieldnames)

    # 1. Paired wide pre/post date columns
    pre_date_cols = [c for c in cols if re.search(r"(?i)(?:pre|baseline|t0|start).*date|date.*(?:pre|baseline)", c)]
    post_date_cols = [c for c in cols if re.search(r"(?i)(?:post|followup|follow_up|pb2|eot|death).*date|date.*(?:post|followup)", c)]
    if pre_date_cols and post_date_cols:
        pc, qc = pre_date_cols[0], post_date_cols[0]
        for idx, r in enumerate(rows, start=2):
            d_pre = _parse_iso_or_common_date(r.get(pc, ""))
            d_post = _parse_iso_or_common_date(r.get(qc, ""))
            if d_pre and d_post and d_post < d_pre:
                findings.append(
                    {
                        "rule": "CHRONOLOGICAL_TUBE_DATE_ANOMALY",
                        "severity": "HIGH",
                        "file": rel,
                        "row": idx,
                        "detail": (
                            f"Chronological inversion at row {idx}: {qc}={d_post.isoformat()} precedes "
                            f"{pc}={d_pre.isoformat()}."
                        ),
                    }
                )

    # 2. Long-format subject + timepoint + draw date inversions
    subj_col = next((c for c in cols if re.match(r"(?i)^(?:patient|subject|donor|case)(?:_id)?$", c)), None)
    tp_col = next((c for c in cols if re.match(r"(?i)^(?:timepoint|visit|phase|stage_tp|tp|landmark)$", c)), None)
    date_col = next(
        (
            c
            for c in cols
            if re.search(r"(?i)(?:collection|draw|sample|tube|blood|biopsy)_date|^date_collected$|^sample_date$|^date$", c)
        ),
        None,
    )
    if subj_col and tp_col and date_col:
        by_subj: Dict[str, List[Tuple[float, _dt.date, int, str]]] = {}
        for idx, r in enumerate(rows, start=2):
            s_id = str(r.get(subj_col) or "").strip()
            tp_r = _timepoint_rank(r.get(tp_col, ""))
            dt = _parse_iso_or_common_date(r.get(date_col, ""))
            if s_id and tp_r is not None and dt is not None:
                by_subj.setdefault(s_id, []).append((tp_r, dt, idx, str(r.get(tp_col) or "")))
        for s_id, items in by_subj.items():
            if len(items) < 2:
                continue
            items.sort(key=lambda x: x[0])
            for a, b in zip(items, items[1:]):
                if b[0] > a[0] and b[1] < a[1]:
                    findings.append(
                        {
                            "rule": "CHRONOLOGICAL_TUBE_DATE_ANOMALY",
                            "severity": "HIGH",
                            "file": rel,
                            "row": b[2],
                            "subject": s_id,
                            "detail": (
                                f"Subject '{s_id}' later timepoint '{b[3]}' ({b[1].isoformat()}) precedes "
                                f"earlier timepoint '{a[3]}' ({a[1].isoformat()})."
                            ),
                        }
                    )

    # 3. Sequential tube-ID monotonicity outlier check (strictly requires >=10 rows & >=95% monotonicity)
    tube_col = next(
        (c for c in cols if re.match(r"(?i)^(?:tube|aliquot|specimen|vial|sample|barcode)(?:_id|_code|_num)?$", c)),
        None,
    )
    if tube_col and date_col:
        parsed_tubes: List[Tuple[str, int, _dt.date, int, str]] = []
        for idx, r in enumerate(rows, start=2):
            raw_tid = str(r.get(tube_col) or "").strip()
            m_tid = re.match(r"^([A-Za-z_-]{0,6})(\d{2,6})$", raw_tid)
            dt = _parse_iso_or_common_date(r.get(date_col, ""))
            if m_tid and dt is not None:
                parsed_tubes.append((m_tid.group(1).upper(), int(m_tid.group(2)), dt, idx, raw_tid))

        by_prefix: Dict[str, List[Tuple[int, _dt.date, int, str]]] = {}
        for pfx, num, dt, idx, raw_tid in parsed_tubes:
            by_prefix.setdefault(pfx, []).append((num, dt, idx, raw_tid))

        for pfx, items in by_prefix.items():
            if len(items) < 10:
                continue
            items.sort(key=lambda x: x[0])
            # Evaluate neighbor-consistent monotonicity (ignore 1-2 isolated spikes when computing baseline)
            n = len(items)
            non_dec_pairs = sum(1 for i in range(n - 1) if items[i][1] <= items[i + 1][1])
            mono_frac = non_dec_pairs / float(n - 1)
            # An isolated outlier breaks at most 1-2 adjacent pairs; check if removing <=2 outliers yields >=95%
            if mono_frac < 0.85:
                continue
            outliers: List[Tuple[int, str, _dt.date, _dt.date, _dt.date]] = []
            for i in range(1, n - 1):
                prev_d, cur_d, next_d = items[i - 1][1], items[i][1], items[i + 1][1]
                if prev_d <= next_d:
                    # Strictly outside [prev_d, next_d] by > 14 days
                    if cur_d < prev_d and (prev_d - cur_d).days > 14:
                        outliers.append((items[i][2], items[i][3], cur_d, prev_d, next_d))
                    elif cur_d > next_d and (cur_d - next_d).days > 14:
                        outliers.append((items[i][2], items[i][3], cur_d, prev_d, next_d))
            # Confirm remaining sequence (excluding these 1-2 outliers) is >=95% monotonic
            if 1 <= len(outliers) <= 2:
                out_ids = {o[1] for o in outliers}
                clean_seq = [it for it in items if it[3] not in out_ids]
                clean_pairs = sum(1 for i in range(len(clean_seq) - 1) if clean_seq[i][1] <= clean_seq[i + 1][1])
                clean_frac = clean_pairs / float(max(1, len(clean_seq) - 1))
                if clean_frac >= 0.95:
                    for row_i, tid_s, cur_d, prev_d, next_d in outliers:
                        findings.append(
                            {
                                "rule": "CHRONOLOGICAL_TUBE_DATE_ANOMALY",
                                "severity": "HIGH",
                                "file": rel,
                                "row": row_i,
                                "tube_id": tid_s,
                                "detail": (
                                    f"Sequential tube '{tid_s}' ({date_col}={cur_d.isoformat()}) breaks "
                                    f"{clean_frac * 100:.1f}% chronological tube monotonicity "
                                    f"(neighbors {prev_d.isoformat()} .. {next_d.isoformat()}); check for mis-pasted date."
                                ),
                            }
                        )
    return findings


_TIMEPOINT_SHORT_TOKEN_RE = re.compile(
    r"(?i)(?:^|[|(\s_-])(c\d+d\d+|d\d+|t\d+|w\d+|m\d+|v\d+|tp\d+|day\d+|week\d+|cycle\d+)(?:$|[|)\s_-])"
)
_REGEX_BOUNDARY_ANCHOR_RE = re.compile(r"(\\b|\^|\$|\(\?<!|\(\?!|\\A|\\Z|\\<|\\>|\[\^0-9\]|\(\?!\\d\))")
_PY_R_REGEX_CALL_RE = re.compile(
    r"(?:re\.(?:search|match|findall|sub|compile)|\.str\.(?:contains|match|extract)|"
    r"\b(?:grepl|grep|regexpr|str_detect|str_which)\b)\s*\(\s*[rRuUbB]?(['\"])([^'\"]{2,80})\1([^)\n]*)\)"
)


def scan_regex_boundary_timepoint_leak(path: Path, text: str) -> List[Dict[str, Any]]:
    """Detect unanchored short-prefix timepoint regexes (e.g. 'c1d1' matching 'C1D15', 't1' matching 'T10')."""
    if "# REGEX_ANCHORED_OK:" in text or "# EXACT_ENTITY_MATCH_VERIFIED:" in text:
        return []
    findings: List[Dict[str, Any]] = []
    seen_lines: Set[int] = set()
    for ln_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        for m in _PY_R_REGEX_CALL_RE.finditer(line):
            pat = m.group(2)
            tail = m.group(3) or ""
            if re.search(r"fixed\s*=\s*TRUE|regex\s*=\s*False", tail, re.IGNORECASE):
                continue
            if _REGEX_BOUNDARY_ANCHOR_RE.search(pat):
                continue
            tm = _TIMEPOINT_SHORT_TOKEN_RE.search(pat)
            if tm and ln_no not in seen_lines:
                seen_lines.add(ln_no)
                findings.append(
                    {
                        "file": str(path),
                        "line": ln_no,
                        "rule": "REGEX_BOUNDARY_TIMEPOINT_LEAK",
                        "severity": "HIGH",
                        "detail": (
                            f"Unanchored timepoint regex '{pat}' (token '{tm.group(1)}') lacks word/digit "
                            "boundaries (\\b / ^ / $ / (?!\\d)) and risks leaking longer timepoints "
                            "(e.g. 'c1d1' matching 'C1D15' or 'd1' matching 'd14')."
                        ),
                    }
                )
    return findings
