"""Thin executable entrypoint for the epm-ctl workstation CLI."""

from __future__ import annotations

import importlib
from pathlib import Path
import sys


def main(argv: list[str] | None = None) -> int:
    server_root = str(Path(__file__).resolve().parents[1] / "apps" / "server")
    if server_root not in sys.path:
        sys.path.insert(0, server_root)
    cli_module = importlib.import_module("app.modules.host_agent.infrastructure.epm_ctl_cli")
    return int(cli_module.main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
