#!/usr/bin/env python3
"""5/19 (2026-05-19) crash day copy simulation — XM -> HFM Micro."""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

HTML_PATH = Path(r"c:\Users\start\Desktop\likeness\999.htm")
OUT_JSON = Path(r"c:\Users\start\Desktop\likeness\Docs\999_sim_may19_copy.json")
OUT_MD = Path(r"c:\Users\start\Desktop\likeness\Docs\999_sim_may19_copy.md")

TARGET_DATE = date(2026, 5, 19)
HOLD_SEC = 60
SOURCE_LOT_MAX = 0.03
SPREAD_004_7D = 66_217.0
HANDOFF_DAYS = 7
# Calibrated from ex-5/19 full period (Handoff full_1x)
HFM_FACTOR = 0.14105
CRASH_WINDOW = (16, 22, 16, 31)  # Handoff: 16:22-16:31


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


def hfm_net(source_1x: float, micro: float = 0.04) -> float:
    return source_1x * (micro / 0.01) * HFM_FACTOR


def spread_day(copied: int, micro: float = 0.04) -> float:
    return SPREAD_004_7D * (micro / 0.04) * (1 / HANDOFF_DAYS) if copied > 0 else 0.0


def sim_copy_receiver(
    trades: list[dict],
    *,
    hold_sec: int = 60,
    source_lot_max: float | None = None,
    blocked_key: bool = True,
) -> dict:
    events: list[tuple[datetime, int, str, dict]] = []
    for t in trades:
        events.append((t["open"], 2, "open", t))
        if hold_sec < 999999:
            events.append((t["open"] + timedelta(seconds=hold_sec), 1, "cut", t))
        events.append((t["close"], 0, "close", t))
    events.sort(key=lambda x: (x[0], x[1], x[3]["ticket"]))

    source_open: set[str] = set()
    blocked: set[str] = set()
    active: set[str] = set()
    realized: dict[str, float] = {}
    realized_at: dict[str, datetime] = {}

    stats = {
        "copied": 0,
        "skipped_cap": 0,
        "skipped_cap_profit": 0.0,
        "time_cuts": 0,
        "sync_closes": 0,
    }

    def realize(ticket: str, pnl: float, at: datetime) -> None:
        if ticket in realized:
            return
        realized[ticket] = pnl
        realized_at[ticket] = at
        active.discard(ticket)

    for ev_time, _p, kind, tr in events:
        tk = tr["ticket"]
        if kind == "open":
            source_open.add(tk)
            if source_lot_max is not None and tr["lot"] > source_lot_max + 1e-8:
                stats["skipped_cap"] += 1
                stats["skipped_cap_profit"] += tr["profit"]
                continue
            if blocked_key and tk in blocked:
                continue
            active.add(tk)
            stats["copied"] += 1
            continue
        if kind == "cut":
            if tk not in active or tk not in source_open or ev_time > tr["close"]:
                continue
            p = profit_at_time(tr, ev_time)
            if p >= 0:
                continue
            realize(tk, p, ev_time)
            stats["time_cuts"] += 1
            if blocked_key:
                blocked.add(tk)
            continue
        if kind == "close":
            source_open.discard(tk)
            blocked.discard(tk)
            if tk in active:
                realize(tk, tr["profit"], ev_time)
                stats["sync_closes"] += 1

    net = sum(realized.values())
    stats["net_1x"] = round(net, 2)
    stats["realized"] = realized
    stats["realized_at"] = realized_at
    stats["realized_count"] = len(realized)
    return stats


def max_concurrent(trades: list[dict]) -> int:
    ev = []
    for t in trades:
        ev.append((t["open"], 1, t["ticket"]))
        ev.append((t["close"], 0, t["ticket"]))
    ev.sort()
    cur = 0
    mx = 0
    for _t, k, _id in ev:
        cur += 1 if k else -1
        mx = max(mx, cur)
    return mx


def hourly_source(trades: list[dict]) -> list[dict]:
    by_h: dict[int, list[dict]] = defaultdict(list)
    for t in trades:
        by_h[t["open"].hour].append(t)
    rows = []
    for h in range(24):
        arr = by_h.get(h, [])
        if not arr:
            continue
        rows.append(
            {
                "hour": h,
                "opens": len(arr),
                "source_profit": round(sum(x["profit"] for x in arr), 0),
                "max_lot": max(x["lot"] for x in arr),
                "over_cap": sum(1 for x in arr if x["lot"] > SOURCE_LOT_MAX + 1e-8),
            }
        )
    return rows


def sim_hourly_copy(trades: list[dict], hold_sec: int, cap: float | None) -> list[dict]:
    rows = []
    for h in range(24):
        subset = [t for t in trades if t["open"].hour == h]
        if not subset:
            continue
        s = sim_copy_receiver(subset, hold_sec=hold_sec, source_lot_max=cap)
        rows.append(
            {
                "hour": h,
                "opens": len(subset),
                "source_profit": round(sum(t["profit"] for t in subset), 0),
                "copy_1x": s["net_1x"],
                "hfm_004": round(hfm_net(s["net_1x"]), 0),
                "time_cuts": s["time_cuts"],
                "skipped_cap": s["skipped_cap"],
            }
        )
    return rows


def window_trades(trades: list[dict], h0: int, m0: int, h1: int, m1: int) -> list[dict]:
    t0 = datetime(TARGET_DATE.year, TARGET_DATE.month, TARGET_DATE.day, h0, m0, 0)
    t1 = datetime(TARGET_DATE.year, TARGET_DATE.month, TARGET_DATE.day, h1, m1, 59)
    return [t for t in trades if t0 <= t["open"] <= t1 or t0 <= t["close"] <= t1]


def worst_trades(trades: list[dict], n: int = 15) -> list[dict]:
    arr = sorted(trades, key=lambda x: x["profit"])[:n]
    return [
        {
            "ticket": t["ticket"],
            "open": t["open"].strftime("%H:%M:%S"),
            "close": t["close"].strftime("%H:%M:%S"),
            "type": t["type"],
            "lot": t["lot"],
            "profit": t["profit"],
            "dur_sec": t["dur_sec"],
        }
        for t in arr
    ]


def render_md(r: dict) -> str:
    s = r["scenarios"]
    lines = [
        "# 5/19 暴落日 コピーシミュレーション",
        "",
        f"- 日付: {r['meta']['date']}",
        f"- 取引数: {r['meta']['trades']:,}件",
        f"- 生成: {r['meta']['generated']}",
        "",
        "## 1. コピー元（XM）実績",
        "",
        f"| 純損益 | **{r['source_baseline']:,.0f} 円** |",
        f"| 最大同時保有 | {r['max_concurrent']} 本 |",
        f"| >0.03 lot 件数 | {r['lot']['over_cap_count']} / 損益 {r['lot']['over_cap_profit']:,.0f} |",
        f"| Handoff参考（9分間損失） | 約 -560万円 |",
        "",
        "## 2. シナリオ比較（XM 1:1 コピー）",
        "",
        "| シナリオ | XMコピー損益 | HFM 0.04 | 損切 | スキップ |",
        "|---|---:|---:|---:|---:|",
    ]
    for key, label in [
        ("baseline", "素コピー"),
        ("lotcap", "0.03上限のみ"),
        ("timecut", "1分損切のみ"),
        ("full", "**Handoff完全**"),
    ]:
        x = s[key]
        lines.append(
            f"| {label} | {x['net_1x']:,.0f} | {x['hfm_004']:,.0f} | "
            f"{x['time_cuts']} | {x['skipped_cap']} |"
        )

    full = s["full"]
    base = s["baseline"]
    lines += [
        "",
        "## 3. Handoff完全設定の効果",
        "",
        f"| 指標 | 値 |",
        f"|---|---:|",
        f"| 素コピーからの改善 | {full['net_1x'] - base['net_1x']:+,.0f} 円（XM） |",
        f"| HFM改善 | {full['hfm_004'] - base['hfm_004']:+,.0f} 円 |",
        f"| 元実績比（完全設定） | {full['net_1x'] - r['source_baseline']:+,.0f} 円 |",
        f"| スプレッド込み参考(HFM) | {full['hfm_004'] + full['spread_bonus']:,.0f} 円 |",
        "",
        "## 4. 時間帯別（コピー元 vs Handoff完全）",
        "",
        "| 時 | 新規 | 元損益 | コピー1:1 | HFM0.04 | 損切 | スキップ |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in r["hourly_full"]:
        lines.append(
            f"| {row['hour']:02d} | {row['opens']} | {row['source_profit']:,.0f} | "
            f"{row['copy_1x']:,.0f} | {row['hfm_004']:,.0f} | {row['time_cuts']} | {row['skipped_cap']} |"
        )

    cw = r["crash_window"]
    lines += [
        "",
        f"## 5. クラッシュ窓 {CRASH_WINDOW[0]:02d}:{CRASH_WINDOW[1]:02d}–{CRASH_WINDOW[2]:02d}:{CRASH_WINDOW[3]:02d}",
        "",
        "| シナリオ | XMコピー | HFM 0.04 |",
        "|---|---:|---:|",
    ]
    for key, label in [("baseline", "素コピー"), ("full", "Handoff完全")]:
        lines.append(f"| {label} | {cw[key]['net_1x']:,.0f} | {cw[key]['hfm_004']:,.0f} |")

    lines += [
        "",
        f"- 窓内コピー元損益: {cw['source_profit']:,.0f} 円",
        f"- 窓内取引（開き）: {cw['trade_count']} 件",
        "",
        "## 6. ワースト15（コピー元）",
        "",
        "| ticket | 方向 | lot | 建玉 | 決済 | 秒 | 損益 |",
        "|---|---|---:|---|---|---|---:|",
    ]
    for w in r["worst"]:
        lines.append(
            f"| {w['ticket']} | {w['type']} | {w['lot']:.2f} | {w['open']} | {w['close']} | "
            f"{w['dur_sec']} | {w['profit']:,.0f} |"
        )

    lines += [
        "",
        "## 7. 解釈",
        "",
        r["interpretation"],
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    all_trades = parse_trades(HTML_PATH)
    trades = [t for t in all_trades if t["close"].date() == TARGET_DATE or t["open"].date() == TARGET_DATE]
    # trades that close on 5/19 or open on 5/19
    trades = [t for t in all_trades if t["close"].date() == TARGET_DATE]
    trades.sort(key=lambda x: (x["open"], x["ticket"]))

    base_net = sum(t["profit"] for t in trades)
    over = [t for t in trades if t["lot"] > SOURCE_LOT_MAX + 1e-8]

    scenarios_raw = {
        "baseline": sim_copy_receiver(trades, hold_sec=999999, source_lot_max=None),
        "lotcap": sim_copy_receiver(trades, hold_sec=999999, source_lot_max=SOURCE_LOT_MAX),
        "timecut": sim_copy_receiver(trades, hold_sec=HOLD_SEC, source_lot_max=None),
        "full": sim_copy_receiver(trades, hold_sec=HOLD_SEC, source_lot_max=SOURCE_LOT_MAX),
    }

    scenarios = {}
    for k, v in scenarios_raw.items():
        sp = spread_day(v["copied"])
        scenarios[k] = {
            "net_1x": v["net_1x"],
            "hfm_004": round(hfm_net(v["net_1x"]), 2),
            "hfm_with_spread": round(hfm_net(v["net_1x"]) + sp, 2),
            "spread_bonus": round(sp, 2),
            "copied": v["copied"],
            "time_cuts": v["time_cuts"],
            "skipped_cap": v["skipped_cap"],
            "skipped_cap_profit": v["skipped_cap_profit"],
        }

    h0, m0, h1, m1 = CRASH_WINDOW
    crash_trades = window_trades(trades, h0, m0, h1, m1)
    crash_src = sum(t["profit"] for t in crash_trades)
    crash_b = sim_copy_receiver(crash_trades, hold_sec=999999, source_lot_max=None)
    crash_f = sim_copy_receiver(crash_trades, hold_sec=HOLD_SEC, source_lot_max=SOURCE_LOT_MAX)

    full = scenarios["full"]
    base = scenarios["baseline"]
    interp = (
        f"- 5/19コピー元実績 **{base_net:,.0f}円**。Handoffの-560万より軽い/重いかは決済範囲による。\n"
        f"- **素コピー** HFM {base['hfm_004']:,.0f}円 → **完全設定** {full['hfm_004']:,.0f}円（差 {full['hfm_004']-base['hfm_004']:+,.0f}）。\n"
        f"- 0.03上限単体 HFM {scenarios['lotcap']['hfm_004']:,.0f}円 / 1分損切単体 {scenarios['timecut']['hfm_004']:,.0f}円。\n"
        f"- クラッシュ窓16:22-16:31: 元{crash_src:,.0f} → 完全設定コピー {hfm_net(crash_f['net_1x']):,.0f}円(HFM)。\n"
        f"- 1分損切は**秒級の暴落には間に合わない**が、深部ロットスキップと組合せで左テールを削る。"
    )

    report = {
        "meta": {
            "date": str(TARGET_DATE),
            "trades": len(trades),
            "generated": datetime.now().isoformat(timespec="seconds"),
        },
        "source_baseline": round(base_net, 2),
        "max_concurrent": max_concurrent(trades),
        "lot": {
            "over_cap_count": len(over),
            "over_cap_profit": round(sum(t["profit"] for t in over), 2),
            "top_over_cap": Counter(round(t["lot"], 2) for t in over).most_common(10),
        },
        "scenarios": scenarios,
        "hourly_source": hourly_source(trades),
        "hourly_full": sim_hourly_copy(trades, HOLD_SEC, SOURCE_LOT_MAX),
        "crash_window": {
            "source_profit": round(crash_src, 2),
            "trade_count": len(crash_trades),
            "baseline": {
                "net_1x": crash_b["net_1x"],
                "hfm_004": round(hfm_net(crash_b["net_1x"]), 2),
            },
            "full": {
                "net_1x": crash_f["net_1x"],
                "hfm_004": round(hfm_net(crash_f["net_1x"]), 2),
            },
        },
        "worst": worst_trades(trades),
        "interpretation": interp,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
