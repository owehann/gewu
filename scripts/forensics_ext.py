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
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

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
        if f.get("rule") == "FUZZY_ENTITY_REGEX_MATCH":
            out.append(f)
    out.extend(semantic_lineage.scan_python_p11_physics(path, text))
    return out
