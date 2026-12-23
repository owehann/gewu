#!/usr/bin/env python3
"""Deterministic exhaustive surface indexer for Gewu v3.4.0 Bicameral Council.

Eliminates file-level skipping and first-bug early stopping by indexing 100% of
active files, splitting every text/code/governance/notes/bib file into
contiguous numbered line windows with tail-half verification boundaries
(`tail_start .. line_end`), extracting all `CLAIMS_LEDGER.tsv` claim IDs, and
partitioning 100% of chunks across council seats with zero orphans.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

try:
    from evidence_pack import canonical_payload_sha256
except Exception:  # pragma: no cover - standalone fallback
    def canonical_payload_sha256(payload: Dict[str, Any], exclude_key: str = "") -> str:
        clone = {k: v for k, v in payload.items() if k != exclude_key}
        raw = json.dumps(clone, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()


SURFACE_MANIFEST_SCHEMA = "gewu.surface_manifest.v1.0"

DEFAULT_EXCLUDE_DIRS: Set[str] = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    "99_archive_superseded",
    "paper",
}

TEXT_EXTENSIONS: Set[str] = {
    ".py", ".r", ".R", ".sh", ".pbs", ".md", ".txt", ".bib", ".json", ".yaml",
    ".yml", ".tsv", ".csv", ".ok", ".typ", ".tex", ".toml", ".cff",
}

BINARY_FIGURE_EXTENSIONS: Set[str] = {".png", ".pdf", ".jpg", ".jpeg", ".tif", ".tiff"}

LARGE_TABLE_LINE_CAP = 5000


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            blk = fh.read(65536)
            if not blk:
                break
            h.update(blk)
    return h.hexdigest()


def _is_archived_dir_name(name: str) -> bool:
    low = name.lower()
    return (
        name in DEFAULT_EXCLUDE_DIRS
        or low.startswith("archive_")
        or low.startswith("99_archive")
    )


def _load_legacy_archive_paths(project_dir: Path, active_scope_config: Optional[Path]) -> Set[Path]:
    legacy: Set[Path] = set()
    if active_scope_config is None:
        return legacy
    cfg_p = Path(active_scope_config).expanduser().resolve()
    if not cfg_p.exists():
        return legacy
    data = json.loads(cfg_p.read_text(encoding="utf-8"))
    entries = data.get("immutable_legacy_archives") or []
    for item in entries:
        raw_p = item.get("path") if isinstance(item, dict) else str(item)
        if not raw_p:
            continue
        p = Path(raw_p)
        resolved = p.resolve() if p.is_absolute() else (project_dir / p).resolve()
        legacy.add(resolved)
    return legacy


def _is_under_legacy(path: Path, legacy_paths: Set[Path]) -> bool:
    rp = path.resolve()
    for lp in legacy_paths:
        if rp == lp:
            return True
        try:
            rp.relative_to(lp)
            return True
        except ValueError:
            continue
    return False


def classify_surface_category(rel_path: str) -> Optional[str]:
    p = Path(rel_path)
    name = p.name
    low = name.lower()
    suf = p.suffix.lower()

    if "claims_ledger" in low and suf in {".tsv", ".csv"}:
        return "ledger"
    if suf in {".py", ".r", ".sh", ".pbs"}:
        return "scripts"
    if suf == ".bib":
        return "citations"
    if "notes" in low and suf in {".txt", ".md"}:
        return "notes"
    if suf in {".tsv", ".csv"}:
        return "tables"
    if suf in BINARY_FIGURE_EXTENSIONS or suf == ".svg" or low.endswith(".canvas.json"):
        return "figures"
    if (
        suf in {".md", ".ok", ".typ", ".tex"}
        or "assay_lock" in low
        or "sap" in low
        or "blueprint" in low
        or "report" in low
        or "master_plan" in low
        or "evidence_bundle" in low
        or "active_scope" in low
        or "ship_gate" in low
        or "formula_and_design_card" in low
    ):
        return "governance"
    return None


def _extract_ledger_claim_ids(path: Path) -> List[str]:
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    claim_ids: List[str] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            if not reader.fieldnames:
                return []
            id_col = None
            for col in reader.fieldnames:
                if col and col.strip().lower() in {"claim_id", "id"}:
                    id_col = col
                    break
            if id_col is None:
                return []
            for row in reader:
                cid = str(row.get(id_col) or "").strip()
                if cid:
                    claim_ids.append(cid)
    except OSError:
        return []
    return sorted(set(claim_ids))


def _chunk_text_file(
    rel_path: str,
    category: str,
    lines: List[str],
    chunk_lines: int,
) -> List[Dict[str, Any]]:
    total = len(lines)
    if total == 0:
        return [
            {
                "chunk_id": f"{rel_path}#L1-L1",
                "rel_path": rel_path,
                "category": category,
                "kind": "text",
                "line_start": 1,
                "line_end": 1,
                "tail_start": 1,
                "line_count": 0,
                "chunk_sha256": sha256_bytes(b""),
            }
        ]

    windows: List[Tuple[int, int]] = []
    if category == "tables" and total > LARGE_TABLE_LINE_CAP:
        # For very large data tables (e.g., 452k-row cell metadata), verify head + mid + tail windows
        # so 100% of files remain tail-anchored without creating thousands of redundant data chunks.
        w = max(50, min(chunk_lines, 250))
        mid = max(1, total // 2 - w // 2)
        tail = max(1, total - w + 1)
        raw_w = [(1, min(w, total)), (mid, min(mid + w - 1, total)), (tail, total)]
        seen_w: Set[Tuple[int, int]] = set()
        for s, e in raw_w:
            if (s, e) not in seen_w:
                seen_w.add((s, e))
                windows.append((s, e))
    else:
        step = max(25, int(chunk_lines))
        for s in range(1, total + 1, step):
            e = min(total, s + step - 1)
            windows.append((s, e))

    chunks: List[Dict[str, Any]] = []
    for s, e in windows:
        slice_lines = lines[s - 1 : e]
        tail_start = s + (e - s) // 2
        blob = "\n".join(slice_lines).encode("utf-8", errors="replace")
        chunks.append(
            {
                "chunk_id": f"{rel_path}#L{s}-L{e}",
                "rel_path": rel_path,
                "category": category,
                "kind": "text",
                "line_start": s,
                "line_end": e,
                "tail_start": tail_start,
                "line_count": len(slice_lines),
                "chunk_sha256": sha256_bytes(blob),
            }
        )
    return chunks


def build_surface_manifest(
    project_dir: Path | str,
    *,
    active_scope_config: Optional[Path | str] = None,
    chunk_lines: int = 250,
    include_files: Optional[Sequence[Path | str]] = None,
    exclude_dirs: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Build a deterministic 100%-coverage surface manifest with line-window chunks."""
    root = Path(project_dir).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"project_dir does not exist: {root}")

    extra_excl = set(exclude_dirs or ())
    legacy_paths = _load_legacy_archive_paths(
        root, Path(active_scope_config) if active_scope_config else None
    )

    candidate_paths: List[Path] = []
    if include_files is not None:
        for item in include_files:
            p = Path(item)
            rp = p.expanduser().resolve() if p.is_absolute() else (root / p).resolve()
            if rp.is_file() and not _is_under_legacy(rp, legacy_paths):
                candidate_paths.append(rp)
    else:
        for dirpath, dirnames, filenames in os.walk(root):
            dp = Path(dirpath)
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not _is_archived_dir_name(d)
                and d not in extra_excl
                and not _is_under_legacy(dp / d, legacy_paths)
            )
            for fname in sorted(filenames):
                fp = (dp / fname).resolve()
                if _is_under_legacy(fp, legacy_paths):
                    continue
                candidate_paths.append(fp)

    files_out: List[Dict[str, Any]] = []
    chunks_out: List[Dict[str, Any]] = []
    active_claim_ids: Set[str] = set()
    category_counts: Dict[str, int] = {}

    seen_rel: Set[str] = set()
    for fp in sorted(candidate_paths, key=lambda x: str(x)):
        try:
            rel_path = fp.relative_to(root).as_posix()
        except ValueError:
            rel_path = fp.name
        if rel_path in seen_rel:
            continue
        cat = classify_surface_category(rel_path)
        if cat is None:
            continue
        seen_rel.add(rel_path)

        f_sha = sha256_file(fp)
        f_size = fp.stat().st_size
        suf = fp.suffix.lower()

        is_binary = suf in BINARY_FIGURE_EXTENSIONS
        if is_binary:
            file_chunks = [
                {
                    "chunk_id": f"{rel_path}#BIN",
                    "rel_path": rel_path,
                    "category": cat,
                    "kind": "binary",
                    "line_start": 0,
                    "line_end": 0,
                    "tail_start": 0,
                    "line_count": 0,
                    "expected_sha_prefix": f_sha[:12],
                    "chunk_sha256": f_sha,
                }
            ]
            line_count = 0
            row_count = 0
        else:
            raw_text = fp.read_text(encoding="utf-8", errors="replace")
            lines = raw_text.splitlines()
            line_count = len(lines)
            row_count = max(0, line_count - 1) if cat in {"tables", "ledger"} else 0
            file_chunks = _chunk_text_file(rel_path, cat, lines, chunk_lines=chunk_lines)
            if cat == "ledger":
                active_claim_ids.update(_extract_ledger_claim_ids(fp))

        files_out.append(
            {
                "rel_path": rel_path,
                "category": cat,
                "sha256": f_sha,
                "size_bytes": f_size,
                "line_count": line_count,
                "row_count": row_count,
                "chunk_count": len(file_chunks),
            }
        )
        chunks_out.extend(file_chunks)
        category_counts[cat] = category_counts.get(cat, 0) + 1

    manifest: Dict[str, Any] = {
        "schema_version": SURFACE_MANIFEST_SCHEMA,
        "project_dir": str(root),
        "chunk_lines": int(chunk_lines),
        "total_files": len(files_out),
        "total_chunks": len(chunks_out),
        "category_counts": dict(sorted(category_counts.items())),
        "active_claim_ids": sorted(active_claim_ids),
        "files": files_out,
        "chunks": chunks_out,
    }
    manifest["manifest_sha256"] = canonical_payload_sha256(manifest, "manifest_sha256")
    return manifest


# Preferred category-to-seat routing map for the 10-seat Forensic Verification Chamber
_CATEGORY_SEAT_AFFINITY: Dict[str, List[str]] = {
    "scripts": ["V2", "V4", "V1", "V3", "V6"],
    "tables": ["V2", "V3", "V5", "V4", "V7"],
    "figures": ["V8", "V1", "V4"],
    "notes": ["V8", "V5", "V9"],
    "citations": ["V7", "V9"],
    "ledger": ["V9", "V2", "V3"],
    "governance": ["V9", "V5", "V6", "V3"],
}


def partition_slices(
    manifest: Dict[str, Any],
    *,
    seat_ids: Sequence[str],
    mode: str = "freeze",
) -> Dict[str, Dict[str, Any]]:
    """Deterministically partition 100% of manifest chunks & claims across seats.

    Guarantees `union(assigned_chunks) == all_manifest_chunks` with zero orphans.
    """
    seats = [str(s).strip() for s in seat_ids if str(s).strip()]
    if not seats:
        raise ValueError("seat_ids must be non-empty")

    slices: Dict[str, Dict[str, Any]] = {
        sid: {
            "seat_id": sid,
            "mode": mode,
            "chunk_ids": [],
            "chunks": [],
            "assigned_files": [],
            "assigned_claim_ids": [],
        }
        for sid in seats
    }
    seat_set = set(seats)
    rr_counters: Dict[str, int] = {}

    for ch in manifest.get("chunks") or []:
        cat = str(ch.get("category") or "governance")
        preferred = [s for s in _CATEGORY_SEAT_AFFINITY.get(cat, []) if s in seat_set]
        pool = preferred if preferred else seats
        idx = rr_counters.get(cat, 0)
        chosen = pool[idx % len(pool)]
        rr_counters[cat] = idx + 1
        slices[chosen]["chunk_ids"].append(ch["chunk_id"])
        slices[chosen]["chunks"].append(ch)

    # Distribute active claim IDs deterministically across ledger/stats seats (or all seats)
    claim_pool = [s for s in ("V9", "V2", "V3", "V5") if s in seat_set] or seats
    for i, cid in enumerate(manifest.get("active_claim_ids") or []):
        chosen = claim_pool[i % len(claim_pool)]
        slices[chosen]["assigned_claim_ids"].append(cid)

    # Finalize unique sorted file lists & assert 100% chunk coverage invariant
    assigned_union: Set[str] = set()
    for sid in seats:
        sdata = slices[sid]
        sdata["assigned_files"] = sorted({c["rel_path"] for c in sdata["chunks"]})
        assigned_union.update(sdata["chunk_ids"])

    all_ids = {c["chunk_id"] for c in (manifest.get("chunks") or [])}
    if assigned_union != all_ids:
        missing = sorted(all_ids - assigned_union)
        raise AssertionError(f"Surface partition invariant violated; missing chunks: {missing[:5]}")

    return slices
