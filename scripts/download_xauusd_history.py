#!/usr/bin/env python3
"""
Download XAUUSD / gold historical OHLC into Data/XAUUSD/.

Auto-download (Yahoo GC=F proxy):
  - 1d x 2y, 1h x 1y, 5m x 60d, 1m x 7d

For 1-year M1 spot XAUUSD (best for copy EA sim):
  - Export from MT4/MT5 → Data/XAUUSD/mt4/  (see EA_Tools script)
  - Or HistData.com monthly M1 zips → Data/XAUUSD/histdata/
"""
from __future__ import annotations

import csv
import json
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "Data" / "XAUUSD" / "yahoo"
META_PATH = OUT_DIR / "meta.json"

YAHOO_SYMBOL = "GC=F"  # COMEX gold futures; spot XAUUSD proxy
USER_AGENT = "Mozilla/5.0 (compatible; likeness-data/1.0)"


def ssl_ctx() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def fetch_chart(interval: str, range_: str | None = None, period1: int | None = None, period2: int | None = None) -> dict:
    if range_:
        url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{YAHOO_SYMBOL}"
            f"?interval={interval}&range={range_}"
        )
    else:
        url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{YAHOO_SYMBOL}"
            f"?interval={interval}&period1={period1}&period2={period2}"
        )
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    raw = urllib.request.urlopen(req, context=ssl_ctx(), timeout=120).read()
    payload = json.loads(raw)
    result = payload["chart"]["result"][0]
    ts = result["timestamp"]
    q = result["indicators"]["quote"][0]
    rows = []
    for i, t in enumerate(ts):
        if q["close"][i] is None:
            continue
        rows.append(
            {
                "datetime_utc": datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                "open": q["open"][i],
                "high": q["high"][i],
                "low": q["low"][i],
                "close": q["close"][i],
                "volume": q["volume"][i],
            }
        )
    return {"rows": rows, "interval": interval, "symbol": YAHOO_SYMBOL}


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["datetime_utc", "open", "high", "low", "close", "volume"]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def download_all() -> dict:
    jobs = [
        ("1d", "2y", "GC_F_1d_2y.csv"),
        ("1h", "1y", "GC_F_1h_1y.csv"),
        ("5m", "60d", "GC_F_5m_60d.csv"),
        ("1m", "7d", "GC_F_1m_7d.csv"),
    ]
    meta = {
        "source": "Yahoo Finance chart API",
        "symbol": YAHOO_SYMBOL,
        "note": "GC=F is COMEX futures; correlate ~99% with spot XAUUSD for sim. For broker-exact M1 use MT4 export.",
        "downloaded_at": datetime.now().isoformat(timespec="seconds"),
        "files": [],
    }

    for interval, range_, filename in jobs:
        print(f"Fetching {interval} range={range_} ...")
        try:
            data = fetch_chart(interval, range_=range_)
            out = OUT_DIR / filename
            write_csv(out, data["rows"])
            info = {
                "file": str(out.relative_to(ROOT)),
                "interval": interval,
                "range": range_,
                "bars": len(data["rows"]),
                "from": data["rows"][0]["datetime_utc"] if data["rows"] else None,
                "to": data["rows"][-1]["datetime_utc"] if data["rows"] else None,
            }
            meta["files"].append(info)
            print(f"  -> {info['bars']} bars  {info['from']} .. {info['to']}")
        except urllib.error.HTTPError as e:
            print(f"  FAILED HTTP {e.code}: {e.reason}")
            meta["files"].append({"file": filename, "error": str(e)})
        time.sleep(0.5)

    META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


if __name__ == "__main__":
    meta = download_all()
    print(f"\nSaved to {OUT_DIR}")
    print(json.dumps(meta, ensure_ascii=False, indent=2))
