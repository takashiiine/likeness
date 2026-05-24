#!/usr/bin/env python3
"""
Full LIKENESS automation pipeline:

  1. Download market data (Yahoo + Dukascopy M1)
  2. Linear copy sims (ex-5/19, 5/19)
  3. M1 path-based sim comparison

Usage:
  python scripts/run_full_pipeline.py
  python scripts/run_full_pipeline.py --skip-download
  python scripts/run_full_pipeline.py --skip-download --only-m1
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

M1_MERGED = ROOT / "Data" / "XAUUSD" / "dukascopy" / "XAUUSD_M1_merged.csv"


def step_download(years: float, force_duka: bool) -> dict:
    from download_all_market_data import main as _unused  # noqa: F401
    import download_dukascopy_m1
    import download_xauusd_history
    from datetime import timedelta

    out = {"yahoo": None, "dukascopy": None}
    print("\n=== [1/4] Yahoo GC=F ===")
    out["yahoo"] = download_xauusd_history.download_all()

    print("\n=== [2/4] Dukascopy XAU/USD M1 ===")
    end = datetime.now().replace(hour=23, minute=59, second=59, microsecond=0)
    start = end - timedelta(days=int(years * 365.25))
    start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    out["dukascopy"] = download_dukascopy_m1.download_range(start, end, force=force_duka)
    return out


def step_linear_sims() -> None:
    print("\n=== [3/4] Linear copy simulations ===")
    import simulate_999_copy_hfm_micro

    simulate_999_copy_hfm_micro.main()
    import simulate_999_may19

    simulate_999_may19.main()


def step_m1_sim() -> None:
    print("\n=== [4/4] M1 path simulation ===")
    if not M1_MERGED.exists():
        raise FileNotFoundError(f"M1 data missing: {M1_MERGED}. Run without --skip-download.")
    import simulate_999_m1_path

    simulate_999_m1_path.main()


def main() -> None:
    parser = argparse.ArgumentParser(description="LIKENESS full automation pipeline")
    parser.add_argument("--skip-download", action="store_true")
    parser.add_argument("--only-m1", action="store_true", help="Skip linear sims, M1 only")
    parser.add_argument("--years", type=float, default=1.0)
    parser.add_argument("--force-dukascopy", action="store_true")
    args = parser.parse_args()

    summary = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "steps": [],
    }

    if not args.skip_download:
        dl = step_download(args.years, args.force_dukascopy)
        summary["steps"].append({"download": dl})
    else:
        summary["steps"].append({"download": "skipped"})

    if not args.only_m1:
        step_linear_sims()
        summary["steps"].append({"linear_sims": "ok"})

    step_m1_sim()
    summary["steps"].append({"m1_path_sim": "ok"})

    print("\n=== [5/5] 1-year M1 validation ===")
    import validate_1y

    validate_1y.main()
    summary["steps"].append({"validate_1y": "ok"})

    summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
    summary["outputs"] = [
        "Docs/999_copy_hfm_micro_ex0519.md",
        "Docs/999_sim_may19_copy.md",
        "Docs/999_m1_path_comparison.md",
        "Docs/999_validate_1y.md",
        "Data/XAUUSD/download_summary.json",
    ]

    out_path = ROOT / "Data" / "XAUUSD" / "pipeline_summary.json"
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n=== Pipeline complete ===")
    print(f"Summary: {out_path}")
    for p in summary["outputs"]:
        full = ROOT / p
        status = "OK" if full.exists() else "MISSING"
        print(f"  [{status}] {p}")


if __name__ == "__main__":
    main()
