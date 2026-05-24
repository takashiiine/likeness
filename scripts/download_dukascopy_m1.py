#!/usr/bin/env python3
"""
Download XAU/USD M1 bars from Dukascopy (free, ~1 year supported).

Output:
  Data/XAUUSD/dukascopy/chunks/YYYY-MM.csv
  Data/XAUUSD/dukascopy/XAUUSD_M1_merged.csv
  Data/XAUUSD/mt4/XAUUSD_M1_merged.csv   (copy for sim scripts)
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import shutil
import time
from calendar import monthrange
from datetime import datetime, timedelta
from pathlib import Path

from dukascopy_util import fetch_m1

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "Data" / "XAUUSD" / "dukascopy"
CHUNK_DIR = OUT_DIR / "chunks"
MERGED = OUT_DIR / "XAUUSD_M1_merged.csv"
MT4_COPY = ROOT / "Data" / "XAUUSD" / "mt4" / "XAUUSD_M1_merged.csv"
META_PATH = OUT_DIR / "meta.json"

CSV_FIELDS = ["datetime_utc", "open", "high", "low", "close", "volume"]


def month_start(year: int, month: int) -> datetime:
    return datetime(year, month, 1)


def month_end(year: int, month: int) -> datetime:
    last_day = monthrange(year, month)[1]
    return datetime(year, month, last_day, 23, 59, 59)


def iter_months(start: datetime, end: datetime):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        ms = max(start, month_start(y, m))
        me = min(end, month_end(y, m))
        yield f"{y:04d}-{m:02d}", ms, me
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1


def df_to_rows(df) -> list[dict]:
    rows = []
    for ts, row in df.iterrows():
        rows.append(
            {
                "datetime_utc": ts.strftime("%Y-%m-%d %H:%M:%S"),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            }
        )
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(rows)


def read_csv_rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def merge_chunks(chunk_paths: list[Path], out_path: Path) -> dict:
    seen: set[str] = set()
    merged: list[dict] = []
    for path in sorted(chunk_paths):
        for row in read_csv_rows(path):
            key = row["datetime_utc"]
            if key in seen:
                continue
            seen.add(key)
            merged.append(row)
    merged.sort(key=lambda r: r["datetime_utc"])
    write_csv(out_path, merged)
    return {
        "bars": len(merged),
        "from": merged[0]["datetime_utc"] if merged else None,
        "to": merged[-1]["datetime_utc"] if merged else None,
    }


def download_range(
    start: datetime,
    end: datetime,
    force: bool = False,
    logger: logging.Logger | None = None,
) -> dict:
    log = logger or logging.getLogger(__name__)
    CHUNK_DIR.mkdir(parents=True, exist_ok=True)
    chunk_info = []

    for label, ms, me in iter_months(start, end):
        chunk_path = CHUNK_DIR / f"{label}.csv"
        if chunk_path.exists() and not force:
            rows = read_csv_rows(chunk_path)
            if rows:
                info = {
                    "chunk": label,
                    "file": str(chunk_path.relative_to(ROOT)),
                    "bars": len(rows),
                    "from": rows[0]["datetime_utc"],
                    "to": rows[-1]["datetime_utc"],
                    "skipped": True,
                }
                chunk_info.append(info)
                log.info("skip %s (%s bars)", label, len(rows))
                continue

        log.info("fetch %s  %s .. %s", label, ms.date(), me.date())
        t0 = time.time()
        df = fetch_m1(ms, me, logger=log)
        rows = df_to_rows(df)
        write_csv(chunk_path, rows)
        elapsed = time.time() - t0
        info = {
            "chunk": label,
            "file": str(chunk_path.relative_to(ROOT)),
            "bars": len(rows),
            "from": rows[0]["datetime_utc"] if rows else None,
            "to": rows[-1]["datetime_utc"] if rows else None,
            "seconds": round(elapsed, 1),
            "skipped": False,
        }
        chunk_info.append(info)
        log.info("  -> %s bars in %.1fs", info["bars"], elapsed)
        time.sleep(0.3)

    chunk_paths = sorted(CHUNK_DIR.glob("*.csv"))
    merged_info = merge_chunks(chunk_paths, MERGED)
    MT4_COPY.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(MERGED, MT4_COPY)

    meta = {
        "source": "Dukascopy chart API",
        "instrument": "XAU/USD",
        "interval": "M1",
        "offer_side": "BID",
        "requested_start": start.isoformat(sep=" "),
        "requested_end": end.isoformat(sep=" "),
        "downloaded_at": datetime.now().isoformat(timespec="seconds"),
        "merged_file": str(MERGED.relative_to(ROOT)),
        "mt4_copy": str(MT4_COPY.relative_to(ROOT)),
        "merged": merged_info,
        "chunks": chunk_info,
    }
    META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description="Download XAU/USD M1 from Dukascopy")
    parser.add_argument("--years", type=float, default=1.0, help="Lookback years (default 1)")
    parser.add_argument("--start", type=str, default=None, help="Start YYYY-MM-DD")
    parser.add_argument("--end", type=str, default=None, help="End YYYY-MM-DD")
    parser.add_argument("--force", action="store_true", help="Re-download existing chunks")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.now().replace(
        hour=23, minute=59, second=59, microsecond=0
    )
    if args.start:
        start = datetime.strptime(args.start, "%Y-%m-%d")
    else:
        start = end - timedelta(days=int(args.years * 365.25))
        start = start.replace(hour=0, minute=0, second=0, microsecond=0)

    meta = download_range(start, end, force=args.force)
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
