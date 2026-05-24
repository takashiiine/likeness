#!/usr/bin/env python3
"""Rank 1-minute flash spikes/crashes in 1-year XAUUSD M1 data."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
M1_PATH = ROOT / "Data" / "XAUUSD" / "dukascopy" / "XAUUSD_M1_merged.csv"
OUT_JSON = ROOT / "Docs" / "XAUUSD_1y_spike_ranking.json"
OUT_MD = ROOT / "Docs" / "XAUUSD_1y_spike_ranking.md"

# XM broker time = UTC + 3h (calibrated in prior sims)
TZ_OFFSET_HOURS = 3
TOP_N = 50


def load_bars(path: Path) -> list[dict]:
    bars = []
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            utc = datetime.strptime(row["datetime_utc"], "%Y-%m-%d %H:%M:%S")
            broker = utc + timedelta(hours=TZ_OFFSET_HOURS)
            o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
            bars.append(
                {
                    "utc": utc,
                    "broker": broker,
                    "open": o,
                    "high": h,
                    "low": l,
                    "close": c,
                    "drop_from_open": round(o - l, 3),
                    "rise_from_open": round(h - o, 3),
                    "body": round(c - o, 3),
                    "range": round(h - l, 3),
                }
            )
    return bars


def bar_to_event(bar: dict, kind: str) -> dict:
    if kind == "crash":
        move = bar["drop_from_open"]
        extreme = bar["low"]
    else:
        move = bar["rise_from_open"]
        extreme = bar["high"]
    return {
        "rank": 0,
        "kind": kind,
        "broker_time": bar["broker"].strftime("%Y-%m-%d %H:%M:%S"),
        "utc_time": bar["utc"].strftime("%Y-%m-%d %H:%M:%S"),
        "weekday": bar["broker"].strftime("%a"),
        "hour_broker": bar["broker"].hour,
        "move_usd": move,
        "open": bar["open"],
        "extreme": extreme,
        "close": bar["close"],
        "bar_range": bar["range"],
        "body_usd": bar["body"],
    }


def rank_events(bars: list[dict]) -> dict:
    crashes = [bar_to_event(b, "crash") for b in bars if b["drop_from_open"] > 0]
    spikes = [bar_to_event(b, "spike") for b in bars if b["rise_from_open"] > 0]

    crashes.sort(key=lambda x: x["move_usd"], reverse=True)
    spikes.sort(key=lambda x: x["move_usd"], reverse=True)

    for i, e in enumerate(crashes[:TOP_N], 1):
        e["rank"] = i
    for i, e in enumerate(spikes[:TOP_N], 1):
        e["rank"] = i

    # Combined by absolute 1-min move
    combined = []
    for b in bars:
        if b["drop_from_open"] >= b["rise_from_open"] and b["drop_from_open"] > 0:
            combined.append(bar_to_event(b, "crash"))
        elif b["rise_from_open"] > 0:
            combined.append(bar_to_event(b, "spike"))
    combined.sort(key=lambda x: x["move_usd"], reverse=True)
    for i, e in enumerate(combined[:TOP_N], 1):
        e["rank"] = i

    return {
        "top_crashes": crashes[:TOP_N],
        "top_spikes": spikes[:TOP_N],
        "top_combined": combined[:TOP_N],
    }


def hour_distribution(bars: list[dict], kind: str, threshold: float) -> list[dict]:
    by_h: dict[int, int] = {}
    for b in bars:
        move = b["drop_from_open"] if kind == "crash" else b["rise_from_open"]
        if move >= threshold:
            h = (b["utc"] + timedelta(hours=TZ_OFFSET_HOURS)).hour
            by_h[h] = by_h.get(h, 0) + 1
    return [{"hour_broker": h, "count": by_h[h]} for h in sorted(by_h)]


def render_md(report: dict) -> str:
    m = report["meta"]
    lines = [
        "# XAUUSD 過去1年 急騰・急落ランキング（1分足）",
        "",
        f"- 生成: {m['generated']}",
        f"- データ: {m['source']}",
        f"- 期間: {m['from_broker']} 〜 {m['to_broker']}（broker UTC+{TZ_OFFSET_HOURS}）",
        f"- 総バー数: {m['bars']:,}",
        f"- 急落定義: 1分足 open→low | 急騰定義: open→high",
        "",
        "## 急落 TOP50（1分最大下落）",
        "",
        "| # | 日時(broker) | 曜 | 下落USD | open | low | close | 足レンジ |",
        "|---:|---|:---:|---:|---:|---:|---:|---:|",
    ]
    for e in report["top_crashes"]:
        lines.append(
            f"| {e['rank']} | {e['broker_time']} | {e['weekday']} | **{e['move_usd']:.2f}** | "
            f"{e['open']:.2f} | {e['extreme']:.2f} | {e['close']:.2f} | {e['bar_range']:.2f} |"
        )

    lines += [
        "",
        "## 急騰 TOP50（1分最大上昇）",
        "",
        "| # | 日時(broker) | 曜 | 上昇USD | open | high | close | 足レンジ |",
        "|---:|---|:---:|---:|---:|---:|---:|---:|",
    ]
    for e in report["top_spikes"]:
        lines.append(
            f"| {e['rank']} | {e['broker_time']} | {e['weekday']} | **{e['move_usd']:.2f}** | "
            f"{e['open']:.2f} | {e['extreme']:.2f} | {e['close']:.2f} | {e['bar_range']:.2f} |"
        )

    lines += [
        "",
        "## 総合 TOP50（1分の最大変動）",
        "",
        "| # | 種別 | 日時(broker) | 変動USD | open | 極値 | close |",
        "|---:|:---:|---|---:|---:|---:|---:|",
    ]
    for e in report["top_combined"]:
        label = "急落" if e["kind"] == "crash" else "急騰"
        lines.append(
            f"| {e['rank']} | {label} | {e['broker_time']} | **{e['move_usd']:.2f}** | "
            f"{e['open']:.2f} | {e['extreme']:.2f} | {e['close']:.2f} |"
        )

    th = report["thresholds"]
    lines += [
        "",
        "## 時間帯別（broker時刻）",
        "",
        f"基準: 急落 {th['crash']} USD以上 / 急騰 {th['spike']} USD以上（5/19級=12.9 USD）",
        "",
        "### 急落が多い時間帯",
        "",
        "| 時 | 件数 |",
        "|---:|---:|",
    ]
    for r in report["hourly_crashes"]:
        lines.append(f"| {r['hour_broker']:02d} | {r['count']} |")

    lines += [
        "",
        "### 急騰が多い時間帯",
        "",
        "| 時 | 件数 |",
        "|---:|---:|",
    ]
    for r in report["hourly_spikes"]:
        lines.append(f"| {r['hour_broker']:02d} | {r['count']} |")

    lines += ["", "## メモ", "", report["note"], ""]
    return "\n".join(lines)


def main() -> None:
    bars = load_bars(M1_PATH)
    ranked = rank_events(bars)

    # 5/19 reference ~25.8 USD drop; use half as "crash-like" threshold
    crash_th = 12.9
    spike_th = 12.9

    report = {
        "meta": {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "source": str(M1_PATH.relative_to(ROOT)),
            "from_broker": bars[0]["broker"].strftime("%Y-%m-%d %H:%M"),
            "to_broker": bars[-1]["broker"].strftime("%Y-%m-%d %H:%M"),
            "bars": len(bars),
            "tz_offset_hours": TZ_OFFSET_HOURS,
        },
        "thresholds": {"crash": crash_th, "spike": spike_th},
        **ranked,
        "hourly_crashes": hour_distribution(bars, "crash", crash_th),
        "hourly_spikes": hour_distribution(bars, "spike", spike_th),
        "note": (
            "Dukascopy XAU/USD BID M1。broker時刻=UTC+3（XM想定）。"
            "1分足のopenから極値までの距離。ティック級の秒殺は1分足では過小評価される。"
        ),
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")

    print(f"Saved: {OUT_MD}")
    print(f"Crashes #1: {ranked['top_crashes'][0]['broker_time']}  -{ranked['top_crashes'][0]['move_usd']:.2f} USD")
    print(f"Spikes  #1: {ranked['top_spikes'][0]['broker_time']}  +{ranked['top_spikes'][0]['move_usd']:.2f} USD")


if __name__ == "__main__":
    main()
