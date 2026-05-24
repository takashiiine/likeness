#!/usr/bin/env python3
"""
One-shot market data pipeline for LIKENESS simulations.

  1. Yahoo GC=F  (1d/1h/5m/1m-7d)
  2. Dukascopy XAU/USD M1 (~1 year, chunked + merged)

Usage:
  python scripts/download_all_market_data.py
  python scripts/download_all_market_data.py --years 1 --skip-yahoo
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from download_dukascopy_m1 import download_range
from download_xauusd_history import download_all as download_yahoo


def main() -> None:
    parser = argparse.ArgumentParser(description="Download all XAUUSD market data")
    parser.add_argument("--years", type=float, default=1.0)
    parser.add_argument("--skip-yahoo", action="store_true")
    parser.add_argument("--skip-dukascopy", action="store_true")
    parser.add_argument("--force-dukascopy", action="store_true")
    parser.add_argument("--data-only", action="store_true", help="Download only, skip sims")
    args = parser.parse_args()

    summary = {"started_at": datetime.now().isoformat(timespec="seconds"), "steps": []}

    if not args.skip_yahoo:
        print("=== Yahoo GC=F ===")
        yahoo_meta = download_yahoo()
        summary["steps"].append({"name": "yahoo", "ok": True, "meta": yahoo_meta})
    else:
        summary["steps"].append({"name": "yahoo", "skipped": True})

    if not args.skip_dukascopy:
        print("\n=== Dukascopy XAU/USD M1 ===")
        from datetime import timedelta

        end = datetime.now().replace(hour=23, minute=59, second=59, microsecond=0)
        start = end - timedelta(days=int(args.years * 365.25))
        start = start.replace(hour=0, minute=0, second=0, microsecond=0)
        duka_meta = download_range(start, end, force=args.force_dukascopy)
        summary["steps"].append({"name": "dukascopy_m1", "ok": True, "meta": duka_meta})
    else:
        summary["steps"].append({"name": "dukascopy_m1", "skipped": True})

    summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
    out = ROOT / "Data" / "XAUUSD" / "download_summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nData download done. Summary: {out}")

    if not args.data_only:
        print("\n=== Running simulations ===")
        import run_full_pipeline

        run_full_pipeline.step_linear_sims()
        run_full_pipeline.step_m1_sim()
        print("\nAll done. See Docs/999_m1_path_comparison.md")


if __name__ == "__main__":
    main()
