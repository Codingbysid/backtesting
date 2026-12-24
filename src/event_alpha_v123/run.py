"""V12.3 diagnose entry. Later phases are added after the protocol freeze."""

from __future__ import annotations

import argparse
import json

from src.event_alpha_v123.feasibility import diagnose


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["diagnose", "prepare", "score", "report", "diagnostic-review"], required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    if args.phase != "diagnose":
        result = {"status": "NOT_IMPLEMENTED", "phase": args.phase}
    else:
        result = diagnose()
    print(json.dumps(result, default=str))
    return 0 if result.get("status") == "DIAGNOSED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
