#!/usr/bin/env python3
"""Antigravity `run_workflow` entrypoint for Gewu v3.4.0 Bicameral Council.

Invoke via:
  run_workflow(
      ScriptPath=".../gewu/scripts/workflows/run_bicameral_council_workflow.py",
      Args={"project_dir": "...", "run_id": "...", "db_path": "...", "out_dir": "...", "tier": "T2", "workflow_mode": "freeze"}
  )
"""
import json
import sys
from pathlib import Path

_WF_DIR = Path(__file__).resolve().parent
_SCRIPTS_DIR = _WF_DIR.parent
for _p in (str(_WF_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bicameral_council as _bc  # noqa: E402

# Forward Antigravity workflow primitives into module globals
for _prim in ("agent", "parallel", "pipeline", "phase", "log", "with_budget", "tokens_used", "BudgetExceeded"):
    if _prim in globals():
        setattr(_bc, _prim, globals()[_prim])
        _bc.__dict__[_prim] = globals()[_prim]

_a = args  # type: ignore[name-defined]  # noqa: F821
_res = await _bc.run_council_workflow(  # type: ignore[top-level-await]  # noqa: F704
    project_dir=str(_a["project_dir"]),
    run_id=str(_a.get("run_id", "COUNCIL_RUN_01")),
    db_path=str(_a["db_path"]),
    out_dir=str(_a["out_dir"]),
    tier=str(_a.get("tier", "T2")),
    workflow_mode=str(_a.get("workflow_mode", "freeze")),
    chamber=str(_a.get("chamber", "bicameral")),
    active_scope_config=_a.get("active_scope_config"),
    include_files=_a.get("include_files"),
    chunk_lines=int(_a.get("chunk_lines", 250)),
    wave_size=int(_a.get("wave_size", 5)),
    max_sweeps=int(_a.get("max_sweeps", 3)),
    max_tokens=int(_a.get("max_tokens", 1_500_000)),
    max_agents=int(_a.get("max_agents", 28)),
    max_seconds=int(_a.get("max_seconds", 1800)),
)
print(json.dumps(_res, indent=2, ensure_ascii=False))
