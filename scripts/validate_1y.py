#!/usr/bin/env python3
"""
1-year validation using M1 history + 999.htm trade pattern replay.

Method:
  - Calibrate JPY/point/lot from 999.htm trades on known dates
  - Replay trade templates (time, lot, direction, duration) onto each M1 day
  - Run Handoff copy rules (0.03 cap + 1-min M1 cut) per day
  - Scan M1 for flash-crash / stress days

Limitation: trade *frequency and timing* come from 999 (7 days), not full year history.
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from m1_bars import M1BarStore, profit_at_time_m1
from simulate_999_m1_path import hfm_net, sim_copy_receiver
from trade_util import DEFAULT_HTML, parse_trades, profit_at_time_linear

ROOT = Path(__file__).resolve().parents[1]
OUT_JSON = ROOT / "Docs" / "999_validate_1y.json"
OUT_MD = ROOT / "Docs" / "999_validate_1y.md"

HOLD_SEC = 60
SOURCE_LOT_MAX = 0.03
HFM_FACTOR = 0.14105
SPREAD_PER_DAY_004 = 66_217.0 / 7.0
MIN_BARS_PER_DAY = 500


def calibrate_jpy_factor(trades: list[dict], store: M1BarStore) -> float:
    ratios: list[float] = []
    for t in trades:
        entry = store.price_at(t["open"])
        exit_px = store.price_at(t["close"])
        if entry is None or exit_px is None:
            continue
        move = (exit_px - entry) if t["type"] == "buy" else (entry - exit_px)
        if abs(move) < 1e-6 or t["lot"] <= 0:
            continue
        ratios.append(t["profit"] / (move * (t["lot"] / 0.01)))
    if not ratios:
        raise RuntimeError("Could not calibrate JPY factor")
    return statistics.median(ratios)


def shift_trade(template: dict, target: date, store: M1BarStore, jpy_factor: float) -> dict | None:
    open_dt = datetime.combine(target, template["open"].time())
    close_dt = open_dt + timedelta(seconds=template["dur_sec"])
    entry = store.price_at(open_dt)
    exit_px = store.price_at(close_dt)
    if entry is None or exit_px is None:
        return None
    typ = template["type"]
    lot = template["lot"]
    move = (exit_px - entry) if typ == "buy" else (entry - exit_px)
    profit = jpy_factor * move * (lot / 0.01)
    return {
        "ticket": f"{template['ticket']}_{target.isoformat()}",
        "open": open_dt,
        "close": close_dt,
        "type": typ,
        "lot": lot,
        "open_price": entry,
        "close_price": exit_px,
        "profit": round(profit, 2),
        "dur_sec": template["dur_sec"],
    }


def trading_days(store: M1BarStore) -> list[date]:
    counts: dict[date, int] = defaultdict(int)
    for ts in store.times:
        broker = ts + timedelta(hours=store.tz_offset_hours)
        counts[broker.date()] += 1
    return sorted(d for d, n in counts.items() if n >= MIN_BARS_PER_DAY)


def daily_m1_stress(store: M1BarStore) -> list[dict]:
    by_day: dict[date, list[int]] = defaultdict(list)
    for i, ts in enumerate(store.times):
        broker = ts + timedelta(hours=store.tz_offset_hours)
        by_day[broker.date()].append(i)

    rows: list[dict] = []
    for d in sorted(by_day):
        idxs = by_day[d]
        if len(idxs) < MIN_BARS_PER_DAY:
            continue
        opens = [store.opens[i] for i in idxs]
        highs = [store.highs[i] for i in idxs]
        lows = [store.lows[i] for i in idxs]
        closes = [store.closes[i] for i in idxs]
        day_open, day_close = opens[0], closes[-1]
        day_high, day_low = max(highs), min(lows)
        max_1m_drop = 0.0
        max_1m_rise = 0.0
        for i in idxs[1:]:
            drop = store.opens[i] - store.lows[i]
            rise = store.highs[i] - store.opens[i]
            max_1m_drop = max(max_1m_drop, drop)
            max_1m_rise = max(max_1m_rise, rise)
        rows.append(
            {
                "date": str(d),
                "bars": len(idxs),
                "range": round(day_high - day_low, 2),
                "change": round(day_close - day_open, 2),
                "max_1m_drop": round(max_1m_drop, 2),
                "max_1m_rise": round(max_1m_rise, 2),
            }
        )
    return rows


def sim_day(
    trades: list[dict],
    store: M1BarStore,
    *,
    use_m1: bool,
) -> dict:
    if not trades:
        return {"net_1x": 0.0, "hfm_004": 0.0, "copied": 0, "time_cuts": 0, "skipped_cap": 0, "trades": 0}

    if use_m1:
        profit_fn = lambda tr, t: profit_at_time_m1(store, tr, t, adverse=False)
    else:
        profit_fn = profit_at_time_linear

    s = sim_copy_receiver(trades, profit_fn, hold_sec=HOLD_SEC, source_lot_max=SOURCE_LOT_MAX)
    return {
        "net_1x": s["net_1x"],
        "hfm_004": round(hfm_net(s["net_1x"]), 2),
        "copied": s["copied"],
        "time_cuts": s["time_cuts"],
        "skipped_cap": s["skipped_cap"],
        "trades": len(trades),
    }


def summarize_daily(rows: list[dict]) -> dict:
    hfm = [r["hfm_004"] for r in rows]
    xm = [r["net_1x"] for r in rows]
    pos = sum(1 for x in hfm if x > 0)
    neg = sum(1 for x in hfm if x < 0)
    return {
        "days": len(rows),
        "total_hfm_004": round(sum(hfm), 2),
        "total_xm_1x": round(sum(xm), 2),
        "avg_hfm_day": round(statistics.mean(hfm), 2) if hfm else 0,
        "median_hfm_day": round(statistics.median(hfm), 2) if hfm else 0,
        "win_days": pos,
        "loss_days": neg,
        "win_rate": round(pos / len(hfm), 3) if hfm else 0,
        "worst_hfm_day": round(min(hfm), 2) if hfm else 0,
        "best_hfm_day": round(max(hfm), 2) if hfm else 0,
        "pct5_worst": round(sum(sorted(hfm)[: max(1, len(hfm) // 20)]), 2) if hfm else 0,
    }


def monthly_agg(daily: list[dict]) -> list[dict]:
    by_m: dict[str, list[dict]] = defaultdict(list)
    for r in daily:
        by_m[r["date"][:7]].append(r)
    out = []
    for m in sorted(by_m):
        s = summarize_daily(by_m[m])
        s["month"] = m
        out.append(s)
    return out


def render_md(report: dict) -> str:
    a = report["anchor_7d"]
    y = report["surrogate_1y"]
    stress = report["m1_stress"]
    lines = [
        "# 過去1年 M1検証レポート",
        "",
        f"- 生成: {report['meta']['generated']}",
        f"- M1: {report['meta']['m1_bars']:,} bars ({report['meta']['m1_from']} .. {report['meta']['m1_to']})",
        f"- テンプレート: {report['meta']['template_trades']:,}件（999.htm）",
        f"- 検証日数: {y['summary']['days']} 営業日",
        "",
        "## 方法",
        "",
        report["method_note"],
        "",
        "## 1. アンカー（999.htm 実取引・7日）",
        "",
        "| 期間 | シナリオ | XM 1:1 | HFM 0.04 | 損切 |",
        "|---|---|---:|---:|---:|",
    ]
    for label, key in [("線形・完全", "full_linear"), ("M1・完全", "full_m1")]:
        r = a[key]
        lines.append(f"| {a['label']} | {label} | {r['net_1x']:,.0f} | {r['hfm_004']:,.0f} | {r['time_cuts']} |")

    s = y["summary"]
    sm = y["summary_m1"]
    lines += [
        "",
        "## 2. 1年サロゲート（取引パターン × 各日M1）",
        "",
        "### Handoff完全（0.03上限 + 1分損切）",
        "",
        "| 指標 | 線形損切 | M1損切 |",
        "|---|---:|---:|",
        f"| 年間HFM合計 | {s['total_hfm_004']:,.0f} | {sm['total_hfm_004']:,.0f} |",
        f"| 日平均HFM | {s['avg_hfm_day']:,.0f} | {sm['avg_hfm_day']:,.0f} |",
        f"| 中央値/日 | {s['median_hfm_day']:,.0f} | {sm['median_hfm_day']:,.0f} |",
        f"| 勝ち日 / 負け日 | {s['win_days']} / {s['loss_days']} | {sm['win_days']} / {sm['loss_days']} |",
        f"| 勝率 | {s['win_rate']*100:.1f}% | {sm['win_rate']*100:.1f}% |",
        f"| 最悪日 | {s['worst_hfm_day']:,.0f} | {sm['worst_hfm_day']:,.0f} |",
        f"| ベスト日 | {s['best_hfm_day']:,.0f} | {sm['best_hfm_day']:,.0f} |",
        f"| 下位5%日合計 | {s['pct5_worst']:,.0f} | {sm['pct5_worst']:,.0f} |",
        "",
        "### 月次（M1損切）",
        "",
        "| 月 | 日数 | HFM合計 | 日平均 | 勝率 |",
        "|---|---:|---:|---:|---:|",
    ]
    for m in y["monthly_m1"]:
        lines.append(
            f"| {m['month']} | {m['days']} | {m['total_hfm_004']:,.0f} | {m['avg_hfm_day']:,.0f} | {m['win_rate']*100:.0f}% |"
        )

    lines += [
        "",
        "## 3. M1ストレス（市場側・1年）",
        "",
        f"- 5/19実測 max 1分下落参考: **{stress['may19_ref_drop']}** USD",
        f"- 1年 max 1分下落: **{stress['max_1m_drop_year']}** USD（{stress['max_drop_date']}）",
        f"- 5/19級（>={stress['crash_threshold']} USD/分）の日数: **{stress['crash_like_days']}** / {stress['total_days']}",
        "",
        "### ワースト10日（1分最大下落）",
        "",
        "| 日付 | レンジ | 1分最大下落 | 1分最大上昇 |",
        "|---|---:|---:|---:|",
    ]
    for r in stress["worst_drop_days"][:10]:
        lines.append(
            f"| {r['date']} | {r['range']:.1f} | {r['max_1m_drop']:.1f} | {r['max_1m_rise']:.1f} |"
        )

    lines += [
        "",
        "### サロゲート最悪10日（M1 Handoff完全）",
        "",
        "| 日付 | HFM | XM | 損切 | 1分下落 |",
        "|---|---:|---:|---:|---:|",
    ]
    stress_by_date = {r["date"]: r for r in report["m1_stress"]["all_days"]}
    for r in y["worst_days_m1"][:10]:
        st = stress_by_date.get(r["date"], {})
        lines.append(
            f"| {r['date']} | {r['hfm_004']:,.0f} | {r['net_1x']:,.0f} | {r['time_cuts']} | {st.get('max_1m_drop', 0):.1f} |"
        )

    lines += ["", "## 4. 解釈", "", report["interpretation"], ""]
    return "\n".join(lines)


def main() -> None:
    templates = parse_trades(DEFAULT_HTML)
    store = M1BarStore()
    store.calibrate_offset(templates)
    jpy_factor = calibrate_jpy_factor(templates, store)

    # Anchor: actual trades on real dates
    anchor_dates = sorted({t["close"].date() for t in templates})
    anchor_trades = templates
    anchor_linear = sim_day(anchor_trades, store, use_m1=False)
    anchor_m1 = sim_day(anchor_trades, store, use_m1=True)

    # M1 stress scan
    stress_rows = daily_m1_stress(store)
    may19_stress = next((r for r in stress_rows if r["date"] == "2026-05-19"), None)
    may19_drop = may19_stress["max_1m_drop"] if may19_stress else 15.0
    crash_threshold = max(10.0, may19_drop * 0.5)
    crash_like = [r for r in stress_rows if r["max_1m_drop"] >= crash_threshold]
    worst_drops = sorted(stress_rows, key=lambda x: x["max_1m_drop"], reverse=True)

    # Surrogate: replay templates on each trading day
    days = trading_days(store)
    daily_linear: list[dict] = []
    daily_m1: list[dict] = []

    print(f"Replaying {len(templates)} templates x {len(days)} days ...")
    for i, d in enumerate(days):
        day_trades: list[dict] = []
        for tmpl in templates:
            st = shift_trade(tmpl, d, store, jpy_factor)
            if st is not None:
                day_trades.append(st)
        dl = sim_day(day_trades, store, use_m1=False)
        dm = sim_day(day_trades, store, use_m1=True)
        dl["date"] = str(d)
        dm["date"] = str(d)
        daily_linear.append(dl)
        daily_m1.append(dm)
        if (i + 1) % 30 == 0:
            print(f"  {i+1}/{len(days)} days ...")

    sum_lin = summarize_daily(daily_linear)
    sum_m1 = summarize_daily(daily_m1)
    worst_m1 = sorted(daily_m1, key=lambda x: x["hfm_004"])[:15]

    # Compare 7-day anchor to same dates in surrogate
    anchor_day_set = {str(d) for d in anchor_dates}
    sur_anchor_days = [r for r in daily_m1 if r["date"] in anchor_day_set]
    sur_anchor_sum = summarize_daily(sur_anchor_days)

    interp = (
        f"- **999.htm実取引7日** M1 Handoff: HFM **{anchor_m1['hfm_004']:,.0f}**（線形 {anchor_linear['hfm_004']:,.0f}）。\n"
        f"- **1年サロゲート** M1 Handoff: 年間 **{sum_m1['total_hfm_004']:,.0f}** / 日平均 **{sum_m1['avg_hfm_day']:,.0f}** "
        f"（{sum_m1['days']}日、勝率 {sum_m1['win_rate']*100:.0f}%）。\n"
        f"- 線形損切なら年間 **{sum_lin['total_hfm_004']:,.0f}** → M1経路で **{sum_m1['total_hfm_004'] - sum_lin['total_hfm_004']:+,.0f}** の差。\n"
        f"- 最悪日 M1: **{sum_m1['worst_hfm_day']:,.0f}** HFM / 下位5%日合計 **{sum_m1['pct5_worst']:,.0f}**。\n"
        f"- 5/19級ストレス日（1分下落>={crash_threshold:.0f}USD）: **{len(crash_like)}**日。\n"
        f"- ⚠️ サロゲートは999の**取引頻度・時間帯**を1年に投影。実際のXM稼働日数・相場環境とは異なる。"
    )

    report = {
        "meta": {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "m1_bars": store.bar_count,
            "m1_from": store.range_utc[0],
            "m1_to": store.range_utc[1],
            "template_trades": len(templates),
            "jpy_factor_per_001lot_per_point": round(jpy_factor, 2),
            "tz_offset_hours": store.tz_offset_hours,
        },
        "method_note": (
            "999.htmの各取引（時刻・ロット・方向・保有秒）をテンプレートとし、"
            "過去1年の各営業日に同じパターンを重ね、Dukascopy M1で損益を計算。"
            "Handoff完全設定（0.03上限 + 1分M1損切）を日次適用し合算。"
        ),
        "anchor_7d": {
            "label": f"{anchor_dates[0]}..{anchor_dates[-1]}",
            "days": len(anchor_dates),
            "full_linear": anchor_linear,
            "full_m1": anchor_m1,
            "surrogate_same_dates_hfm": sur_anchor_sum["total_hfm_004"],
        },
        "surrogate_1y": {
            "summary": sum_lin,
            "summary_m1": sum_m1,
            "monthly_m1": monthly_agg(daily_m1),
            "worst_days_m1": worst_m1,
        },
        "m1_stress": {
            "total_days": len(stress_rows),
            "may19_ref_drop": may19_drop,
            "max_1m_drop_year": worst_drops[0]["max_1m_drop"] if worst_drops else 0,
            "max_drop_date": worst_drops[0]["date"] if worst_drops else None,
            "crash_threshold": crash_threshold,
            "crash_like_days": len(crash_like),
            "worst_drop_days": worst_drops[:20],
            "all_days": stress_rows,
        },
        "interpretation": interp,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "m1_stress"}, ensure_ascii=False, indent=2))
    print(f"\nSaved: {OUT_MD}")


if __name__ == "__main__":
    main()
