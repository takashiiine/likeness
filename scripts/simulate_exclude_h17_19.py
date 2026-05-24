#!/usr/bin/env python3
"""
Copy simulation excluding broker hours 17-19 (UTC+3 / XM想定).

Skips receiver copy when source trade opens at hour 17, 18, or 19.
Compares vs baseline Handoff full (0.03 cap + 1-min cut).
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
OUT_JSON = ROOT / "Docs" / "999_sim_exclude_h17_19.json"
OUT_MD = ROOT / "Docs" / "999_sim_exclude_h17_19.md"

EXCLUDE_DATE = date(2026, 5, 19)
MAY19 = date(2026, 5, 19)
HOLD_SEC = 60
SOURCE_LOT_MAX = 0.03
EXCLUDED_HOURS = {17, 18, 19}
SPREAD_004_7D = 66_217.0
HANDOFF_DAYS = 7


def filter_hours(trades: list[dict], excluded: set[int]) -> tuple[list[dict], list[dict]]:
    kept, skipped = [], []
    for t in trades:
        if t["open"].hour in excluded:
            skipped.append(t)
        else:
            kept.append(t)
    return kept, skipped


def sim_copy_exclude_hours(
    trades: list[dict],
    profit_fn: Callable[[dict, datetime], float],
    *,
    hold_sec: int = 60,
    source_lot_max: float | None = None,
    excluded_hours: set[int] | None = None,
) -> dict:
    excluded_hours = excluded_hours or set()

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

    stats = {
        "copied": 0,
        "skipped_cap": 0,
        "skipped_cap_profit": 0.0,
        "skipped_hours": 0,
        "skipped_hours_profit": 0.0,
        "time_cuts": 0,
        "sync_closes": 0,
    }

    def realize(ticket: str, pnl: float) -> None:
        if ticket in realized:
            return
        realized[ticket] = pnl
        active.discard(ticket)

    for ev_time, _p, kind, tr in events:
        tk = tr["ticket"]
        if kind == "open":
            source_open.add(tk)
            if tr["open"].hour in excluded_hours:
                stats["skipped_hours"] += 1
                stats["skipped_hours_profit"] += tr["profit"]
                continue
            if source_lot_max is not None and tr["lot"] > SOURCE_LOT_MAX + 1e-8:
                stats["skipped_cap"] += 1
                stats["skipped_cap_profit"] += tr["profit"]
                continue
            if tk in blocked:
                continue
            active.add(tk)
            stats["copied"] += 1
            continue
        if kind == "cut":
            if tk not in active or tk not in source_open or ev_time > tr["close"]:
                continue
            p = profit_fn(tr, ev_time)
            if p >= 0:
                continue
            realize(tk, p)
            stats["time_cuts"] += 1
            blocked.add(tk)
            continue
        if kind == "close":
            source_open.discard(tk)
            blocked.discard(tk)
            if tk in active:
                realize(tk, tr["profit"])
                stats["sync_closes"] += 1

    stats["net_1x"] = round(sum(realized.values()), 2)
    stats["hfm_004"] = round(hfm_net(stats["net_1x"]), 2)
    stats["realized_count"] = len(realized)
    return stats


def run_block(
    trades: list[dict],
    store: M1BarStore,
    label: str,
    period_days: int,
    *,
    exclude_hours: bool,
) -> dict:
    excluded = EXCLUDED_HOURS if exclude_hours else set()
    kept, skipped_h = filter_hours(trades, excluded)

    def run(name_suffix: str, use_m1: bool, exclude: bool) -> dict:
        ex = EXCLUDED_HOURS if exclude else set()
        pfn = (lambda tr, t: profit_at_time_m1(store, tr, t)) if use_m1 else profit_at_time_linear
        return sim_copy_exclude_hours(
            trades,
            pfn,
            hold_sec=HOLD_SEC,
            source_lot_max=SOURCE_LOT_MAX,
            excluded_hours=ex,
        )

    spread = SPREAD_004_7D * (period_days / HANDOFF_DAYS)
    out = {
        "label": label,
        "trades_total": len(trades),
        "trades_in_h17_19": len(skipped_h if exclude_hours else filter_hours(trades, EXCLUDED_HOURS)[1]),
        "source_profit_h17_19": round(sum(t["profit"] for t in filter_hours(trades, EXCLUDED_HOURS)[1]), 2),
        "baseline_linear": run("bl", False, False),
        "baseline_m1": run("bm", True, False),
        "exclude_linear": run("el", False, True),
        "exclude_m1": run("em", True, True),
    }
    for key in ("baseline_linear", "baseline_m1", "exclude_linear", "exclude_m1"):
        out[key]["hfm_with_spread"] = round(out[key]["hfm_004"] + spread, 2)
    return out


def hourly_breakdown(trades: list[dict], store: M1BarStore) -> list[dict]:
    by_h: dict[int, list[dict]] = defaultdict(list)
    for t in trades:
        by_h[t["open"].hour].append(t)
    rows = []
    for h in range(24):
        arr = by_h.get(h, [])
        if not arr:
            continue
        pfn = lambda tr, t, s=store: profit_at_time_m1(s, tr, t)
        full = sim_copy_exclude_hours(arr, pfn, hold_sec=HOLD_SEC, source_lot_max=SOURCE_LOT_MAX)
        rows.append(
            {
                "hour": h,
                "opens": len(arr),
                "source_profit": round(sum(t["profit"] for t in arr), 0),
                "copy_hfm_m1": full["hfm_004"],
                "excluded": h in EXCLUDED_HOURS,
            }
        )
    return rows


def render_md(report: dict) -> str:
    lines = [
        "# 17-19時除外 コピーシミュレーション",
        "",
        f"- 生成: {report['meta']['generated']}",
        f"- 除外: broker **17:00-19:59** 開始の取引（UTC+3）",
        f"- ルール: Handoff完全（0.03上限 + 1分損切）",
        "",
        "## 比較サマリー",
        "",
        "| 期間 | 方式 | 通常 | 17-19除外 | 差(HFM) |",
        "|---|:---:|---:|---:|---:|",
    ]
    for block in report["periods"]:
        bl = block["baseline_m1"]["hfm_004"]
        ex = block["exclude_m1"]["hfm_004"]
        lines.append(
            f"| {block['label']} | M1 | {bl:,.0f} | {ex:,.0f} | {ex-bl:+,.0f} |"
        )
        bl2 = block["baseline_linear"]["hfm_004"]
        ex2 = block["exclude_linear"]["hfm_004"]
        lines.append(
            f"| {block['label']} | 線形 | {bl2:,.0f} | {ex2:,.0f} | {ex2-bl2:+,.0f} |"
        )

    lines += [
        "",
        "## 詳細（M1損切）",
        "",
    ]
    for block in report["periods"]:
        b = block["baseline_m1"]
        e = block["exclude_m1"]
        lines += [
            f"### {block['label']}",
            "",
            f"- 全取引: {block['trades_total']:,} / 17-19開始: {block['trades_in_h17_19']:,} "
            f"（元損益 {block['source_profit_h17_19']:,.0f}）",
            "",
            "| | 通常 | 17-19除外 |",
            "|---|---:|---:|",
            f"| HFM 0.04 | {b['hfm_004']:,.0f} | {e['hfm_004']:,.0f} |",
            f"| XM 1:1 | {b['net_1x']:,.0f} | {e['net_1x']:,.0f} |",
            f"| コピー件数 | {b['copied']:,} | {e['copied']:,} |",
            f"| 時間帯スキップ | — | {e['skipped_hours']:,} |",
            f"| 0.03上限スキップ | {b['skipped_cap']:,} | {e['skipped_cap']:,} |",
            f"| 1分損切 | {b['time_cuts']:,} | {e['time_cuts']:,} |",
            "",
        ]

    lines += [
        "## 時間帯別（ex-5/19・M1 Handoff・通常）",
        "",
        "| 時 | 新規 | 元損益 | HFMコピー | 除外対象 |",
        "|---:|---:|---:|---:|---|",
    ]
    for r in report["hourly_ex519"]:
        mark = "**除外**" if r["excluded"] else ""
        lines.append(
            f"| {r['hour']:02d} | {r['opens']} | {r['source_profit']:,.0f} | {r['copy_hfm_m1']:,.0f} | {mark} |"
        )

    if report.get("surrogate_1y"):
        y = report["surrogate_1y"]
        lines += [
            "",
            "## 1年サロゲート（M1・日次合算）",
            "",
            "| | 通常 | 17-19除外 |",
            "|---|---:|---:|",
            f"| 年間HFM | {y['baseline_m1_total']:,.0f} | {y['exclude_m1_total']:,.0f} |",
            f"| 日平均HFM | {y['baseline_m1_avg']:,.0f} | {y['exclude_m1_avg']:,.0f} |",
            f"| 勝率 | {y['baseline_win_rate']*100:.0f}% | {y['exclude_win_rate']*100:.0f}% |",
            f"| 最悪日 | {y['baseline_worst']:,.0f} | {y['exclude_worst']:,.0f} |",
        ]

    lines += ["", "## 解釈", "", report["interpretation"], ""]
    return "\n".join(lines)


def surrogate_1y_summary(templates: list[dict], store: M1BarStore, jpy_factor: float) -> dict:
    from validate_1y import shift_trade, sim_day, summarize_daily, trading_days

    tmpl = [t for t in templates if t["open"].hour not in EXCLUDED_HOURS]
    days = trading_days(store)
    base_daily, ex_daily = [], []

    for d in days:
        day_all, day_ex = [], []
        for t in templates:
            st = shift_trade(t, d, store, jpy_factor)
            if st:
                day_all.append(st)
                if t["open"].hour not in EXCLUDED_HOURS:
                    day_ex.append(st)
        base_daily.append(sim_day(day_all, store, use_m1=True))
        ex_daily.append(sim_day(day_ex, store, use_m1=True))

    sb = summarize_daily(base_daily)
    se = summarize_daily(ex_daily)
    return {
        "baseline_m1_total": sb["total_hfm_004"],
        "exclude_m1_total": se["total_hfm_004"],
        "baseline_m1_avg": sb["avg_hfm_day"],
        "exclude_m1_avg": se["avg_hfm_day"],
        "baseline_win_rate": sb["win_rate"],
        "exclude_win_rate": se["win_rate"],
        "baseline_worst": sb["worst_hfm_day"],
        "exclude_worst": se["worst_hfm_day"],
        "templates_kept": len(tmpl),
        "templates_total": len(templates),
    }


def main() -> None:
    all_trades = parse_trades(DEFAULT_HTML)
    store = M1BarStore()
    store.calibrate_offset(all_trades)

    ex519 = [t for t in all_trades if t["close"].date() != EXCLUDE_DATE]
    may19 = [t for t in all_trades if t["close"].date() == MAY19]

    blocks = []
    for trades, label, days in [
        (ex519, "ex-5/19 (6日)", 6),
        (all_trades, "全7日（5/19含む）", 7),
        (may19, "5/19 単日", 1),
    ]:
        excluded = EXCLUDED_HOURS
        skipped = [t for t in trades if t["open"].hour in excluded]
        pfn_m1 = lambda tr, t: profit_at_time_m1(store, tr, t)

        baseline_m1 = sim_copy_exclude_hours(
            trades, pfn_m1, hold_sec=HOLD_SEC, source_lot_max=SOURCE_LOT_MAX, excluded_hours=set()
        )
        exclude_m1 = sim_copy_exclude_hours(
            trades, pfn_m1, hold_sec=HOLD_SEC, source_lot_max=SOURCE_LOT_MAX, excluded_hours=excluded
        )
        baseline_lin = sim_copy_exclude_hours(
            trades, profit_at_time_linear, hold_sec=HOLD_SEC, source_lot_max=SOURCE_LOT_MAX, excluded_hours=set()
        )
        exclude_lin = sim_copy_exclude_hours(
            trades, profit_at_time_linear, hold_sec=HOLD_SEC, source_lot_max=SOURCE_LOT_MAX, excluded_hours=excluded
        )
        spread = SPREAD_004_7D * (days / HANDOFF_DAYS)
        for s in (baseline_m1, exclude_m1, baseline_lin, exclude_lin):
            s["hfm_with_spread"] = round(s["hfm_004"] + spread, 2)

        blocks.append(
            {
                "label": label,
                "days": days,
                "trades_total": len(trades),
                "trades_in_h17_19": len(skipped),
                "source_profit_h17_19": round(sum(t["profit"] for t in skipped), 2),
                "baseline_m1": baseline_m1,
                "exclude_m1": exclude_m1,
                "baseline_linear": baseline_lin,
                "exclude_linear": exclude_lin,
            }
        )

    hourly = hourly_breakdown(ex519, store)

    from validate_1y import calibrate_jpy_factor

    jpy = calibrate_jpy_factor(all_trades, store)
    sur = surrogate_1y_summary(all_trades, store, jpy)

    ex6 = blocks[0]
    interp = (
        f"- **ex-5/19 M1 Handoff**: 通常 **{ex6['baseline_m1']['hfm_004']:,.0f}** → 17-19除外 **{ex6['exclude_m1']['hfm_004']:,.0f}** "
        f"（差 {ex6['exclude_m1']['hfm_004']-ex6['baseline_m1']['hfm_004']:+,.0f}）。\n"
        f"- 17-19開始 {ex6['trades_in_h17_19']:,}件（元損益 {ex6['source_profit_h17_19']:,.0f}）をスキップ。\n"
        f"- **全7日**: 通常 {blocks[1]['baseline_m1']['hfm_004']:,.0f} → 除外 {blocks[1]['exclude_m1']['hfm_004']:,.0f}。\n"
        f"- **5/19単日**: 通常 {blocks[2]['baseline_m1']['hfm_004']:,.0f} → 除外 {blocks[2]['exclude_m1']['hfm_004']:,.0f} "
        f"（16時台暴落は残る、17時以降の取引のみ除外）。\n"
        f"- **1年サロゲート M1**: 通常 {sur['baseline_m1_total']:,.0f} → 除外 {sur['exclude_m1_total']:,.0f} "
        f"（日平均 {sur['exclude_m1_avg']:,.0f}）。\n"
        f"- 17-19は急騰急落が多い時間帯だが、999.htmでは**コピー元のプラス取引も集中**している。"
    )

    report = {
        "meta": {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "excluded_hours_broker": sorted(EXCLUDED_HOURS),
            "rules": "Handoff full: 0.03 cap + 1min cut",
        },
        "periods": blocks,
        "hourly_ex519": hourly,
        "surrogate_1y": sur,
        "interpretation": interp,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
