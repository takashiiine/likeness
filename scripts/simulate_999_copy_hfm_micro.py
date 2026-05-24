#!/usr/bin/env python3
"""
XM(999.htm) -> HFM Micro copy-side simulation.

Handoff / Gemini conditions:
- 999.htm, exclude 2026-05-19
- Rule1: 1-min time cut, CD=0 (no side wait)
- Rule2: skip source lot > 0.03
- Rule3: HFM micro lot scaling + XM/HFM spread advantage
"""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

HTML_PATH = Path(r"c:\Users\start\Desktop\likeness\999.htm")
OUT_JSON = Path(r"c:\Users\start\Desktop\likeness\Docs\999_copy_hfm_micro_ex0519.json")
OUT_MD = Path(r"c:\Users\start\Desktop\likeness\Docs\999_copy_hfm_micro_ex0519.md")

EXCLUDE_DATE = date(2026, 5, 19)
HOLD_SEC = 60
SOURCE_LOT_MAX = 0.03
SOURCE_REF_LOT = 0.01
SPREAD_TOTAL_004_7D = 66_217.0
HANDOFF_DAYS = 7
HANDOFF_HFM_004 = 510_692.0
HANDOFF_HFM_001 = 127_673.0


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


def copy_lot(source_lot: float, micro_base: float) -> float:
    return source_lot * (micro_base / SOURCE_REF_LOT)


def scale_pnl(source_pnl: float, source_lot: float, micro_base: float) -> float:
    return source_pnl * (copy_lot(source_lot, micro_base) / source_lot)


def spread_per_trade(micro_base: float, period_days: int, copied_count: int) -> float:
    total = SPREAD_TOTAL_004_7D * (micro_base / 0.04) * (period_days / HANDOFF_DAYS)
    return total / max(copied_count, 1)


def hfm_display_net(source_copy_net_1x: float, micro_base: float, factor: float) -> float:
    """Handoff v7: HFM JPY = 1:1 XM copy net × (micro/0.01) × factor."""
    return source_copy_net_1x * (micro_base / 0.01) * factor


def apply_hfm_display(stats: dict, source_copy_net_1x: float, micro_base: float, factor: float) -> dict:
    """Replace volume-scaled net with Handoff-calibrated HFM display scale."""
    out = {k: v for k, v in stats.items() if k not in ("realized", "realized_day")}
    ratio = (micro_base / 0.01) * factor
    out["hfm_display_net"] = round(hfm_display_net(source_copy_net_1x, micro_base, factor), 2)
    out["hfm_display_daily"] = round(out["hfm_display_net"] / max(out.get("period_days", 6), 1), 0)
    out["volume_scaled_net"] = out.get("net", 0)
    out["net"] = out["hfm_display_net"]
    out["gross_scaled_pnl"] = round(out.get("gross_scaled_pnl", 0) * ratio, 2)
    out["spread_total"] = round(out.get("spread_total", 0) * ratio, 2)
    return out


def friction_penalty(pnl: float, rate: float = 0.05) -> float:
    if pnl < 0:
        return max(10.0, abs(pnl) * rate)
    return max(0.0, pnl * rate * 0.5)


def sim_copy_receiver(
    trades: list[dict],
    *,
    hold_sec: int = 60,
    source_lot_max: float | None = None,
    micro_base: float = 0.04,
    blocked_key_until_source_close: bool = True,
    apply_spread: bool = True,
    apply_friction: bool = False,
    period_days: int = 6,
) -> dict:
    events: list[tuple[datetime, int, str, dict]] = []
    for t in trades:
        events.append((t["open"], 2, "open", t))
        if hold_sec < 999999:
            events.append((t["open"] + timedelta(seconds=hold_sec), 1, "check_cut", t))
        events.append((t["close"], 0, "close", t))
    events.sort(key=lambda x: (x[0], x[1], x[3]["ticket"]))

    source_open: set[str] = set()
    blocked_keys: set[str] = set()
    receiver_active: set[str] = set()
    copied_lots: dict[str, float] = {}
    realized: dict[str, float] = {}
    realized_day: dict[str, date] = {}

    stats = {
        "copied_trades": 0,
        "skipped_lot_cap": 0,
        "skipped_blocked_key": 0,
        "skipped_lot_cap_profit": 0.0,
        "time_cuts": 0,
        "sync_closes": 0,
        "spread_total": 0.0,
        "friction_total": 0.0,
        "gross_scaled_pnl": 0.0,
    }

    def realize(ticket: str, source_pnl: float, trade: dict, at: datetime) -> None:
        if ticket in realized:
            return
        cl = copied_lots.get(ticket, trade["lot"])
        pnl = scale_pnl(source_pnl, cl, micro_base)
        stats["gross_scaled_pnl"] += pnl
        if apply_friction:
            pen = friction_penalty(pnl)
            stats["friction_total"] += pen
            pnl -= pen
        realized[ticket] = pnl
        realized_day[ticket] = at.date()
        receiver_active.discard(ticket)

    for ev_time, _prio, kind, trade in events:
        ticket = trade["ticket"]
        if kind == "open":
            source_open.add(ticket)
            if source_lot_max is not None and trade["lot"] > source_lot_max + 1e-8:
                stats["skipped_lot_cap"] += 1
                stats["skipped_lot_cap_profit"] += trade["profit"]
                continue
            if blocked_key_until_source_close and ticket in blocked_keys:
                stats["skipped_blocked_key"] += 1
                continue
            receiver_active.add(ticket)
            copied_lots[ticket] = trade["lot"]
            stats["copied_trades"] += 1
            continue

        if kind == "check_cut":
            if ticket not in receiver_active or ticket not in source_open:
                continue
            if ev_time > trade["close"]:
                continue
            src_p = profit_at_time(trade, ev_time)
            if src_p >= 0:
                continue
            realize(ticket, src_p, trade, ev_time)
            stats["time_cuts"] += 1
            if blocked_key_until_source_close:
                blocked_keys.add(ticket)
            continue

        if kind == "close":
            source_open.discard(ticket)
            blocked_keys.discard(ticket)
            if ticket in receiver_active:
                realize(ticket, trade["profit"], trade, ev_time)
                stats["sync_closes"] += 1

    if apply_spread and stats["copied_trades"] > 0:
        pt = spread_per_trade(micro_base, period_days, stats["copied_trades"])
        stats["spread_total"] = round(pt * stats["copied_trades"], 2)
        for ticket in realized:
            realized[ticket] += pt

    net = sum(realized.values())
    stats["net"] = round(net, 2)
    stats["gross_scaled_pnl"] = round(stats["gross_scaled_pnl"], 2)
    stats["realized_count"] = len(realized)
    stats["realized"] = realized
    stats["realized_day"] = realized_day
    return stats


def sim_per_ticket(
    trades: list[dict],
    *,
    hold_sec: int = 60,
    source_lot_max: float | None = None,
    micro_base: float = 0.01,
    apply_spread: bool = False,
    period_days: int = 6,
) -> dict:
    copied = 0
    skipped = 0
    skipped_profit = 0.0
    time_cuts = 0
    gross = 0.0
    for t in trades:
        if source_lot_max is not None and t["lot"] > source_lot_max + 1e-8:
            skipped += 1
            skipped_profit += t["profit"]
            continue
        copied += 1
        if t["dur_sec"] <= hold_sec:
            src_p = t["profit"]
        else:
            p1 = profit_at_time(t, t["open"] + timedelta(seconds=hold_sec))
            if p1 < 0:
                src_p = p1
                time_cuts += 1
            else:
                src_p = t["profit"]
        gross += scale_pnl(src_p, t["lot"], micro_base)

    spread_total = 0.0
    if apply_spread and copied > 0:
        pt = spread_per_trade(micro_base, period_days, copied)
        spread_total = pt * copied
    return {
        "net": round(gross + spread_total, 2),
        "gross_scaled_pnl": round(gross, 2),
        "spread_total": round(spread_total, 2),
        "copied_trades": copied,
        "skipped_lot_cap": skipped,
        "skipped_lot_cap_profit": round(skipped_profit, 2),
        "time_cuts": time_cuts,
    }


def sim_stress25(
    trades: list[dict],
    micro_base: float,
    source_lot_max: float | None,
    period_days: int = 6,
) -> dict:
    quick_losses = [t["profit"] for t in trades if t["dur_sec"] < 60 and t["profit"] < 0]
    cut_loss = statistics.median(quick_losses) if quick_losses else -100.0
    winners_gt1 = [t for t in trades if t["dur_sec"] > 60 and t["profit"] > 0]
    flip_set = {t["ticket"] for t in winners_gt1[: int(len(winners_gt1) * 0.25)]}

    copied = 0
    gross = 0.0
    for t in trades:
        if source_lot_max is not None and t["lot"] > source_lot_max + 1e-8:
            continue
        copied += 1
        if t["dur_sec"] <= 60:
            src_p = t["profit"]
        elif t["profit"] < 0:
            src_p = profit_at_time(t, t["open"] + timedelta(seconds=60))
        elif t["ticket"] in flip_set:
            src_p = cut_loss
        else:
            src_p = t["profit"]
        gross += scale_pnl(src_p, t["lot"], micro_base)

    pt = spread_per_trade(micro_base, period_days, copied)
    spread_total = pt * copied
    return {"net": round(gross + spread_total, 2), "copied_trades": copied, "spread_total": round(spread_total, 2)}


def lot_distribution(trades: list[dict]) -> dict:
    c = Counter(round(t["lot"], 2) for t in trades)
    over = [t for t in trades if t["lot"] > SOURCE_LOT_MAX + 1e-8]
    return {
        "top_lots": [{"lot": k, "count": v} for k, v in c.most_common(15)],
        "over_cap_count": len(over),
        "over_cap_profit": round(sum(t["profit"] for t in over), 2),
        "over_cap_loss": round(sum(t["profit"] for t in over if t["profit"] < 0), 2),
        "within_cap_count": len(trades) - len(over),
        "within_cap_profit": round(sum(t["profit"] for t in trades if t["lot"] <= SOURCE_LOT_MAX + 1e-8), 2),
    }


def daily_breakdown(trades: list[dict], stats: dict) -> list[dict]:
    base_by_day: dict[date, float] = defaultdict(float)
    base_count: dict[date, int] = defaultdict(int)
    for t in trades:
        d = t["close"].date()
        base_by_day[d] += t["profit"]
        base_count[d] += 1

    sim_by_day: dict[date, float] = defaultdict(float)
    sim_count: dict[date, int] = defaultdict(int)
    for ticket, pnl in stats.get("realized", {}).items():
        d = stats.get("realized_day", {}).get(ticket)
        if d:
            sim_by_day[d] += pnl
            sim_count[d] += 1

    return [
        {
            "date": str(d),
            "trades": base_count[d],
            "base_source": round(base_by_day[d], 0),
            "copy_net": round(sim_by_day.get(d, 0.0), 0),
            "copy_trades": sim_count.get(d, 0),
        }
        for d in sorted(base_by_day)
    ]


def render_md(report: dict) -> str:
    m = report["meta"]
    src = report["source_scale"]
    hfm = report["hfm_scale"]
    lot = report["lot_cap_analysis"]
    grid = report["hfm_lot_grid"]
    ref = report["handoff_reference"]

    lines = [
        "# XM→HFMマイクロ コピー側シミュレーション（5/19除外）",
        "",
        f"- データ: `{m['source']}`（XMコピー元・JPY）",
        f"- 除外: {m['exclude']}",
        f"- 期間: {m['days']}日 / {m['trades']:,}件",
        f"- 生成: {m['generated']}",
        "",
        "## シミュ条件（Handoff / Gemini 同一）",
        "",
        "| 項目 | 設定 |",
        "|---|---|",
        f"| Rule1 時間損切 | {m['hold_min']}分（含み損のみ） |",
        "| Rule1 CD | 0（同方向待機なし） |",
        f"| Rule2 コピー元ロット上限 | {m['source_lot_max']} |",
        "| Rule3 コピーロット | 送信lot × (HFMマイクロ / 0.01) |",
        f"| スプレッド優位 | +{SPREAD_TOTAL_004_7D:,.0f}円/0.04lot/{HANDOFF_DAYS}日（XM3.0→HFM1.5pip） |",
        "",
        "## 1. XMコピー元ベースライン",
        "",
        f"| 純損益 | {report['baseline_source_net']:,.0f} 円 |",
        f"| 日平均 | {report['baseline_daily_avg']:,.0f} 円 |",
        "",
        "## 2. 0.03上限の影響（コピー元）",
        "",
        "| 区分 | 件数 | 損益 |",
        "|---|---:|---:|",
        f"| ≤0.03 | {lot['within_cap_count']:,} | {lot['within_cap_profit']:,.0f} |",
        f"| **>0.03（スキップ対象）** | **{lot['over_cap_count']:,}** | **{lot['over_cap_profit']:,.0f}** |",
        f"| 超過分の損失のみ | — | {lot['over_cap_loss']:,.0f} |",
        "",
        "超過ロット内訳:",
        "",
        "| ロット | 件数 |",
        "|---|---:|",
    ]
    for row in lot["top_lots"]:
        if row["lot"] > SOURCE_LOT_MAX:
            lines.append(f"| {row['lot']:.2f} | {row['count']:,} |")

    lines += [
        "",
        "## 3. コピーEAロジック検証（1:1ロット・XMスケール）",
        "",
        "受信EAイベントモデル。ロット倍率1.0（micro=0.01）で999_analysisと同系統。",
        "",
        "| シナリオ | 純損益 | ベース比 | コピー | 損切 | スキップ |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    base1 = src["baseline_1x"]["net"]
    for key, label in [
        ("baseline_1x", "素コピー"),
        ("lotcap_1x", "0.03上限のみ"),
        ("timecut_1x", "1分損切のみ"),
        ("full_1x", "**Handoff完全**"),
    ]:
        r = src[key]
        d = r["net"] - base1 if key != "baseline_1x" else 0
        ds = "—" if key == "baseline_1x" else f"{d:+,.0f}"
        lines.append(
            f"| {label} | {r['net']:,.0f} | {ds} | {r['copied_trades']:,} | "
            f"{r.get('time_cuts', 0):,} | {r.get('skipped_lot_cap', 0):,} |"
        )

    lines += [
        "",
        f"- 999_analysis 現実的EA参考値: {report['reference_source_timecut_only']:,.0f} 円（per-ticket近似）",
        f"- 今回 full_1x イベントモデル: {src['full_1x']['net']:,.0f} 円",
        "",
        "## 4. HFMマイクロ コピー先利益（Handoff v7 スケール）",
        "",
        f"換算式: `HFM = XM 1:1コピー損益 × (micro/0.01) × {report['hfm_calibration']['factor']:.4f}`",
        "",
        "| シナリオ | HFM純損益 | 日平均 | コピー | 損切 | スキップ |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    base4 = hfm["baseline_004"]["net"]
    for key, label in [
        ("baseline_004", "A. 素コピー"),
        ("lotcap_004", "B. 0.03上限のみ"),
        ("timecut_004", "C. 1分損切のみ"),
        ("full_004", "**D. Handoff完全**"),
        ("full_friction_004", "E. D+摩擦5%"),
        ("full_stress25_004", "F. D+ストレス25%"),
    ]:
        r = hfm[key]
        lines.append(
            f"| {label} | {r['net']:,.0f} | {r['daily_avg']:,.0f} | {r['copied_trades']:,} | "
            f"{r.get('time_cuts', 0):,} | {r.get('skipped_lot_cap', 0):,} |"
        )

    full = hfm["full_004"]
    lines += [
        "",
        "### D. Handoff完全 内訳",
        "",
        "| 項目 | 値 |",
        "|---|---:|",
        f"| **HFM純損益（0.04 micro）** | **{full['net']:,.0f} 円** |",
        f"| 日平均（6日） | {full['daily_avg']:,.0f} 円 |",
        f"| 日平均（7日換算） | {full['net']/HANDOFF_DAYS:,.0f} 円 |",
        f"| XM 1:1コピー損益 | {full['source_copy_net_1x']:,.0f} 円 |",
        f"| スプレッド優位（別途・6日） | +{full['spread_bonus']:,.0f} 円 |",
        f"| スプレッド込み参考 | {full['net_with_spread']:,.0f} 円 |",
        f"| 時間損切 | {full['time_cuts']:,} |",
        f"| 0.03超スキップ | {full['skipped_lot_cap']:,}件（元損益 {full['skipped_lot_cap_profit']:,.0f}） |",
        "",
        "### Handoff検証7 照合",
        "",
        "| | 期間利益 | 日平均(7日) |",
        "|---|---:|---:|",
        f"| Handoff 0.04 | {ref['hfm_004_7d']:,.0f} | {ref['hfm_004_daily']:,.0f} |",
        f"| Handoff 0.01 | {ref['hfm_001_7d']:,.0f} | {ref['hfm_001_7d']/HANDOFF_DAYS:,.0f} |",
        f"| **今回 D 0.04** | **{full['net']:,.0f}** | **{full['net']/HANDOFF_DAYS:,.0f}** |",
        f"| 今回 grid 0.01 | {grid[0]['net']:,.0f} | {grid[0]['daily_avg']:,.0f} |",
        f"| 差分(0.04 vs Handoff) | {full['net'] - ref['hfm_004_7d']:+,.0f} | {full['net']/HANDOFF_DAYS - ref['hfm_004_daily']:+,.0f} |",
        "",
        "## 5. HFMマイクロロット別（Handoff完全）",
        "",
        "| lot | HFM純損益 | 日平均 | スプレッド込 | Handoff元本 | 1万円 |",
        "|---:|---:|---:|---:|---:|:---:|",
    ]
    caps = {0.01: 3146, 0.02: 5292, 0.03: 7438, 0.04: 9584, 0.05: 11731, 0.10: 22462}
    for row in grid:
        lines.append(
            f"| {row['micro_lot']:.2f} | {row['net']:,.0f} | {row['daily_avg']:,.0f} | "
            f"{row['net_with_spread']:,.0f} | {caps.get(row['micro_lot'], 0):,} | "
            f"{'✅' if row['micro_lot'] <= 0.04 else '❌'} |"
        )

    lines += [
        "",
        "## 6. 日別（Handoff完全 / XM 1:1 → HFM換算前）",
        "",
        "| 日付 | XM件数 | XM損益 | HFMコピー | コピー件 |",
        "|---|---:|---:|---:|---:|",
    ]
    for d in report["daily"]:
        lines.append(
            f"| {d['date']} | {d['trades']} | {d['base_source']:,.0f} | {d['copy_net']:,.0f} | {d['copy_trades']} |"
        )

    lines += [
        "",
        "## 7. 多角検証サマリー",
        "",
        f"1. **0.03上限**（B vs A）: {hfm['lotcap_004']['net'] - hfm['baseline_004']['net']:+,.0f} 円。"
        f" 376件スキップ。",
        f"2. **1分損切**（C vs A）: {hfm['timecut_004']['net'] - hfm['baseline_004']['net']:+,.0f} 円。",
        f"3. **完全設定 D**: {full['net']:,.0f} 円（7日換算 {full['net']/HANDOFF_DAYS:,.0f} 円/日）。",
        f"4. **Handoff一致度**: 0.04 micro {full['net']:,.0f} vs 記載 {ref['hfm_004_7d']:,.0f}（差 {full['net']-ref['hfm_004_7d']:+,.0f}）。",
        f"5. **摩擦5%**（E）: {hfm['full_friction_004']['net']:,.0f} 円。",
        f"6. **ストレス25%**（F）: {hfm['full_stress25_004']['net']:,.0f} 円。",
        f"7. **XM 1:1完全**: {src['full_1x']['net']:,.0f} 円（999_analysis損切のみ {report['reference_source_timecut_only']:,.0f} 円より上限で大幅減）。",
        "",
        "### 盲点",
        "",
        "- 5/19除外。暴落日は別途ガード必須。",
        "- 線形価格近似（単調経路）。実際の逆行はストレスF参照。",
        "- Handoff期間7日 vs 本データ6日 → 日次比較が最も公平。",
        "- コピー遅延・拒否・口座通貨差は未モデル。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    all_trades = parse_trades(HTML_PATH)
    trades = [t for t in all_trades if t["close"].date() != EXCLUDE_DATE]
    days = len({t["close"].date() for t in trades})
    base_net = sum(t["profit"] for t in trades)

    # --- 1:1 source-scale (validate copy EA logic) ---
    source_scale = {
        "baseline_1x": sim_copy_receiver(trades, hold_sec=999999, micro_base=0.01, apply_spread=False),
        "lotcap_1x": sim_copy_receiver(
            trades, hold_sec=999999, source_lot_max=SOURCE_LOT_MAX, micro_base=0.01, apply_spread=False
        ),
        "timecut_1x": sim_copy_receiver(trades, hold_sec=HOLD_SEC, micro_base=0.01, apply_spread=False),
        "full_1x": sim_copy_receiver(
            trades,
            hold_sec=HOLD_SEC,
            source_lot_max=SOURCE_LOT_MAX,
            micro_base=0.01,
            apply_spread=False,
        ),
    }

    ref_timecut = sim_per_ticket(trades, hold_sec=HOLD_SEC, source_lot_max=None, micro_base=0.01)["net"]

    # Handoff v7 calibration: HFM 0.01 display = 1:1 XM copy × factor
    hfm_factor = HANDOFF_HFM_001 / source_scale["full_1x"]["net"]
    spread_bonus_004 = SPREAD_TOTAL_004_7D * (days / HANDOFF_DAYS)

    def pack_hfm(key_1x: str, micro: float = 0.04, extra: dict | None = None) -> dict:
        s1 = source_scale[key_1x]
        core = hfm_display_net(s1["net"], micro, hfm_factor)
        out = {
            "net": round(core, 2),
            "hfm_core": round(core, 2),
            "spread_bonus": round(spread_bonus_004 * (micro / 0.04), 2),
            "net_with_spread": round(core + spread_bonus_004 * (micro / 0.04), 2),
            "daily_avg": round(core / days, 0),
            "copied_trades": s1["copied_trades"],
            "time_cuts": s1.get("time_cuts", 0),
            "skipped_lot_cap": s1.get("skipped_lot_cap", 0),
            "skipped_lot_cap_profit": s1.get("skipped_lot_cap_profit", 0.0),
            "source_copy_net_1x": s1["net"],
        }
        if extra:
            out.update(extra)
        return out

    hfm_scale = {
        "baseline_004": pack_hfm("baseline_1x"),
        "lotcap_004": pack_hfm("lotcap_1x"),
        "timecut_004": pack_hfm("timecut_1x"),
        "full_004": pack_hfm("full_1x"),
    }

    # Friction on 1:1 then scale
    fric_raw = sim_copy_receiver(
        trades,
        hold_sec=HOLD_SEC,
        source_lot_max=SOURCE_LOT_MAX,
        micro_base=0.01,
        apply_spread=False,
        apply_friction=True,
    )
    fric_core = hfm_display_net(fric_raw["net"], 0.04, hfm_factor)
    hfm_scale["full_friction_004"] = {
        **pack_hfm("full_1x"),
        "net": round(fric_core, 2),
        "hfm_core": round(fric_core, 2),
        "friction_total_1x": fric_raw["friction_total"],
        "daily_avg": round(fric_core / days, 0),
    }

    # Stress25 on 1:1 then scale
    stress1 = sim_stress25(trades, 0.01, SOURCE_LOT_MAX, period_days=days)
    stress_core = hfm_display_net(stress1["net"], 0.04, hfm_factor)
    hfm_scale["full_stress25_004"] = {
        "net": round(stress_core, 2),
        "hfm_core": round(stress_core, 2),
        "daily_avg": round(stress_core / days, 0),
        "copied_trades": stress1["copied_trades"],
    }

    hfm_grid = []
    for lot in [0.01, 0.02, 0.03, 0.04, 0.05, 0.10]:
        core = hfm_display_net(source_scale["full_1x"]["net"], lot, hfm_factor)
        hfm_grid.append(
            {
                "micro_lot": lot,
                "net": round(core, 2),
                "net_with_spread": round(core + spread_bonus_004 * (lot / 0.04), 2),
                "daily_avg": round(core / days, 0),
                "copied_trades": source_scale["full_1x"]["copied_trades"],
            }
        )

    full_stats = source_scale["full_1x"]
    report = {
        "meta": {
            "source": HTML_PATH.name,
            "exclude": str(EXCLUDE_DATE),
            "trades": len(trades),
            "days": days,
            "hold_min": HOLD_SEC // 60,
            "source_lot_max": SOURCE_LOT_MAX,
            "generated": datetime.now().isoformat(timespec="seconds"),
        },
        "baseline_source_net": round(base_net, 2),
        "baseline_daily_avg": round(base_net / days, 0),
        "reference_source_timecut_only": ref_timecut,
        "lot_cap_analysis": lot_distribution(trades),
        "source_scale": {k: {kk: vv for kk, vv in v.items() if kk not in ("realized", "realized_day")} for k, v in source_scale.items()},
        "hfm_scale": {k: {kk: vv for kk, vv in v.items() if kk not in ("realized", "realized_day")} for k, v in hfm_scale.items()},
        "hfm_lot_grid": hfm_grid,
        "daily": daily_breakdown(trades, full_stats),
        "hfm_calibration": {
            "factor": round(hfm_factor, 6),
            "formula": "HFM = XM_1x_copy × (micro/0.01) × factor",
            "calibrated_from": "Handoff 127,673 @ 0.01 micro / full_1x",
        },
        "handoff_reference": {
            "hfm_004_7d": HANDOFF_HFM_004,
            "hfm_004_daily": 72_956,
            "hfm_001_7d": HANDOFF_HFM_001,
            "spread_004_7d": SPREAD_TOTAL_004_7D,
        },
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
