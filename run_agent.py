#!/usr/bin/env python3
"""Run NaijaHindsight.

    python3 run_agent.py "Orders table show NULL values in customer_id since 3:00 AM. Lagos customers complaining."
    python3 run_agent.py --auto-approve "Payments dashboard is stale since 6:00 AM"
    python3 run_agent.py --json --auto-approve "..."

Stdlib only: no installs, no Docker, no API keys, no network.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "backend" / "src"))

from naijahindsight.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
