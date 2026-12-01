"""Console entry point delegating to scripts/gewu_cli.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from typing import Optional, Sequence


def _load_cli_module():
    root = Path(__file__).resolve().parents[2]
    cli_path = root / "scripts" / "gewu_cli.py"
    if not cli_path.exists():
        raise FileNotFoundError(f"Could not locate kernel CLI at {cli_path}")
    spec = importlib.util.spec_from_file_location("gewu_cli_kernel", str(cli_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load module spec from {cli_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def main(argv: Optional[Sequence[str]] = None) -> int:
    mod = _load_cli_module()
    return int(mod.main(list(argv) if argv is not None else None))


if __name__ == "__main__":
    raise SystemExit(main())
