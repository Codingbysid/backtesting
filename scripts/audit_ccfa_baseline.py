"""Run the V1 replay section of the V2 study. Does not touch the production database."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_ccfa_v2_research import main

if __name__ == "__main__":
    main()
