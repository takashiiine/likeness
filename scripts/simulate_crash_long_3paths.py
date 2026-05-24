#!/usr/bin/env python3
"""
Flash-crash long: 3 post-crash price paths simulation.

Setup: BUY 0.03 lot opened before crash (5/19-style).
Compare source hold vs receiver Handoff (1-min loss cut, CD=0, 0.03 cap on NEW tickets).
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
M1_PATH = ROOT / "Data" / "XAUUSD" / "dukascopy" / "XAUUSD_M1_merged.csv"
OUT_JSON = ROOT / "Docs" / "999_crash_long_3paths.json"
OUT_MD = ROOT / "Docs" / "999_crash_long_3paths.md"

TZ_OFFSET = 3
SOURCE_LOT = 0.03
HOLD_SEC = 60
JPY_PER_POINT_001 = 104.5  # calibrated from 999.htm
HFM_FACTOR = 0.14105
MICRO = 0.04


def jpy_pnl(move_usd: float, lot: float = SOURCE_LOT) -> float:
    return move_usd * (lot / 0.01) * JPY_PER_POINT_001


def hfm_display(xm_1x: float) -> float:
    return xm_1x * (MICRO / 0.01) * HFM_FACTOR


def load_m1_series(start: datetime, minutes: int) -> list[tuple[datetime, float]]:
    """Return (broker_time, close) per minute from M1 CSV."""
    end = start + timedelta(minutes=minutes)
    out = []
    with M1_PATH.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            utc = datetime.strptime(row["datetime_utc"], "%Y-%m-%d %H:%M:%S")
            br = utc + timedelta(hours=TZ_OFFSET)
            if br < start or br > end:
                continue
            out.append((br, float(row["close"])))
    return sorted(out, key=lambda x: x[0])


def build_pattern_v_recovery() -> dict:
    """5/19 actual M1: entry 16:29, crash 16:31, partial V by 16:37."""
    start = datetime(2026, 5, 19, 16, 29, 0)
    series = load_m1_series(start, 20)
    entry_px = 4491.84  # 16:29 close from inspection
    path = [{"t_min": 0, "price": entry_px, "label": "entry"}]
    for br, px in series:
        t_min = (br - start).total_seconds() / 60.0
        path.append({"t_min": round(t_min, 2), "price": px, "label": br.strftime("%H:%M")})
    return {
        "id": "A_v_recovery",
        "name": "V字回復（5/19実足ベース）",
        "entry_time": "16:29",
        "entry_price": entry_px,
        "crash_low": min(p["price"] for p in path),
        "path": path,
    }


def build_pattern_continued_drop() -> dict:
    """Synthetic: same crash as 5/19 then further -20 USD over 10 min."""
    entry_px = 4491.84
    crash_low = 4464.61  # 5/19 16:31 low
    path = [{"t_min": 0, "price": entry_px, "label": "entry"}]
    # 0-2 min crash
    path.append({"t_min": 1, "price": 4475.0, "label": "falling"})
    path.append({"t_min": 2, "price": crash_low, "label": "crash_low"})
    # continued drop
    for i, px in enumerate([4458, 4452, 4448, 4445, 4443, 4440, 4438, 4435], start=3):
        path.append({"t_min": i, "price": float(px), "label": "continued_drop"})
    for i in range(11, 21):
        path.append({"t_min": i, "price": 4435.0, "label": "low_flat"})
    return {
        "id": "B_continued_drop",
        "name": "続落（クラッシュ後さらに下落）",
        "entry_time": "16:29",
        "entry_price": entry_px,
        "crash_low": 4435.0,
        "path": path,
    }


def build_pattern_sideways() -> dict:
    """Synthetic: crash then range 4466-4478 for 20 min."""
    entry_px = 4491.84
    crash_low = 4464.61
    path = [{"t_min": 0, "price": entry_px, "label": "entry"}]
    path.append({"t_min": 1, "price": 4475.0, "label": "falling"})
    path.append({"t_min": 2, "price": crash_low, "label": "crash_low"})
    chop = [4470, 4474, 4468, 4476, 4472, 4466, 4475, 4470, 4473, 4469, 4471, 4474, 4468, 4472, 4470, 4473, 4471, 4472]
    for i, px in enumerate(chop, start=3):
        path.append({"t_min": i, "price": float(px), "label": "chop"})
    return {
        "id": "C_sideways",
        "name": "横這い（底値圏で揉み合い）",
        "entry_time": "16:29",
        "entry_price": entry_px,
        "crash_low": crash_low,
        "path": path,
    }


def price_at(path: list[dict], t_min: float) -> float:
    best = path[0]["price"]
    for p in path:
        if p["t_min"] <= t_min:
            best = p["price"]
        else:
            break
    return best


def simulate_long(path_data: dict, hold_minutes: float = 20.0) -> dict:
    entry = path_data["entry_price"]
    path = path_data["path"]

    def pnl_at(t_min: float) -> float:
        return jpy_pnl(price_at(path, t_min) - entry)

    # --- Source: hold until hold_minutes ---
    source_final = pnl_at(hold_minutes)

    # --- Receiver: 1-min loss cut (Handoff) ---
    pnl_1m = pnl_at(1.0)
    if pnl_1m < 0:
        recv_cut_1m = pnl_1m
        recv_active = False
        cut_at = 1.0
    else:
        recv_cut_1m = None
        recv_active = True
        cut_at = None

    # If not cut at 1m, check each minute after for loss cut
    recv_final_cut = recv_cut_1m
    if recv_active:
        for m in range(2, int(hold_minutes) + 1):
            p = pnl_at(float(m))
            if p < 0:
                recv_final_cut = p
                cut_at = float(m)
                recv_active = False
                break
        if recv_active:
            recv_final_cut = pnl_at(hold_minutes)

    # --- Receiver: no cut, hold with source ---
    recv_hold = pnl_at(hold_minutes)

    # --- Nanpin extension: source opens 0.05 at t=2min (SKIP), 0.03 new at t=5min (COPY) ---
    nanpin = []
    t_n05 = 2.0
    nanpin.append(
        {
            "t_min": t_n05,
            "source_lot": 0.05,
            "action": "skip (>0.03)",
            "pnl_if_copied": jpy_pnl(price_at(path, hold_minutes) - price_at(path, t_n05), 0.05),
            "receiver_pnl": 0.0,
        }
    )
    t_n03 = 5.0
    entry2 = price_at(path, t_n03)
    pnl_new = jpy_pnl(price_at(path, hold_minutes) - entry2, 0.03)
    p1_new = jpy_pnl(price_at(path, t_n03 + 1.0) - entry2, 0.03)
    recv_new = pnl_new if p1_new >= 0 else p1_new
    nanpin.append(
        {
            "t_min": t_n03,
            "source_lot": 0.03,
            "action": "copy (CD=0)",
            "pnl_if_held": pnl_new,
            "receiver_pnl": recv_new,
            "cut_at_1m": p1_new < 0,
        }
    )

    timeline = []
    for m in [0, 1, 2, 3, 5, 10, 15, 20]:
        if m > hold_minutes:
            continue
        timeline.append(
            {
                "t_min": m,
                "price": price_at(path, float(m)),
                "source_pnl": round(pnl_at(float(m)), 0),
                "receiver_if_cut_1m_only": round(pnl_1m, 0) if pnl_1m < 0 and m >= 1 else round(pnl_at(float(m)), 0) if m < 1 or pnl_1m >= 0 else round(pnl_1m, 0),
            }
        )

    return {
        "pattern": path_data["name"],
        "pattern_id": path_data["id"],
        "entry_price": entry,
        "crash_low": path_data["crash_low"],
        "drop_usd": round(entry - path_data["crash_low"], 2),
        "source_hold_20m_jpy": round(source_final, 0),
        "receiver_1m_cut_jpy": round(recv_cut_1m if recv_cut_1m is not None else recv_final_cut, 0),
        "receiver_cut_at_min": cut_at,
        "receiver_hold_20m_jpy": round(recv_hold, 0),
        "receiver_plus_nanpin_jpy": round((recv_cut_1m if recv_cut_1m is not None else recv_final_cut) + recv_new, 0),
        "hfm_1m_cut": round(hfm_display(recv_cut_1m if recv_cut_1m is not None else recv_final_cut), 0),
        "hfm_hold": round(hfm_display(recv_hold), 0),
        "hfm_source": round(hfm_display(source_final), 0),
        "nanpin_events": nanpin,
        "timeline": timeline,
    }


def render_md(report: dict) -> str:
    lines = [
        "# 急落時ロング — 急落後3パターンシミュ",
        "",
        f"- 生成: {report['meta']['generated']}",
        f"- 想定: **BUY {SOURCE_LOT} lot** @ 16:29（5/19直前）",
        f"- 受信ルール: 1分損切（含み損のみ）/ CD=0 / 新規>0.03スキップ",
        "",
        "## 3パターン概要",
        "",
        "| # | パターン | 下落USD | 元20分損益 | 受信1分損切 | 受信ホールド |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for r in report["results"]:
        lines.append(
            f"| {r['pattern_id'][0]} | {r['pattern']} | {r['drop_usd']:.1f} | "
            f"{r['source_hold_20m_jpy']:,.0f} | {r['receiver_1m_cut_jpy']:,.0f} | {r['receiver_hold_20m_jpy']:,.0f} |"
        )

    lines += [
        "",
        "## HFM 0.04 換算",
        "",
        "| パターン | 1分損切 | ホールド | 元ホールド |",
        "|---|---:|---:|---:|",
    ]
    for r in report["results"]:
        lines.append(
            f"| {r['pattern']} | {r['hfm_1m_cut']:,.0f} | {r['hfm_hold']:,.0f} | {r['hfm_source']:,.0f} |"
        )

    for r in report["results"]:
        lines += [
            "",
            f"### {r['pattern']}",
            "",
            f"- クラッシュ深さ: **-{r['drop_usd']:.1f} USD**（entry {r['entry_price']:.2f} → low {r['crash_low']:.2f}）",
            f"- 1分損切: **{r['receiver_1m_cut_jpy']:,.0f}円** @ {r['receiver_cut_at_min']}分",
            "",
            "| 経過分 | 価格 | 元含み損益 |",
            "|---:|---:|---:|",
        ]
        for t in r["timeline"]:
            lines.append(f"| {t['t_min']} | {t['price']:.2f} | {t['source_pnl']:,.0f} |")

        lines += [
            "",
            "**ナンピン追加（CD=0）:**",
            "",
            "| 分 | 元lot | 動作 | 受信損益 |",
            "|---:|---:|---|---:|",
        ]
        for n in r["nanpin_events"]:
            lines.append(
                f"| {n['t_min']} | {n['source_lot']:.2f} | {n['action']} | {n.get('receiver_pnl', 0):,.0f} |"
            )

    lines += ["", "## 解釈", "", report["interpretation"], ""]
    return "\n".join(lines)


def main() -> None:
    patterns = [
        build_pattern_v_recovery(),
        build_pattern_continued_drop(),
        build_pattern_sideways(),
    ]
    results = [simulate_long(p) for p in patterns]

    interp = (
        "**1. V字回復:** 1分損切で小損確定 → その後の回復利益は**同ticketでは取れない**。元がホールドなら最終はマシ。\n\n"
        "**2. 続落:** 1分損切が**最善**。ホールドは深く拡大。0.03上限は後の0.05ナンピンを防ぐ。\n\n"
        "**3. 横這い:** 1分損切で底付近損切 → 揉み合いで元は小幅回復するが受信先は不参加。\n\n"
        "共通: **CD=0でも損切したticket#1は再コピー不可**。新ticket(0.03以下)のみ即参加。0.05はスキップ。"
    )

    report = {
        "meta": {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "source_lot": SOURCE_LOT,
            "hold_minutes": 20,
            "rules": "1min loss cut, CD=0, skip source lot > 0.03",
        },
        "results": results,
        "interpretation": interp,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")
    print(f"Saved: {OUT_MD}")


if __name__ == "__main__":
    main()
