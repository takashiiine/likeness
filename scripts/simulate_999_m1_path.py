#!/usr/bin/env python3
"""
M1 path-based copy simulation vs linear interpolation.

Uses Dukascopy XAU/USD M1 + 999.htm entry/exit prices.
Outputs comparison for ex-5/19 and 5/19 crash day.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from m1_bars import M1BarStore, profit_at_time_m1
from trade_util import DEFAULT_HTML, parse_trades, profit_at_time_linear

ROOT = Path(__file__).resolve().parents[1]
OUT_JSON = ROOT / "Docs" / "999_m1_path_comparison.json"
OUT_MD = ROOT / "Docs" / "999_m1_path_comparison.md"

EXCLUDE_DATE = date(2026, 5, 19)
MAY19 = date(2026, 5, 19)
HOLD_SEC = 60
SOURCE_LOT_MAX = 0.03
HFM_FACTOR = 0.14105
SPREAD_004_7D = 66_217.0
HANDOFF_DAYS = 7


def hfm_net(source_1x: float, micro: float = 0.04) -> float:
    return source_1x * (micro / 0.01) * HFM_FACTOR


def sim_copy_receiver(
    trades: list[dict],
    profit_fn: Callable[[dict, datetime], float],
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

    stats = {
        "copied": 0,
        "skipped_cap": 0,
        "skipped_cap_profit": 0.0,
        "time_cuts": 0,
        "sync_closes": 0,
        "fallback_linear": 0,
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
            if source_lot_max is not None and tr["lot"] > SOURCE_LOT_MAX + 1e-8:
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
            p = profit_fn(tr, ev_time)
            if p >= 0:
                continue
            realize(tk, p)
            stats["time_cuts"] += 1
            if blocked_key:
                blocked.add(tk)
            continue
        if kind == "close":
            source_open.discard(tk)
            blocked.discard(tk)
            if tk in active:
                realize(tk, tr["profit"])
                stats["sync_closes"] += 1

    stats["net_1x"] = round(sum(realized.values()), 2)
    stats["realized_count"] = len(realized)
    return stats


def run_scenarios(
    trades: list[dict],
    label: str,
    store: M1BarStore | None,
    period_days: int,
) -> dict:
    scenarios = {}

    def run_one(name: str, profit_fn: Callable, hold: int, cap: float | None) -> None:
        s = sim_copy_receiver(trades, profit_fn, hold_sec=hold, source_lot_max=cap)
        scenarios[name] = {
            "net_1x": s["net_1x"],
            "hfm_004": round(hfm_net(s["net_1x"]), 2),
            "copied": s["copied"],
            "time_cuts": s["time_cuts"],
            "skipped_cap": s["skipped_cap"],
        }

    linear = profit_at_time_linear
    run_one("baseline_linear", linear, 999999, None)
    run_one("full_linear", linear, HOLD_SEC, SOURCE_LOT_MAX)

    if store is not None:
        before_missing = store.missing_lookups

        def m1_close(tr: dict, t: datetime) -> float:
            return profit_at_time_m1(store, tr, t, adverse=False)

        def m1_adverse(tr: dict, t: datetime) -> float:
            return profit_at_time_m1(store, tr, t, adverse=True)

        run_one("baseline_m1", m1_close, 999999, None)
        run_one("full_m1", m1_close, HOLD_SEC, SOURCE_LOT_MAX)
        run_one("full_m1_adverse", m1_adverse, HOLD_SEC, SOURCE_LOT_MAX)

        scenarios["_meta"] = {
            "m1_missing_lookups": store.missing_lookups - before_missing,
            "tz_offset_hours": store.tz_offset_hours,
        }

    spread = SPREAD_004_7D * (period_days / HANDOFF_DAYS) if scenarios.get("full_linear") else 0
    for key in list(scenarios.keys()):
        if key.startswith("_"):
            continue
        scenarios[key]["hfm_with_spread"] = round(scenarios[key]["hfm_004"] + spread, 2)

    return {"label": label, "trades": len(trades), "period_days": period_days, "scenarios": scenarios}


def delta(a: float, b: float) -> float:
    return round(b - a, 2)


def render_md(report: dict) -> str:
    lines = [
        "# M1経路 vs 線形近似 コピーシミュ比較",
        "",
        f"- 生成: {report['meta']['generated']}",
        f"- M1: `{report['meta']['m1_file']}` ({report['meta']['m1_bars']:,} bars)",
        f"- タイムゾーン: broker → UTC **-{report['meta']['tz_offset_hours']}h** "
        f"(median err {report['meta']['calibration_median_err']})",
        "",
        "## 比較表",
        "",
        "| 期間 | シナリオ | XM 1:1 | HFM 0.04 | 損切 | vs線形full |",
        "|---|---|---:|---:|---:|---:|",
    ]

    for block in report["periods"]:
        full_lin = block["scenarios"]["full_linear"]["hfm_004"]
        for key, label in [
            ("full_linear", "線形・完全"),
            ("full_m1", "M1・完全"),
            ("full_m1_adverse", "M1不利足・完全"),
            ("baseline_linear", "線形・素"),
            ("baseline_m1", "M1・素"),
        ]:
            if key not in block["scenarios"]:
                continue
            s = block["scenarios"][key]
            diff = ""
            if key.startswith("full_") and key != "full_linear":
                diff = f"{s['hfm_004'] - full_lin:+,.0f}"
            lines.append(
                f"| {block['label']} | {label} | {s['net_1x']:,.0f} | {s['hfm_004']:,.0f} | "
                f"{s['time_cuts']} | {diff} |"
            )

    lines += [
        "",
        "## 解釈",
        "",
        report["interpretation"],
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    all_trades = parse_trades(DEFAULT_HTML)
    store = M1BarStore()
    cal = store.calibrate_offset(all_trades)

    ex519 = [t for t in all_trades if t["close"].date() != EXCLUDE_DATE]
    may19 = [t for t in all_trades if t["close"].date() == MAY19]

    ex_days = len({t["close"].date() for t in ex519})
    blocks = [
        run_scenarios(ex519, "ex-5/19 (6日)", store, ex_days),
        run_scenarios(may19, "5/19 暴落日", store, 1),
    ]

    ex = blocks[0]["scenarios"]
    may = blocks[1]["scenarios"]
    interp = (
        f"- ex-5/19 Handoff完全: 線形 HFM **{ex['full_linear']['hfm_004']:,.0f}** → "
        f"M1 **{ex['full_m1']['hfm_004']:,.0f}**（差 {delta(ex['full_linear']['hfm_004'], ex['full_m1']['hfm_004']):+,.0f}）。\n"
        f"- 5/19 暴落日: 線形 **{may['full_linear']['hfm_004']:,.0f}** → "
        f"M1 **{may['full_m1']['hfm_004']:,.0f}**（差 {delta(may['full_linear']['hfm_004'], may['full_m1']['hfm_004']):+,.0f}）。\n"
        f"- M1不利足（損切判定にローソー/ハイ使用）: ex-5/19 **{ex['full_m1_adverse']['hfm_004']:,.0f}**, "
        f"5/19 **{may['full_m1_adverse']['hfm_004']:,.0f}**。\n"
        f"- M1データ欠落時は線形にフォールバック（本実行: {ex.get('_meta', {}).get('m1_missing_lookups', 0)} lookups）。"
    )

    report = {
        "meta": {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "m1_file": str(store.path.relative_to(ROOT)),
            "m1_bars": store.bar_count,
            "m1_range_utc": store.range_utc,
            "tz_offset_hours": store.tz_offset_hours,
            "calibration": cal,
            "calibration_median_err": cal.get("median_err"),
        },
        "periods": blocks,
        "interpretation": interp,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
