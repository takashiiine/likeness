#!/usr/bin/env python3
"""Minute-by-minute comparison: baseline vs time-cut simulation (999 ex 5/19)."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from bs4 import BeautifulSoup

HTML_PATH = Path(r"c:\Users\start\Desktop\likeness\999.htm")
OUT_JSON = Path(r"c:\Users\start\Desktop\likeness\Docs\999_minute_comparison.json")
OUT_MD = Path(r"c:\Users\start\Desktop\likeness\Docs\999_minute_comparison.md")
EXCLUDE_DATE = date(2026, 5, 19)
MAX_MINUTES = 60


def num(x: str) -> float | None:
    s = (x or "").replace("\xa0", " ").replace(" ", "").replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def parse_trades(path: Path) -> list[dict]:
    soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
    trades: list[dict] = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 14:
            continue
        typ = tds[2].get_text(strip=True).lower()
        if typ not in ("buy", "sell"):
            continue
        try:
            ot = datetime.strptime(tds[1].get_text(strip=True), "%Y.%m.%d %H:%M:%S")
            ct = datetime.strptime(tds[8].get_text(strip=True), "%Y.%m.%d %H:%M:%S")
        except ValueError:
            continue
        profit = num(tds[13].get_text(strip=True))
        lot = num(tds[3].get_text(strip=True))
        if profit is None or lot is None:
            continue
        trades.append(
            {
                "ticket": tds[0].get_text(strip=True),
                "open": ot,
                "close": ct,
                "type": typ,
                "lot": lot,
                "profit": profit,
                "dur_sec": max(0, int((ct - ot).total_seconds())),
            }
        )
    return trades


def estimate_profit_at_minute(t: dict, hold_min: int) -> float:
    hold_sec = hold_min * 60
    dur = max(t["dur_sec"], 1)
    if dur <= hold_sec:
        return t["profit"]
    return t["profit"] * (hold_sec / dur)


def sim_time_cut(trades: list[dict], hold_min: int) -> dict:
    hold_sec = hold_min * 60
    adj = []
    cut_losers = 0
    cut_winners = 0
    kept = 0
    for t in trades:
        if t["dur_sec"] <= hold_sec:
            adj.append(t["profit"])
            kept += 1
            continue
        px = estimate_profit_at_minute(t, hold_min)
        if px < 0:
            adj.append(px)
            if t["profit"] < 0:
                cut_losers += 1
            else:
                cut_winners += 1
        else:
            adj.append(t["profit"])
            kept += 1
    net = sum(adj)
    return {
        "hold_min": hold_min,
        "net": round(net, 2),
        "delta": round(net - base_net, 2),
        "cut_losers": cut_losers,
        "cut_winners": cut_winners,
        "kept": kept,
        "triggered": cut_losers + cut_winners,
    }


def actual_by_hold_minute(trades: list[dict]) -> list[dict]:
    """Actual realized P&L grouped by floor(duration_minutes)."""
    by_min: dict[int, list[dict]] = defaultdict(list)
    for t in trades:
        m = t["dur_sec"] // 60
        if m > MAX_MINUTES:
            m = MAX_MINUTES + 1  # 61+ bucket
        by_min[m].append(t)

    rows = []
    for m in range(0, MAX_MINUTES + 2):
        if m not in by_min:
            continue
        arr = by_min[m]
        net = sum(x["profit"] for x in arr)
        wins = sum(1 for x in arr if x["profit"] > 0)
        rows.append(
            {
                "hold_min": m if m <= MAX_MINUTES else f"{MAX_MINUTES + 1}+",
                "count": len(arr),
                "net": round(net, 0),
                "win_rate": round(100.0 * wins / len(arr), 1),
                "avg": round(net / len(arr), 0),
            }
        )
    return rows


def main() -> None:
    global base_net
    all_trades = parse_trades(HTML_PATH)
    trades = [t for t in all_trades if t["close"].date() != EXCLUDE_DATE]
    base_net = sum(t["profit"] for t in trades)

    sim_rows = [sim_time_cut(trades, m) for m in range(1, MAX_MINUTES + 1)]
    actual_rows = actual_by_hold_minute(trades)

    # merge: for each minute 1-60 show actual bucket (minute N = trades held N to N+1 min) + sim at N min cut
    combined = []
    for m in range(1, MAX_MINUTES + 1):
        actual = next((r for r in actual_rows if r["hold_min"] == m), None)
        sim = sim_rows[m - 1]
        combined.append(
            {
                "minute": m,
                "actual_count": actual["count"] if actual else 0,
                "actual_net": actual["net"] if actual else 0,
                "actual_win_rate": actual["win_rate"] if actual else 0,
                "sim_net": sim["net"],
                "sim_delta": sim["delta"],
                "sim_triggered": sim["triggered"],
                "sim_cut_losers": sim["cut_losers"],
                "sim_cut_winners": sim["cut_winners"],
            }
        )

    best = max(sim_rows, key=lambda x: x["net"])
    baseline_row = {"minute": 0, "sim_net": base_net, "sim_delta": 0, "sim_triggered": 0}

    report = {
        "meta": {
            "source": "999.htm",
            "exclude": str(EXCLUDE_DATE),
            "trades": len(trades),
            "baseline_net": round(base_net, 2),
            "max_minutes": MAX_MINUTES,
        },
        "best_cut_minute": best["hold_min"],
        "best_cut_net": best["net"],
        "best_cut_delta": best["delta"],
        "by_minute": combined,
        "actual_by_hold_minute": actual_rows,
        "sim_by_cut_minute": sim_rows,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# 999 1分ごと比較（5/19除外）",
        "",
        f"- ベース純損益: **{base_net:,.0f}円**（{len(trades):,}件）",
        f"- 最良の損切時間: **{best['hold_min']}分** → {best['net']:,.0f}円（{best['delta']:+,.0f}円）",
        "",
        "## A. 損切時間別シミュレーション（1〜60分）",
        "",
        "「N分超・N分時点で含み損なら損切（線形近似）」",
        "",
        "| 損切(分) | シミュ純損益 | ベース比 | 損切件数 | うち負け確定 | うち勝ち早切 |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    lines.append(f"| 0（現状） | {base_net:,.0f} | — | 0 | 0 | 0 |")
    for r in sim_rows:
        lines.append(
            f"| {r['hold_min']} | {r['net']:,.0f} | {r['delta']:+,.0f} | "
            f"{r['triggered']} | {r['cut_losers']} | {r['cut_winners']} |"
        )

    lines += [
        "",
        "## B. 実績：保有分数ごとの損益（決済時）",
        "",
        "「ちょうどN分台で決済した取引」の実績分布（0=1分未満）",
        "",
        "| 保有(分) | 件数 | 純損益 | 勝率 | 平均 |",
        "|---:|---:|---:|---:|---:|",
    ]
    for r in actual_rows:
        label = r["hold_min"]
        lines.append(
            f"| {label} | {r['count']} | {r['net']:,.0f} | {r['win_rate']}% | {r['avg']:,.0f} |"
        )

    lines += [
        "",
        "## C. 1分ごと統合比較（実績分布 + 損切シミュ）",
        "",
        "| 分 | 実績:その分台の件数 | 実績:純損益 | 実績:勝率 | 損切N分シミュ | ベース比 | 損切件数 |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    lines.append(f"| 0 | 2,009 | {base_net and ''} | — | {base_net:,.0f} | — | 0 |")
    # fix row 0 - use actual 0 bucket
    act0 = next(r for r in actual_rows if r["hold_min"] == 0)
    lines[-1] = f"| 0 | {act0['count']} | {act0['net']:,.0f} | {act0['win_rate']}% | {base_net:,.0f} | — | 0 |"
    for r in combined:
        lines.append(
            f"| {r['minute']} | {r['actual_count']} | {r['actual_net']:,.0f} | {r['actual_win_rate']}% | "
            f"{r['sim_net']:,.0f} | {r['sim_delta']:+,.0f} | {r['sim_triggered']} |"
        )

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"baseline": base_net, "best": best, "sample_1_10": sim_rows[:10]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
