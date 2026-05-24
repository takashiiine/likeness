#!/usr/bin/env python3
"""Compare 30s vs 60s time cut — especially 5/19 crash."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from simulate_999_may19 import (
    HTML_PATH,
    SOURCE_LOT_MAX,
    TARGET_DATE,
    hfm_net,
    parse_trades,
    profit_at_time,
    sim_copy_receiver,
)

HFM_FACTOR = 0.14105


def sim_full(trades: list[dict], hold_sec: int) -> dict:
    s = sim_copy_receiver(trades, hold_sec=hold_sec, source_lot_max=SOURCE_LOT_MAX)
    return {
        "net_1x": s["net_1x"],
        "hfm_004": hfm_net(s["net_1x"]),
        "time_cuts": s["time_cuts"],
        "copied": s["copied"],
    }


def per_ticket_30_vs_60(trades: list[dict], cap_only: bool = True) -> dict:
    subset = trades
    if cap_only:
        subset = [t for t in trades if t["lot"] <= SOURCE_LOT_MAX + 1e-8]

    benefit_30 = 0.0
    hurt_30 = 0.0
    affected = 0
    winner_early_cut = 0

    for t in subset:
        if t["dur_sec"] <= 30:
            continue
        p30 = profit_at_time(t, t["open"] + timedelta(seconds=30))
        final = t["profit"]
        p60 = profit_at_time(t, t["open"] + timedelta(seconds=60)) if t["dur_sec"] > 60 else final

        sim30 = p30 if p30 < 0 else final
        sim60 = p60 if (t["dur_sec"] > 60 and p60 < 0) else final

        delta = sim60 - sim30  # positive = 30s is better (less loss or more gain)
        if abs(delta) < 0.5:
            continue
        affected += 1
        if delta > 0:
            benefit_30 += delta
        else:
            hurt_30 += delta
        if p30 < 0 and final > 0:
            winner_early_cut += 1

    return {
        "affected": affected,
        "benefit_xm": round(benefit_30, 0),
        "hurt_xm": round(hurt_30, 0),
        "net_xm": round(benefit_30 + hurt_30, 0),
        "winner_early_cut": winner_early_cut,
    }


def crash_window(trades: list[dict]) -> list[dict]:
    t0 = datetime(2026, 5, 19, 16, 22, 0)
    t1 = datetime(2026, 5, 19, 16, 31, 59)
    return [t for t in trades if t0 <= t["open"] <= t1 or t0 <= t["close"] <= t1]


def main() -> None:
    all_trades = parse_trades(HTML_PATH)
    may19 = [t for t in all_trades if t["close"].date() == TARGET_DATE]
    ex519 = [t for t in all_trades if t["close"].date() != TARGET_DATE]

    print("=== Full rules: lot cap + time cut ===\n")
    for label, subset in [("5/19", may19), ("ex-5/19", ex519), ("全7日", all_trades)]:
        print(f"--- {label} ({len(subset)} trades) ---")
        for sec in [15, 30, 45, 60, 90]:
            r = sim_full(subset, sec)
            print(
                f"  {sec:3d}s: XM1x={r['net_1x']:>12,.0f}  "
                f"HFM0.04={r['hfm_004']:>10,.0f}  cuts={r['time_cuts']}"
            )
        print()

    crash = crash_window(may19)
    print(f"--- 5/19 crash window 16:22-16:31 ({len(crash)} trades) ---")
    for sec in [15, 30, 45, 60]:
        r = sim_full(crash, sec)
        print(f"  {sec:3d}s: XM1x={r['net_1x']:>10,.0f}  HFM={r['hfm_004']:>8,.0f}  cuts={r['time_cuts']}")
    print()

    cap_may19 = [t for t in may19 if t["lot"] <= SOURCE_LOT_MAX + 1e-8]
    print("--- Within-cap losers by hold duration (5/19) ---")
    for lo, hi, name in [(0, 30, "0-30s"), (30, 60, "30-60s"), (60, 300, "1-5min"), (300, 99999, "5min+")]:
        arr = [t for t in cap_may19 if lo <= t["dur_sec"] < hi and t["profit"] < 0]
        if arr:
            print(f"  {name}: {len(arr)} trades, loss sum={sum(t['profit'] for t in arr):,.0f}")

    cmp = per_ticket_30_vs_60(may19)
    print(f"\n--- 30s vs 60s per-ticket (within-cap, 5/19) ---")
    print(f"  affected: {cmp['affected']}")
    print(f"  30s better (XM): +{cmp['benefit_xm']:,.0f}")
    print(f"  30s worse  (XM): {cmp['hurt_xm']:,.0f}")
    print(f"  net: {cmp['net_xm']:+,.0f} XM  /  HFM ~{cmp['net_xm']*4*HFM_FACTOR:+,.0f}")
    print(f"  false cuts (30s loss but final win): {cmp['winner_early_cut']}")

    cmp_all = per_ticket_30_vs_60(ex519)
    print(f"\n--- 30s vs 60s per-ticket (within-cap, ex-5/19) ---")
    print(f"  net: {cmp_all['net_xm']:+,.0f} XM  /  HFM ~{cmp_all['net_xm']*4*HFM_FACTOR:+,.0f}")
    print(f"  false cuts: {cmp_all['winner_early_cut']}")


if __name__ == "__main__":
    main()
