"""Load Dukascopy M1 CSV and map broker timestamps to prices."""
from __future__ import annotations

import csv
import statistics
from bisect import bisect_right
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_M1 = ROOT / "Data" / "XAUUSD" / "dukascopy" / "XAUUSD_M1_merged.csv"
FALLBACK_M1 = ROOT / "Data" / "XAUUSD" / "mt4" / "XAUUSD_M1_merged.csv"


class M1BarStore:
    def __init__(self, csv_path: Path | None = None, tz_offset_hours: int | None = None):
        path = csv_path or DEFAULT_M1
        if not path.exists():
            path = FALLBACK_M1
        if not path.exists():
            raise FileNotFoundError(f"M1 CSV not found: {DEFAULT_M1}")

        self.path = path
        self.times: list[datetime] = []
        self.opens: list[float] = []
        self.highs: list[float] = []
        self.lows: list[float] = []
        self.closes: list[float] = []

        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                self.times.append(datetime.strptime(row["datetime_utc"], "%Y-%m-%d %H:%M:%S"))
                self.opens.append(float(row["open"]))
                self.highs.append(float(row["high"]))
                self.lows.append(float(row["low"]))
                self.closes.append(float(row["close"]))

        if not self.times:
            raise ValueError(f"No bars in {path}")

        if tz_offset_hours is None:
            tz_offset_hours = 3
        self.tz_offset_hours = tz_offset_hours
        self.missing_lookups = 0

    @property
    def bar_count(self) -> int:
        return len(self.times)

    @property
    def range_utc(self) -> tuple[str, str]:
        return (
            self.times[0].strftime("%Y-%m-%d %H:%M:%S"),
            self.times[-1].strftime("%Y-%m-%d %H:%M:%S"),
        )

    def broker_to_utc(self, broker_time: datetime) -> datetime:
        return broker_time - timedelta(hours=self.tz_offset_hours)

    def _index_at_utc(self, utc_time: datetime) -> int | None:
        idx = bisect_right(self.times, utc_time) - 1
        if idx < 0:
            self.missing_lookups += 1
            return None
        if (utc_time - self.times[idx]).total_seconds() > 7200:
            self.missing_lookups += 1
            return None
        return idx

    def price_at(
        self,
        broker_time: datetime,
        *,
        side: str = "close",
    ) -> float | None:
        utc_time = self.broker_to_utc(broker_time)
        idx = self._index_at_utc(utc_time)
        if idx is None:
            return None
        if side == "open":
            return self.opens[idx]
        if side == "high":
            return self.highs[idx]
        if side == "low":
            return self.lows[idx]
        return self.closes[idx]

    def calibrate_offset(self, trades: list[dict], sample: int = 200) -> dict:
        sample_trades = [t for t in trades if t.get("open_price")][:sample]
        if not sample_trades:
            return {"offset_hours": self.tz_offset_hours, "median_err": None}

        best_offset = self.tz_offset_hours
        best_err = float("inf")
        details: list[dict] = []

        for off in range(-1, 6):
            errs = []
            for tr in sample_trades:
                utc = tr["open"] - timedelta(hours=off)
                idx = self._index_at_utc(utc)
                if idx is None:
                    continue
                errs.append(abs(self.closes[idx] - tr["open_price"]))
            if not errs:
                continue
            med = statistics.median(errs)
            details.append({"offset_hours": off, "median_err": round(med, 4), "samples": len(errs)})
            if med < best_err:
                best_err = med
                best_offset = off

        self.tz_offset_hours = best_offset
        return {
            "offset_hours": best_offset,
            "median_err": round(best_err, 4) if best_err < float("inf") else None,
            "candidates": details,
        }


def profit_at_time_m1(store: M1BarStore, trade: dict, t: datetime, *, adverse: bool = False) -> float:
    """M1 path PnL scaled to XM close profit; falls back to linear if bars missing."""
    from trade_util import profit_at_time_linear

    dur = max((trade["close"] - trade["open"]).total_seconds(), 1.0)
    elapsed = (t - trade["open"]).total_seconds()
    if elapsed <= 0:
        return 0.0
    if elapsed >= dur:
        return trade["profit"]

    typ = trade["type"]
    entry_px = store.price_at(trade["open"])
    exit_px = store.price_at(trade["close"])
    if entry_px is None or exit_px is None:
        return profit_at_time_linear(trade, t)

    full_move = (exit_px - entry_px) if typ == "buy" else (entry_px - exit_px)
    if abs(full_move) < 1e-6:
        return profit_at_time_linear(trade, t)

    if adverse:
        px_side = "low" if typ == "buy" else "high"
    else:
        px_side = "close"

    cur_px = store.price_at(t, side=px_side)
    if cur_px is None:
        return profit_at_time_linear(trade, t)

    cur_move = (cur_px - entry_px) if typ == "buy" else (entry_px - cur_px)
    return trade["profit"] * (cur_move / full_move)
