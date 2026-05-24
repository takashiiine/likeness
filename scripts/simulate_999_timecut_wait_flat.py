#!/usr/bin/env python3
"""Simulate: 1-min time cut + wait until source flat before new entries (999 ex 5/19)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

HTML_PATH = Path(r"c:\Users\start\Desktop\likeness\999.htm")
OUT_JSON = Path(r"c:\Users\start\Desktop\likeness\Docs\999_sim_timecut_wait_flat_ex0519.json")
OUT_MD = Path(r"c:\Users\start\Desktop\likeness\Docs\999_sim_timecut_wait_flat_ex0519.md")
EXCLUDE_DATE = date(2026, 5, 19)
HOLD_SEC = 60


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
        ticket = tds[0].get_text(strip=True)
        trades.append(
            {
                "ticket": ticket,
                "open": ot,
                "close": ct,
                "type": typ,
                "lot": lot,
                "profit": profit,
                "dur_sec": max(0, int((ct - ot).total_seconds())),
            }
        )
    trades.sort(key=lambda x: (x["open"], x["ticket"]))
    return trades


def profit_at_time(trade: dict, t: datetime) -> float:
    dur = max((trade["close"] - trade["open"]).total_seconds(), 1.0)
    elapsed = (t - trade["open"]).total_seconds()
    if elapsed <= 0:
        return 0.0
    if elapsed >= dur:
        return trade["profit"]
    return trade["profit"] * (elapsed / dur)


def sim_per_ticket_only(trades: list[dict], hold_sec: int = 60) -> float:
    total = 0.0
    for t in trades:
        if t["dur_sec"] <= hold_sec:
            total += t["profit"]
        else:
            p = profit_at_time(t, t["open"] + timedelta(seconds=hold_sec))
            total += p if p < 0 else t["profit"]
    return total


def sim_wait_flat(trades: list[dict], hold_sec: int = 60, track_daily: bool = False) -> dict:
    """
    Event-driven receiver simulation:
    - Copy source opens unless waiting for source flat
    - Time-cut copied positions at open+hold_sec if in loss
    - After any time cut: block new copies until source has zero open positions
    - Sync close when source closes (full final profit if not already cut)
    """
    # event priority: close(0) < check_cut(1) < open(2)
    events: list[tuple[datetime, int, str, dict]] = []
    for t in trades:
        events.append((t["open"], 2, "open", t))
        events.append((t["open"] + timedelta(seconds=hold_sec), 1, "check_cut", t))
        events.append((t["close"], 0, "close", t))
    events.sort(key=lambda x: (x[0], x[1], x[3]["ticket"]))

    source_open: set[str] = set()
    waiting_flat = False
    copied: set[str] = set()
    receiver_active: set[str] = set()
    realized: dict[str, float] = {}
    realized_day: dict[str, date] = {}
    missed_by_day: dict[date, float] = {}
    missed_count_by_day: dict[date, int] = {}

    stats = {
        "time_cuts": 0,
        "wait_activations": 0,
        "wait_resumes": 0,
        "skipped_opens": 0,
        "copied_trades": 0,
        "sync_closes": 0,
        "missed_source_trades": 0,
        "missed_source_profit": 0.0,
    }


    def realize(ticket: str, pnl: float, at: datetime) -> None:
        if ticket in realized:
            return
        realized[ticket] = pnl
        receiver_active.discard(ticket)
        if track_daily:
            realized_day[ticket] = at.date()

    for ev_time, _prio, kind, trade in events:
        ticket = trade["ticket"]

        if kind == "open":
            source_open.add(ticket)
            if waiting_flat:
                stats["skipped_opens"] += 1
                stats["missed_source_trades"] += 1
                stats["missed_source_profit"] += trade["profit"]
                if track_daily:
                    d = trade["close"].date()
                    missed_by_day[d] = missed_by_day.get(d, 0.0) + trade["profit"]
                    missed_count_by_day[d] = missed_count_by_day.get(d, 0) + 1
                continue
            copied.add(ticket)
            receiver_active.add(ticket)
            stats["copied_trades"] += 1
            continue

        if kind == "check_cut":
            if ticket not in receiver_active:
                continue
            if ticket not in source_open:
                continue
            if ev_time > trade["close"]:
                continue
            p = profit_at_time(trade, ev_time)
            if p >= 0:
                continue
            was_waiting = waiting_flat
            realize(ticket, p, ev_time)
            stats["time_cuts"] += 1
            if not was_waiting:
                waiting_flat = True
                stats["wait_activations"] += 1
            continue

        if kind == "close":
            source_open.discard(ticket)
            if ticket in receiver_active:
                realize(ticket, trade["profit"], ev_time)
                stats["sync_closes"] += 1
            if waiting_flat and len(source_open) == 0:
                waiting_flat = False
                stats["wait_resumes"] += 1

    net = sum(realized.values())
    stats["realized_count"] = len(realized)
    stats["net"] = round(net, 2)

    if track_daily:
        base_by_day: dict[date, float] = {}
        for t in trades:
            d = t["close"].date()
            base_by_day[d] = base_by_day.get(d, 0.0) + t["profit"]

        daily_rows = []
        for d in sorted(base_by_day):
            sim_day = sum(p for tk, p in realized.items() if realized_day.get(tk) == d)
            daily_rows.append(
                {
                    "date": str(d),
                    "trades": sum(1 for t in trades if t["close"].date() == d),
                    "base": round(base_by_day[d], 0),
                    "sim_net": round(sim_day, 0),
                    "delta": round(sim_day - base_by_day[d], 0),
                    "missed_profit": round(missed_by_day.get(d, 0.0), 0),
                    "missed_count": missed_count_by_day.get(d, 0),
                }
            )
        stats["daily"] = daily_rows

    return stats


def sim_wait_side_flat(trades: list[dict], hold_sec: int = 60) -> dict:
    """After time cut on ticket, wait until source has zero open on THAT side (buy/sell)."""
    events: list[tuple[datetime, int, str, dict]] = []
    for t in trades:
        events.append((t["open"], 2, "open", t))
        events.append((t["open"] + timedelta(seconds=hold_sec), 1, "check_cut", t))
        events.append((t["close"], 0, "close", t))
    events.sort(key=lambda x: (x[0], x[1], x[3]["ticket"]))

    source_open_buy: set[str] = set()
    source_open_sell: set[str] = set()
    waiting_side: str | None = None  # 'buy' | 'sell' | None
    receiver_active: set[str] = set()
    realized: dict[str, float] = {}

    stats = {
        "time_cuts": 0,
        "wait_activations": 0,
        "wait_resumes": 0,
        "skipped_opens": 0,
        "copied_trades": 0,
        "sync_closes": 0,
        "missed_source_trades": 0,
        "missed_source_profit": 0.0,
    }

    def side_open_count(side: str) -> int:
        return len(source_open_buy if side == "buy" else source_open_sell)

    def realize(ticket: str, pnl: float) -> None:
        if ticket in realized:
            return
        realized[ticket] = pnl
        receiver_active.discard(ticket)

    for ev_time, _prio, kind, trade in events:
        ticket = trade["ticket"]
        side = trade["type"]

        if kind == "open":
            if side == "buy":
                source_open_buy.add(ticket)
            else:
                source_open_sell.add(ticket)

            if waiting_side is not None and side == waiting_side:
                stats["skipped_opens"] += 1
                stats["missed_source_trades"] += 1
                stats["missed_source_profit"] += trade["profit"]
                continue

            receiver_active.add(ticket)
            stats["copied_trades"] += 1
            continue

        if kind == "check_cut":
            if ticket not in receiver_active:
                continue
            if ev_time > trade["close"]:
                continue
            if side == "buy" and ticket not in source_open_buy:
                continue
            if side == "sell" and ticket not in source_open_sell:
                continue
            p = profit_at_time(trade, ev_time)
            if p >= 0:
                continue
            was_waiting = waiting_side is not None
            realize(ticket, p)
            stats["time_cuts"] += 1
            if not was_waiting:
                waiting_side = side
                stats["wait_activations"] += 1
            continue

        if kind == "close":
            if side == "buy":
                source_open_buy.discard(ticket)
            else:
                source_open_sell.discard(ticket)

            if ticket in receiver_active:
                realize(ticket, trade["profit"])
                stats["sync_closes"] += 1

            if waiting_side is not None and side_open_count(waiting_side) == 0:
                waiting_side = None
                stats["wait_resumes"] += 1

    stats["net"] = round(sum(realized.values()), 2)
    stats["realized_count"] = len(realized)
    return stats


def count_source_flat_moments(trades: list[dict]) -> dict:
    events = []
    for t in trades:
        events.append((t["open"], 1, t["ticket"], t["type"]))
        events.append((t["close"], 0, t["ticket"], t["type"]))
    events.sort()

    buy: set[str] = set()
    sell: set[str] = set()
    all_flat = 0
    buy_flat = 0
    sell_flat = 0
    max_all = 0

    for _tm, kind, ticket, side in events:
        if kind == 0:
            (buy if side == "buy" else sell).discard(ticket)
        else:
            (buy if side == "buy" else sell).add(ticket)
        n = len(buy) + len(sell)
        max_all = max(max_all, n)
        if n == 0:
            all_flat += 1
        if len(buy) == 0:
            buy_flat += 1
        if len(sell) == 0:
            sell_flat += 1

    return {
        "max_concurrent": max_all,
        "all_flat_moments": all_flat,
        "buy_flat_moments": buy_flat,
        "sell_flat_moments": sell_flat,
    }


def sim_wait_flat_daily(trades: list[dict], hold_sec: int = 60) -> list[dict]:
    return sim_wait_flat(trades, hold_sec, track_daily=True)["daily"]


def main() -> None:
    all_trades = parse_trades(HTML_PATH)
    trades = [t for t in all_trades if t["close"].date() != EXCLUDE_DATE]

    base_net = sum(t["profit"] for t in trades)
    per_ticket = sim_per_ticket_only(trades, HOLD_SEC)
    flat_stats = count_source_flat_moments(trades)
    wait_flat = sim_wait_flat(trades, HOLD_SEC)
    wait_side = sim_wait_side_flat(trades, HOLD_SEC)
    daily = sim_wait_flat_daily(trades, HOLD_SEC)

    report = {
        "meta": {
            "source": "999.htm",
            "exclude": str(EXCLUDE_DATE),
            "trades": len(trades),
            "hold_sec": HOLD_SEC,
        },
        "source_flat_stats": flat_stats,
        "baseline_net": round(base_net, 2),
        "per_ticket_timecut_net": round(per_ticket, 2),
        "per_ticket_delta": round(per_ticket - base_net, 2),
        "wait_flat": wait_flat,
        "wait_flat_delta": round(wait_flat["net"] - base_net, 2),
        "wait_side_flat": wait_side,
        "wait_side_flat_delta": round(wait_side["net"] - base_net, 2),
        "daily": daily,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    wf = wait_flat
    ws = wait_side
    fs = flat_stats
    md = f"""# 999 時間損切+全決済待ち シミュレーション（5/19除外）

- 対象: 999.htm（コピー元・JPY）
- 除外: {EXCLUDE_DATE}
- ルール: 1分損切 → コピー元全決済まで新規受信停止 → 全決済後に再開

## 重要: コピー元は一度も全決済しない

| 項目 | 値 |
|---|---:|
| 最大同時保有 | {fs['max_concurrent']}本 |
| 全ポジ0の瞬間 | **{fs['all_flat_moments']}回** |
| BUYのみ0の瞬間 | {fs['buy_flat_moments']}回 |
| SELLのみ0の瞬間 | {fs['sell_flat_moments']}回 |

## 比較

| モデル | 純損益 | ベース比 |
|---|---:|---:|
| ベース（全コピー） | {base_net:,.0f} | — |
| 1分損切のみ（停止なし） | {per_ticket:,.0f} | {per_ticket - base_net:+,.0f} |
| **全決済待ち（今回実装）** | **{wf['net']:,.0f}** | **{wf['net'] - base_net:+,.0f}** |
| 参考: 同方向全決済待ち | {ws['net']:,.0f} | {ws['net'] - base_net:+,.0f} |

## 内訳（全決済待ち）

| 項目 | 値 |
|---|---:|
| 時間損切回数 | {wf['time_cuts']} |
| 待機開始回数 | {wf['wait_activations']} |
| 待機解除（全決済）回数 | **{wf['wait_resumes']}** |
| スキップされた新規 | {wf['skipped_opens']} |
| スキップ分のコピー元損益 | {wf['missed_source_profit']:,.0f} |
| 実際にコピーした件数 | {wf['copied_trades']} |

## 参考: 同方向全決済待ち

| 項目 | 値 |
|---|---:|
| 純損益 | {ws['net']:,.0f} |
| 時間損切 | {ws['time_cuts']} |
| 待機解除 | {ws['wait_resumes']} |
| スキップ | {ws['skipped_opens']} |

## 日別

| 日付 | 件数 | ベース | 全決済待ちシミュ | 差分 | スキップ件数 | スキップ元損益 |
|---|---:|---:|---:|---:|---:|---:|
"""
    for d in daily:
        md += (
            f"| {d['date']} | {d['trades']} | {d['base']:,.0f} | {d['sim_net']:,.0f} | "
            f"{d['delta']:+,.0f} | {d['missed_count']} | {d['missed_profit']:,.0f} |\n"
        )

    md += """
## 解釈

- コピー元EAは**常時両建て**のため、5/19除外期間中**全ポジ0になる瞬間が0回**。
- そのため「全決済待ち」は**最初の1分損切後ずっと停止**し、ほぼ全取引をスキップする。
- 今回実装は安全だが、このコピー元では**実質コピー停止スイッチ**になる。
- 代替案: **同方向全決済待ち**、または**時間上限付き待機**（例: 最大15分で再開）を検討。
"""
    OUT_MD.write_text(md, encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
