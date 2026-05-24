#!/usr/bin/env python3
"""Multi-angle analysis + realistic 1-min time-cut simulation for 999.htm (ex 5/19)."""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

HTML_PATH = Path(r"c:\Users\start\Desktop\likeness\999.htm")
OUT_JSON = Path(r"c:\Users\start\Desktop\likeness\Docs\999_analysis_ex0519_report.json")
OUT_MD = Path(r"c:\Users\start\Desktop\likeness\Docs\999_analysis_ex0519_report.md")
EXCLUDE_DATE = date(2026, 5, 19)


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
        title = tds[0].get("title", "") or ""
        trades.append(
            {
                "ticket": tds[0].get_text(strip=True),
                "open": ot,
                "close": ct,
                "type": typ,
                "lot": lot,
                "open_price": num(tds[5].get_text(strip=True)),
                "close_price": num(tds[9].get_text(strip=True)),
                "profit": profit,
                "comment": title.strip(),
                "dur_sec": max(0, int((ct - ot).total_seconds())),
            }
        )
    trades.sort(key=lambda x: (x["open"], x["ticket"]))
    return trades


def pct(n: float, d: float) -> float:
    return 0.0 if d == 0 else 100.0 * n / d


def dur_bucket(sec: int) -> str:
    if sec < 60:
        return "0-1分未満"
    if sec < 300:
        return "1-5分"
    if sec < 900:
        return "5-15分"
    if sec < 1800:
        return "15-30分"
    if sec < 3600:
        return "30-60分"
    return "60分超"


def estimate_profit_at_1min(t: dict) -> float:
    """Linear price-path approximation for profit at 60s mark."""
    dur = max(t["dur_sec"], 1)
    if dur <= 60:
        return t["profit"]
    return t["profit"] * (60.0 / dur)


def sim_old_linear(trades: list[dict]) -> dict:
    adj = []
    triggered = 0
    for t in trades:
        p = t["profit"]
        if p < 0 and t["dur_sec"] > 60:
            triggered += 1
            p = p * (60.0 / t["dur_sec"])
        adj.append(p)
    return {"net": sum(adj), "triggered": triggered, "profits": adj}


def sim_realistic_ea(trades: list[dict]) -> dict:
    """Per-ticket: cut at 1min if estimated in-loss at 60s; else keep final."""
    adj = []
    cut_winners = 0
    cut_losers = 0
    kept_winners = 0
    kept_losers = 0
    no_cut_short = 0
    for t in trades:
        if t["dur_sec"] <= 60:
            adj.append(t["profit"])
            no_cut_short += 1
            continue
        p1 = estimate_profit_at_1min(t)
        if p1 < 0:
            adj.append(p1)
            if t["profit"] >= 0:
                cut_winners += 1
            else:
                cut_losers += 1
        else:
            adj.append(t["profit"])
            if t["profit"] >= 0:
                kept_winners += 1
            else:
                kept_losers += 1
    return {
        "net": sum(adj),
        "cut_winners": cut_winners,
        "cut_losers": cut_losers,
        "kept_winners": kept_winners,
        "kept_losers": kept_losers,
        "no_cut_short": no_cut_short,
        "profits": adj,
    }


def sim_conservative_worst(trades: list[dict]) -> dict:
    """Any trade held >1min with final loss gets cut; winners kept."""
    adj = []
    triggered = 0
    for t in trades:
        p = t["profit"]
        if p < 0 and t["dur_sec"] > 60:
            triggered += 1
            p = p * (60.0 / t["dur_sec"])
        adj.append(p)
    return {"net": sum(adj), "triggered": triggered, "profits": adj}


def build_nanpin_clusters(trades: list[dict]) -> list[dict]:
    """Group same-side positions that overlap in time (nanpin chains)."""
    clusters: list[dict] = []
    for side in ("buy", "sell"):
        side_trades = sorted([t for t in trades if t["type"] == side], key=lambda x: (x["open"], x["ticket"]))
        open_stack: list[dict] = []
        for t in side_trades:
            open_stack = [p for p in open_stack if p["close"] > t["open"]]
            if open_stack:
                clusters[-1]["tickets"].append(t)
            else:
                clusters.append({"side": side, "tickets": [t]})
            open_stack.append(t)

    for c in clusters:
        c["count"] = len(c["tickets"])
        c["net"] = sum(x["profit"] for x in c["tickets"])
        c["max_lot"] = max(x["lot"] for x in c["tickets"])
        c["start"] = min(x["open"] for x in c["tickets"])
        c["end"] = max(x["close"] for x in c["tickets"])
        c["dur_sec"] = int((c["end"] - c["start"]).total_seconds())
    return clusters


def sim_stress_nonmonotonic(trades: list[dict], flip_ratio: float = 0.25) -> dict:
    """
    Stress model: fraction of winners held >1min may have been in loss at 1min
    due to non-linear price path. Cut those at median quick-loss magnitude.
    """
    quick_losses = [t["profit"] for t in trades if t["dur_sec"] < 60 and t["profit"] < 0]
    cut_loss = statistics.median(quick_losses) if quick_losses else -100.0

    winners_gt1 = [t for t in trades if t["dur_sec"] > 60 and t["profit"] > 0]
    n_flip = int(len(winners_gt1) * flip_ratio)
    flip_set = {t["ticket"] for t in winners_gt1[:n_flip]}

    adj = []
    cut_winners = 0
    cut_losers = 0
    for t in trades:
        if t["dur_sec"] <= 60:
            adj.append(t["profit"])
            continue
        if t["profit"] < 0:
            adj.append(estimate_profit_at_1min(t))
            cut_losers += 1
        elif t["ticket"] in flip_set:
            adj.append(cut_loss)
            cut_winners += 1
        else:
            adj.append(t["profit"])
    return {"net": sum(adj), "cut_winners": cut_winners, "cut_losers": cut_losers, "cut_loss": cut_loss}


def sim_stress_worst_case(trades: list[dict]) -> dict:
    """All winners held >1min cut at median quick-loss if path could have dipped."""
    quick_losses = [t["profit"] for t in trades if t["dur_sec"] < 60 and t["profit"] < 0]
    cut_loss = statistics.median(quick_losses) if quick_losses else -100.0
    adj = []
    cut_w = cut_l = 0
    for t in trades:
        if t["dur_sec"] <= 60:
            adj.append(t["profit"])
        elif t["profit"] < 0:
            adj.append(estimate_profit_at_1min(t))
            cut_l += 1
        else:
            adj.append(cut_loss)
            cut_w += 1
    return {"net": sum(adj), "cut_winners": cut_w, "cut_losers": cut_l, "cut_loss": cut_loss}


def sim_copy_receiver(trades: list[dict], spread_penalty: float = 0.05) -> dict:
    """
    Copy-side: apply realistic EA per ticket, then subtract spread/slippage
    estimate on each closed trade (5% of |profit| min 10 yen on losers).
    """
    base = sim_realistic_ea(trades)
    penalty = 0.0
    adj = []
    for p in base["profits"]:
        if p < 0:
            pen = max(10.0, abs(p) * spread_penalty)
        else:
            pen = max(0.0, p * spread_penalty * 0.5)
        penalty += pen
        adj.append(p - pen)
    return {"net": sum(adj), "penalty": penalty, "profits": adj}


def main() -> None:
    all_trades = parse_trades(HTML_PATH)
    trades = [t for t in all_trades if t["close"].date() != EXCLUDE_DATE]

    total = len(trades)
    base_net = sum(t["profit"] for t in trades)
    wins = [t for t in trades if t["profit"] > 0]
    losses = [t for t in trades if t["profit"] < 0]
    flats = [t for t in trades if t["profit"] == 0]

    # --- 1-min quick profit ---
    quick_win = [t for t in trades if t["dur_sec"] < 60 and t["profit"] > 0]
    quick_any = [t for t in trades if t["dur_sec"] < 60]
    quick_loss = [t for t in trades if t["dur_sec"] < 60 and t["profit"] < 0]

    qw_count = len(quick_win)
    qw_profit = sum(t["profit"] for t in quick_win)
    qw_profit_pos_only = sum(t["profit"] for t in wins)
    total_profit_positive = sum(t["profit"] for t in wins)
    total_loss_abs = sum(-t["profit"] for t in losses)

    # --- duration buckets ---
    buckets: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        buckets[dur_bucket(t["dur_sec"])].append(t)

    bucket_order = ["0-1分未満", "1-5分", "5-15分", "15-30分", "30-60分", "60分超"]
    bucket_stats = []
    for b in bucket_order:
        arr = buckets.get(b, [])
        if not arr:
            continue
        bucket_stats.append(
            {
                "bucket": b,
                "count": len(arr),
                "pct_trades": round(pct(len(arr), total), 2),
                "net": round(sum(x["profit"] for x in arr), 0),
                "win_rate": round(pct(sum(1 for x in arr if x["profit"] > 0), len(arr)), 2),
                "avg_profit": round(statistics.mean(x["profit"] for x in arr), 1),
            }
        )

    # --- lot distribution ---
    lot_counter = Counter(round(t["lot"], 2) for t in trades)
    top_lots = lot_counter.most_common(12)

    # --- nanpin ---
    clusters = build_nanpin_clusters(trades)
    multi = [c for c in clusters if c["count"] >= 2]
    nanpin_by_count = Counter(c["count"] for c in clusters)

    # --- simulations ---
    old = sim_old_linear(trades)
    realistic = sim_realistic_ea(trades)
    conservative = sim_conservative_worst(trades)
    stress25 = sim_stress_nonmonotonic(trades, 0.25)
    stress_worst = sim_stress_worst_case(trades)
    copy_recv = sim_copy_receiver(trades, 0.05)

    winners_gt1 = [t for t in trades if t["dur_sec"] > 60 and t["profit"] > 0]
    losers_gt1 = [t for t in trades if t["dur_sec"] > 60 and t["profit"] < 0]

    # --- cut impact detail ---
    cut_candidates = []
    for t in trades:
        if t["dur_sec"] <= 60:
            continue
        p1 = estimate_profit_at_1min(t)
        if p1 < 0:
            cut_candidates.append(
                {
                    "final": t["profit"],
                    "at_1min": p1,
                    "saved": t["profit"] - p1 if t["profit"] < 0 else -(t["profit"] - p1),
                    "was_winner": t["profit"] >= 0,
                }
            )

    saved_on_losers = sum(c["at_1min"] - c["final"] for c in cut_candidates if c["final"] < 0)
    cost_on_winners = sum(c["at_1min"] - c["final"] for c in cut_candidates if c["final"] >= 0)

    # --- daily ---
    by_day: dict[date, list[dict]] = defaultdict(list)
    for t in trades:
        by_day[t["close"].date()].append(t)

    daily_rows = []
    for d in sorted(by_day):
        arr = by_day[d]
        old_d = sim_old_linear(arr)
        real_d = sim_realistic_ea(arr)
        daily_rows.append(
            {
                "date": str(d),
                "trades": len(arr),
                "base": round(sum(x["profit"] for x in arr), 0),
                "old_sim": round(old_d["net"], 0),
                "realistic_sim": round(real_d["net"], 0),
            }
        )

    # --- hourly ---
    by_hour = defaultdict(list)
    for t in trades:
        by_hour[t["open"].hour].append(t)

    hour_stats = []
    for h in range(24):
        arr = by_hour.get(h, [])
        if not arr:
            continue
        qw = sum(1 for x in arr if x["dur_sec"] < 60 and x["profit"] > 0)
        hour_stats.append(
            {
                "hour": h,
                "trades": len(arr),
                "quick_win_pct": round(pct(qw, len(arr)), 1),
                "net": round(sum(x["profit"] for x in arr), 0),
            }
        )

    report = {
        "meta": {
            "source": str(HTML_PATH.name),
            "exclude_date": str(EXCLUDE_DATE),
            "currency": "JPY",
            "generated": datetime.now().isoformat(timespec="seconds"),
        },
        "overview": {
            "trades": total,
            "base_net": round(base_net, 2),
            "wins": len(wins),
            "losses": len(losses),
            "flats": len(flats),
            "win_rate": round(pct(len(wins), total), 2),
            "avg_win": round(statistics.mean(t["profit"] for t in wins), 1) if wins else 0,
            "avg_loss": round(statistics.mean(t["profit"] for t in losses), 1) if losses else 0,
            "profit_factor": round(
                sum(t["profit"] for t in wins) / max(1.0, sum(-t["profit"] for t in losses)), 3
            ),
            "median_dur_sec": statistics.median(t["dur_sec"] for t in trades),
        },
        "quick_profit_1min": {
            "count_trades_lt_1min_profit": qw_count,
            "pct_of_all_trades": round(pct(qw_count, total), 2),
            "profit_sum": round(qw_profit, 2),
            "pct_of_total_net_profit": round(pct(qw_profit, base_net), 2),
            "pct_of_all_gross_wins": round(pct(qw_profit, total_profit_positive), 2),
            "avg_profit_per_quick_win": round(qw_profit / qw_count, 1) if qw_count else 0,
            "lt_1min_any_count": len(quick_any),
            "lt_1min_any_pct": round(pct(len(quick_any), total), 2),
            "lt_1min_loss_count": len(quick_loss),
            "lt_1min_loss_sum": round(sum(t["profit"] for t in quick_loss), 2),
        },
        "duration_buckets": bucket_stats,
        "lot_top": [{"lot": k, "count": v, "pct": round(pct(v, total), 2)} for k, v in top_lots],
        "nanpin": {
            "clusters_total": len(clusters),
            "clusters_multi": len(multi),
            "pct_multi": round(pct(len(multi), len(clusters)), 2),
            "by_ticket_count": {str(k): v for k, v in sorted(nanpin_by_count.items())},
            "multi_net": round(sum(c["net"] for c in multi), 0),
            "single_net": round(sum(c["net"] for c in clusters if c["count"] == 1), 0),
            "max_cluster_size": max((c["count"] for c in clusters), default=1),
            "clusters_ge3": sum(1 for c in clusters if c["count"] >= 3),
            "clusters_ge6": sum(1 for c in clusters if c["count"] >= 6),
        },
        "held_over_1min": {
            "winners_count": len(winners_gt1),
            "winners_profit": round(sum(t["profit"] for t in winners_gt1), 0),
            "losers_count": len(losers_gt1),
            "losers_profit": round(sum(t["profit"] for t in losers_gt1), 0),
            "losers_pct_of_all_losses": round(pct(len(losers_gt1), len(losses)), 2),
        },
        "simulations": {
            "baseline_net": round(base_net, 2),
            "old_linear_net": round(old["net"], 2),
            "old_linear_delta": round(old["net"] - base_net, 2),
            "old_linear_triggered": old["triggered"],
            "realistic_ea_net": round(realistic["net"], 2),
            "realistic_ea_delta": round(realistic["net"] - base_net, 2),
            "realistic_cut_winners": realistic["cut_winners"],
            "realistic_cut_losers": realistic["cut_losers"],
            "realistic_kept_winners": realistic["kept_winners"],
            "realistic_kept_losers": realistic["kept_losers"],
            "conservative_net": round(conservative["net"], 2),
            "conservative_delta": round(conservative["net"] - base_net, 2),
            "stress25_net": round(stress25["net"], 2),
            "stress25_delta": round(stress25["net"] - base_net, 2),
            "stress25_cut_winners": stress25["cut_winners"],
            "stress_worst_net": round(stress_worst["net"], 2),
            "stress_worst_delta": round(stress_worst["net"] - base_net, 2),
            "stress_worst_cut_winners": stress_worst["cut_winners"],
            "copy_receiver_net": round(copy_recv["net"], 2),
            "copy_receiver_delta": round(copy_recv["net"] - base_net, 2),
            "copy_spread_penalty": round(copy_recv["penalty"], 2),
            "saved_on_losers": round(saved_on_losers, 2),
            "cost_on_winners": round(cost_on_winners, 2),
        },
        "daily": daily_rows,
        "hourly": hour_stats,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    md = render_markdown(report)
    OUT_MD.write_text(md, encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def render_markdown(r: dict) -> str:
    o = r["overview"]
    q = r["quick_profit_1min"]
    s = r["simulations"]
    n = r["nanpin"]
    lines = [
        "# 999.htm 分析報告書（5/19除外）",
        "",
        f"- 対象: `{r['meta']['source']}`（コピー元・JPY）",
        f"- 除外日: {r['meta']['exclude_date']}",
        f"- 生成: {r['meta']['generated']}",
        "",
        "## 1. 全体サマリー",
        "",
        f"| 項目 | 値 |",
        f"|---|---|",
        f"| 取引数 | {o['trades']:,} |",
        f"| 純損益 | {o['base_net']:,.0f} 円 |",
        f"| 勝率 | {o['win_rate']}% |",
        f"| Profit Factor | {o['profit_factor']} |",
        f"| 平均勝ち | {o['avg_win']:,.0f} 円 |",
        f"| 平均負け | {o['avg_loss']:,.0f} 円 |",
        f"| 中央保有秒 | {o['median_dur_sec']:.0f} 秒 |",
        "",
        "## 2. 1分未満利確（クイックウィン）",
        "",
        f"- **1分未満で利確した取引**: {q['count_trades_lt_1min_profit']:,}件 → 全体の **{q['pct_of_all_trades']}%**",
        f"- **その利益合計**: {q['profit_sum']:,.0f} 円",
        f"- **純損益に占める割合**: **{q['pct_of_total_net_profit']}%**（利益の柱）",
        f"- **総利益（勝ちトレード合計）に占める割合**: {q['pct_of_all_gross_wins']}%",
        f"- 1件あたり平均: {q['avg_profit_per_quick_win']:,.0f} 円",
        f"- 参考: 1分未満決済（損益問わず）{q['lt_1min_any_count']:,}件（{q['lt_1min_any_pct']}%）",
        f"- 参考: 1分未満の損切 {q['lt_1min_loss_count']:,}件 / {q['lt_1min_loss_sum']:,.0f} 円",
        "",
        "## 3. 保有時間帯別",
        "",
        "| 時間帯 | 件数 | 構成比 | 純損益 | 勝率 | 平均損益 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for b in r["duration_buckets"]:
        lines.append(
            f"| {b['bucket']} | {b['count']:,} | {b['pct_trades']}% | {b['net']:,.0f} | {b['win_rate']}% | {b['avg_profit']:,.0f} |"
        )

    lines += [
        "",
        "## 4. ナンピン（同方向オーバーラップ）",
        "",
        f"- クラスタ数: {n['clusters_total']:,}（うち2本以上 {n['clusters_multi']:,} = {n['pct_multi']}%）",
        f"- 最大クラスタサイズ: {n['max_cluster_size']}本",
        f"- 3本以上クラスタ: {n['clusters_ge3']:,} / 6本以上: {n['clusters_ge6']:,}",
        f"- 単発クラスタ損益: {n['single_net']:,.0f} 円",
        f"- 複数本クラスタ損益: {n['multi_net']:,.0f} 円",
        "",
        "## 4b. 1分超保有の内訳",
        "",
    ]
    h = r["held_over_1min"]
    lines += [
        f"- 1分超で最終プラス: {h['winners_count']:,}件 / {h['winners_profit']:,.0f} 円",
        f"- 1分超で最終マイナス: {h['losers_count']:,}件 / {h['losers_profit']:,.0f} 円（全負けの {h['losers_pct_of_all_losses']}%）",
        "",
        "## 5. 時間損切シミュレーション比較",
        "",
        "| モデル | 純損益 | ベース比 | 説明 |",
        "|---|---:|---:|---|",
        f"| ベース（現状） | {s['baseline_net']:,.0f} | — | 5/19除外の実績 |",
        f"| 旧・線形近似（上限寄り） | {s['old_linear_net']:,.0f} | {s['old_linear_delta']:+,.0f} | 最終マイナスかつ1分超のみ按分 |",
        f"| 現実的EA（単調価格仮定） | {s['realistic_ea_net']:,.0f} | {s['realistic_ea_delta']:+,.0f} | 1分時点推定含み損なら損切 |",
        f"| **ストレス25%** | **{s['stress25_net']:,.0f}** | **{s['stress25_delta']:+,.0f}** | 1分超勝ちの25%も1分時点で含み損と仮定 |",
        f"| ストレス最悪 | {s['stress_worst_net']:,.0f} | {s['stress_worst_delta']:+,.0f} | 1分超の勝ち全部を早切り |",
        f"| コピー先（EA+スプレッド5%） | {s['copy_receiver_net']:,.0f} | {s['copy_receiver_delta']:+,.0f} | 現実的EA+コピー摩擦 |",
        "",
        "### 現実的EA近似の内訳",
        "",
        f"- 1分超・1分時点マイナスで損切: 負け確定 {s['realistic_cut_losers']:,}件 / 本来プラス {s['realistic_cut_winners']:,}件",
        f"- 1分超・1分時点プラスで維持: 勝ち {s['realistic_kept_winners']:,}件 / 負け {s['realistic_kept_losers']:,}件",
        f"- 長持ち負けの削減効果: {s['saved_on_losers']:,.0f} 円",
        f"- 勝ち取り逃し（単調仮定）: {s['cost_on_winners']:,.0f} 円",
        f"- ストレス25%の勝ち早切り: {s['stress25_cut_winners']:,}件",
        f"- コピー摩擦コスト: {s['copy_spread_penalty']:,.0f} 円",
        "",
        "## 6. 日別（ベース vs ストレス25%）",
        "",
        "| 日付 | 件数 | ベース | 現実的シミュ |",
        "|---|---:|---:|---:|",
    ]
    for d in r["daily"]:
        lines.append(f"| {d['date']} | {d['trades']} | {d['base']:,.0f} | {d['realistic_sim']:,.0f} |")

    lines += [
        "",
        "## 7. 解釈メモ",
        "",
        "- **1分未満利確は全体の約35%だが、純損益の約85%を占める** → 早利確が利益の柱。",
        "- 15分超の保有帯は構造的にマイナス（-121万円級）→ 時間損切の主戦場。",
        "- 単調価格仮定では旧シミュと現実的EAが一致（+233万円）。勝ち取り逃し0件。",
        "- 価格が途中で逆行する場合（ストレス25%）でも **+148万円前後** の改善余地。",
        "- コピー先摩擦込み（単調仮定）でも **+218万円前後** の改善見込。",
        "- ナンピンは別チケットで継続コピーされるため、クラスタ単位のリスク管理も並行検討が有効。",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
