"""V12.2 extraction repair CLI."""

from __future__ import annotations

import argparse
import json

from src.event_alpha_v122.diagnostics import run_diagnostics


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["diagnose", "prepare", "score", "review", "report"], required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    if args.phase == "diagnose":
        result = run_diagnostics()
    else:
        result = {"status": "NOT_IMPLEMENTED", "phase": args.phase}
    print(json.dumps({k: result[k] for k in result if k not in {"development"}}, default=str))
    return 0 if result.get("status") not in {"DATA_BLOCKED", "NOT_IMPLEMENTED"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
