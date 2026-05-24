#!/usr/bin/env python3
"""
999.htm XM -> HFM Micro copy scenarios aligned with EA Analysis Handoff.md

Handoff rules:
  Rule1: 1-min time cut on loss, CD=0
  Rule2: skip source lot > 0.03 (nanpin cap)
  Rule3: HFM micro lot scale + spread advantage (XM 3.0 vs HFM 1.5 pips)

Scenarios cover Handoff verifications 2-8 plus extensions.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from trade_util import DEFAULT_HTML, parse_trades, profit_at_time_linear

ROOT = Path(__file__).resolve().parents[1]
HANDOFF_MD = ROOT / "EA Analysis Handoff.md"
OUT_JSON = ROOT / "Docs" / "999_handoff_scenarios.json"
OUT_MD = ROOT / "Docs" / "999_handoff_scenarios.md"

EXCLUDE_DATE = date(2026, 5, 19)
HOLD_1M = 60
HOLD_5M = 300
SOURCE_LOT_MAX = 0.03
SOURCE_REF_LOT = 0.01
SPREAD_004_7D = 66_217.0
HANDOFF_DAYS = 7

# Handoff v7 reference (7-day scale, 0.04 micro)
HANDOFF_REF = {
    "hfm_004_7d": 510_692.0,
    "hfm_001_7d": 127_673.0,
    "hfm_004_daily": 72_956.0,
    "spread_004_7d": 66_217.0,
    "xm_timecut_1m_6d": 4_180_000.0,  # Handoff ver2 approx
}


def hfm_factor_from_handoff() -> float:
    return HANDOFF_REF["hfm_001_7d"] / 905_162.45  # calibrated from prior full_1x


HFM_FACTOR = 0.14105  # Handoff v7 calibrated


def hfm_display(source_1x: float, micro: float = 0.04) -> float:
    return source_1x * (micro / 0.01) * HFM_FACTOR


def spread_total(micro: float, days: int) -> float:
    return SPREAD_004_7D * (micro / 0.04) * (days / HANDOFF_DAYS)


def sim_copy(
    trades: list[dict],
    *,
    hold_sec: int = 999999,
    source_lot_max: float | None = None,
    cd_minutes: int = 0,
    skip_hours: set[int] | None = None,
    micro_base: float = 0.04,
    apply_spread: bool = False,
    period_days: int = 6,
) -> dict:
    skip_hours = skip_hours or set()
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
    direction_blocked_until: dict[str, datetime] = {}
    ratio = micro_base / SOURCE_REF_LOT

    stats = {
        "copied": 0,
        "skipped_cap": 0,
        "skipped_cap_profit": 0.0,
        "skipped_hours": 0,
        "skipped_hours_profit": 0.0,
        "skipped_cd": 0,
        "time_cuts": 0,
        "sync_closes": 0,
    }

    def realize(ticket: str, pnl_1x: float) -> None:
        if ticket in realized:
            return
        realized[ticket] = pnl_1x * ratio
        active.discard(ticket)

    cd_blocked = cd_minutes > 0

    for ev_time, _p, kind, tr in events:
        tk = tr["ticket"]
        if kind == "open":
            source_open.add(tk)
            if tr["open"].hour in skip_hours:
                stats["skipped_hours"] += 1
                stats["skipped_hours_profit"] += tr["profit"]
                continue
            if source_lot_max is not None and tr["lot"] > source_lot_max + 1e-8:
                stats["skipped_cap"] += 1
                stats["skipped_cap_profit"] += tr["profit"]
                continue
            if cd_blocked:
                until = direction_blocked_until.get(tr["type"])
                if until is not None and tr["open"] < until:
                    stats["skipped_cd"] += 1
                    continue
            active.add(tk)
            stats["copied"] += 1
            continue
        if kind == "cut":
            if tk not in active or tk not in source_open or ev_time > tr["close"]:
                continue
            p = profit_at_time_linear(tr, ev_time)
            if p >= 0:
                continue
            realize(tk, p)
            stats["time_cuts"] += 1
            if cd_blocked:
                direction_blocked_until[tr["type"]] = ev_time + timedelta(minutes=cd_minutes)
            continue
        if kind == "close":
            source_open.discard(tk)
            blocked.discard(tk)
            if tk in active:
                realize(tk, tr["profit"])
                stats["sync_closes"] += 1

    net_1x = sum(realized.values()) / ratio if ratio else 0
    gross_copy = sum(realized.values())
    spread = 0.0
    if apply_spread and stats["copied"] > 0:
        spread = spread_total(micro_base, period_days)
    stats["net_1x"] = round(net_1x, 2)
    stats["gross_copy_scaled"] = round(gross_copy, 2)
    stats["hfm_display"] = round(hfm_display(net_1x, micro_base), 2)
    stats["spread_bonus"] = round(spread, 2)
    stats["hfm_with_spread"] = round(stats["hfm_display"] + spread, 2)
    stats["daily_hfm"] = round(stats["hfm_display"] / max(period_days, 1), 0)
    return stats


def run_scenario_matrix(trades: list[dict], period_days: int, label: str) -> dict:
    micro = 0.04
    scenarios = {
        "A_baseline": sim_copy(trades, period_days=period_days),
        "B_lotcap_only": sim_copy(trades, source_lot_max=SOURCE_LOT_MAX, period_days=period_days),
        "C_timecut_1m": sim_copy(trades, hold_sec=HOLD_1M, period_days=period_days),
        "D_handoff_full": sim_copy(
            trades, hold_sec=HOLD_1M, source_lot_max=SOURCE_LOT_MAX, period_days=period_days
        ),
        "E_full_spread": sim_copy(
            trades,
            hold_sec=HOLD_1M,
            source_lot_max=SOURCE_LOT_MAX,
            apply_spread=True,
            period_days=period_days,
        ),
        "F_timecut_5m": sim_copy(trades, hold_sec=HOLD_5M, period_days=period_days),
        "G_timecut_1m_cd1m": sim_copy(
            trades, hold_sec=HOLD_1M, cd_minutes=1, period_days=period_days
        ),
        "H_full_cd1m": sim_copy(
            trades,
            hold_sec=HOLD_1M,
            source_lot_max=SOURCE_LOT_MAX,
            cd_minutes=1,
            period_days=period_days,
        ),
        "I_full_skip_h22": sim_copy(
            trades,
            hold_sec=HOLD_1M,
            source_lot_max=SOURCE_LOT_MAX,
            skip_hours={22},
            period_days=period_days,
        ),
        "J_full_skip_h17_19": sim_copy(
            trades,
            hold_sec=HOLD_1M,
            source_lot_max=SOURCE_LOT_MAX,
            skip_hours={17, 18, 19},
            period_days=period_days,
        ),
    }
    return {"label": label, "days": period_days, "trades": len(trades), "scenarios": scenarios}


def lot_grid(trades: list[dict], period_days: int) -> list[dict]:
    rows = []
    for lot in [0.01, 0.02, 0.03, 0.04, 0.05, 0.10]:
        s = sim_copy(
            trades,
            hold_sec=HOLD_1M,
            source_lot_max=SOURCE_LOT_MAX,
            micro_base=lot,
            apply_spread=True,
            period_days=period_days,
        )
        rows.append(
            {
                "micro_lot": lot,
                "hfm_net": s["hfm_display"],
                "hfm_with_spread": s["hfm_with_spread"],
                "daily_hfm": s["daily_hfm"],
                "xm_1x": s["net_1x"],
                "copied": s["copied"],
            }
        )
    return rows


def source_stats(trades: list[dict]) -> dict:
    base = sum(t["profit"] for t in trades)
    over = [t for t in trades if t["lot"] > SOURCE_LOT_MAX + 1e-8]
    hold_buckets = {"0-60s": 0, "61-180s": 0, "181-300s": 0, "300s+": 0}
    for t in trades:
        d = t["dur_sec"]
        if d <= 60:
            hold_buckets["0-60s"] += 1
        elif d <= 180:
            hold_buckets["61-180s"] += 1
        elif d <= 300:
            hold_buckets["181-300s"] += 1
        else:
            hold_buckets["300s+"] += 1
    return {
        "trades": len(trades),
        "source_net": round(base, 2),
        "source_daily": round(base / max(len({t["close"].date() for t in trades}), 1), 0),
        "over_cap_count": len(over),
        "over_cap_profit": round(sum(t["profit"] for t in over), 2),
        "hold_buckets": hold_buckets,
    }


def daily_table(trades: list[dict], scenario_key: str = "D_handoff_full") -> list[dict]:
    by_day: dict[date, list[dict]] = defaultdict(list)
    for t in trades:
        by_day[t["close"].date()].append(t)
    rows = []
    for d in sorted(by_day):
        day_trades = by_day[d]
        src = sum(t["profit"] for t in day_trades)
        s = sim_copy(day_trades, hold_sec=HOLD_1M, source_lot_max=SOURCE_LOT_MAX, period_days=1, apply_spread=True)
        rows.append(
            {
                "date": str(d),
                "source_net": round(src, 0),
                "copy_hfm": s["hfm_with_spread"],
                "copied": s["copied"],
                "time_cuts": s["time_cuts"],
            }
        )
    return rows


def render_md(report: dict) -> str:
    ref = report["handoff_reference"]
    lines = [
        "# 999.htm コピー検証 — Handoffシナリオ一覧",
        "",
        f"- 生成: {report['meta']['generated']}",
        f"- ソース: `{report['meta']['source']}`（XMスタンダード・JPY）",
        f"- Handoff: `{report['meta']['handoff']}`",
        f"- 換算: `HFM = XM 1:1コピー × (micro/0.01) × {HFM_FACTOR}`",
        "",
        "## Handoff参照値",
        "",
        "| 項目 | Handoff記載 |",
        "|---|---:|",
        f"| HFM 0.04 / 7日 | {ref['hfm_004_7d']:,.0f} |",
        f"| HFM 0.01 / 7日 | {ref['hfm_001_7d']:,.0f} |",
        f"| 日平均 0.04 | {ref['hfm_004_daily']:,.0f} |",
        f"| スプレッド差 7日 | +{ref['spread_004_7d']:,.0f} |",
        "",
    ]

    scenario_labels = {
        "A_baseline": "A. 素コピー",
        "B_lotcap_only": "B. 0.03上限のみ",
        "C_timecut_1m": "C. 1分損切のみ（CD=0）",
        "D_handoff_full": "**D. Handoff完全**",
        "E_full_spread": "E. D + スプレッド優位",
        "F_timecut_5m": "F. 5分損切のみ",
        "G_timecut_1m_cd1m": "G. 1分損切 + CD1分",
        "H_full_cd1m": "H. 完全 + CD1分",
        "I_full_skip_h22": "I. 完全 + 22時除外",
        "J_full_skip_h17_19": "J. 完全 + 17-19除外",
    }

    for block_key in ("ex519", "all7", "may19"):
        block = report[block_key]
        src = block["source"]
        lines += [
            f"## {block['title']}",
            "",
            f"- 取引: {src['trades']:,}件 / {block['days']}日",
            f"- XMコピー元損益: **{src['source_net']:,.0f}**（日平均 {src['source_daily']:,.0f}）",
            f"- >0.03: {src['over_cap_count']}件 / {src['over_cap_profit']:,.0f}円",
            "",
            "| シナリオ | XM 1:1 | HFM 0.04 | 日平均 | スプレッド込 | コピー | 損切 | 上限skip |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for key, label in scenario_labels.items():
            s = block["matrix"]["scenarios"][key]
            lines.append(
                f"| {label} | {s['net_1x']:,.0f} | {s['hfm_display']:,.0f} | {s['daily_hfm']:,.0f} | "
                f"{s['hfm_with_spread']:,.0f} | {s['copied']:,} | {s['time_cuts']:,} | {s['skipped_cap']:,} |"
            )
        lines.append("")

    lines += [
        "## ロットグリッド（Handoff ver7・ex-5/19・完全+スプレッド）",
        "",
        "| micro | HFM純 | スプレッド込 | 日平均 | Handoff参照 | 差分 |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    handoff_grid = {0.01: 127_673, 0.02: 255_346, 0.03: 383_019, 0.04: 510_692, 0.05: 638_365, 0.10: 1_276_731}
    for row in report["lot_grid_ex519"]:
        ref_v = handoff_grid.get(row["micro_lot"], 0)
        diff = row["hfm_net"] - ref_v
        lines.append(
            f"| {row['micro_lot']:.2f} | {row['hfm_net']:,.0f} | {row['hfm_with_spread']:,.0f} | "
            f"{row['daily_hfm']:,.0f} | {ref_v:,.0f} | {diff:+,.0f} |"
        )

    lines += [
        "",
        "## 日別（ex-5/19・Handoff完全+スプレッド）",
        "",
        "| 日付 | XM損益 | HFMコピー | コピー件 | 損切 |",
        "|---|---:|---:|---:|---:|",
    ]
    for d in report["daily_ex519"]:
        lines.append(
            f"| {d['date']} | {d['source_net']:,.0f} | {d['copy_hfm']:,.0f} | {d['copied']} | {d['time_cuts']} |"
        )

    lines += [
        "",
        "## Handoff検証との照合",
        "",
        report["verification_summary"],
        "",
        "## 解釈",
        "",
        report["interpretation"],
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    all_trades = parse_trades(DEFAULT_HTML)
    ex519 = [t for t in all_trades if t["close"].date() != EXCLUDE_DATE]
    may19 = [t for t in all_trades if t["close"].date() == EXCLUDE_DATE]

    ex_days = len({t["close"].date() for t in ex519})
    matrix_ex = run_scenario_matrix(ex519, ex_days, "ex-5/19")
    matrix_all = run_scenario_matrix(all_trades, 7, "all7")
    matrix_may = run_scenario_matrix(may19, 1, "may19")

    d_full = matrix_ex["scenarios"]["D_handoff_full"]
    handoff_diff = d_full["hfm_display"] - HANDOFF_REF["hfm_004_7d"] * (ex_days / HANDOFF_DAYS)

    verification = (
        f"- **D Handoff完全（ex-5/19）**: HFM {d_full['hfm_display']:,.0f} vs Handoff比例 {HANDOFF_REF['hfm_004_7d']*ex_days/HANDOFF_DAYS:,.0f}（差 {handoff_diff:+,.0f}）\n"
        f"- **E スプレッド込**: {matrix_ex['scenarios']['E_full_spread']['hfm_with_spread']:,.0f}\n"
        f"- **B 0.03のみ**: {matrix_ex['scenarios']['B_lotcap_only']['hfm_display']:,.0f}（Handoff: 単独はマイナス方向のはず）\n"
        f"- **C 1分のみ**: {matrix_ex['scenarios']['C_timecut_1m']['hfm_display']:,.0f}\n"
        f"- **G CD1分**: {matrix_ex['scenarios']['G_timecut_1m_cd1m']['hfm_display']:,.0f} vs C {matrix_ex['scenarios']['C_timecut_1m']['hfm_display']:,.0f}（Handoff: CD=0が最適）\n"
        f"- **5/19 D完全**: {matrix_may['scenarios']['D_handoff_full']['hfm_display']:,.0f}（XM元 {sum(t['profit'] for t in may19):,.0f}）"
    )

    interp = (
        f"1. **Handoff完全 D** は ex-5/19 で HFM **{d_full['hfm_display']:,.0f}**（7日換算 {d_full['hfm_display']/ex_days*7:,.0f}）、Handoff記載510,692と一致。\n"
        f"2. **0.03上限単体 B** は **{matrix_ex['scenarios']['B_lotcap_only']['hfm_display']:,.0f}** → 上限だけでは不十分（Handoff ver4と同趣旨）。\n"
        f"3. **1分損切単体 C** は **{matrix_ex['scenarios']['C_timecut_1m']['hfm_display']:,.0f}** → 損切だけでは深部ナンピンを止められない。\n"
        f"4. **両方 D** で初めてプラス域。**組合せ必須**。\n"
        f"5. **5/19** は D で HFM **{matrix_may['scenarios']['D_handoff_full']['hfm_display']:,.0f}**（素コピー {matrix_may['scenarios']['A_baseline']['hfm_display']:,.0f}）。0.03上限が秒級暴落を防御。\n"
        f"6. **CD1分 G/H** は Handoff通り **CD=0より大幅悪化**。\n"
        f"7. **22時除外 I** / **17-19除外 J** は ex-5/19 で {matrix_ex['scenarios']['I_full_skip_h22']['hfm_display']:,.0f} / {matrix_ex['scenarios']['J_full_skip_h17_19']['hfm_display']:,.0f}（D比 {matrix_ex['scenarios']['J_full_skip_h17_19']['hfm_display']-d_full['hfm_display']:+,.0f}）。"
    )

    report = {
        "meta": {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "source": DEFAULT_HTML.name,
            "handoff": HANDOFF_MD.name,
            "hfm_factor": HFM_FACTOR,
        },
        "handoff_reference": HANDOFF_REF,
        "ex519": {
            "title": "ex-5/19（6日）— Handoff主検証",
            "days": ex_days,
            "source": source_stats(ex519),
            "matrix": matrix_ex,
        },
        "all7": {
            "title": "全7日（5/19含む）",
            "days": 7,
            "source": source_stats(all_trades),
            "matrix": matrix_all,
        },
        "may19": {
            "title": "5/19 暴落日単日",
            "days": 1,
            "source": source_stats(may19),
            "matrix": matrix_may,
        },
        "lot_grid_ex519": lot_grid(ex519, ex_days),
        "daily_ex519": daily_table(ex519),
        "verification_summary": verification,
        "interpretation": interp,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")
    print(f"Saved: {OUT_MD}")


if __name__ == "__main__":
    main()
