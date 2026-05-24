"""Shared trade parsing from 999.htm."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HTML = ROOT / "999.htm"


def num(x: str) -> float | None:
    s = (x or "").replace("\xa0", " ").replace(" ", "").replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def parse_trades(path: Path | None = None) -> list[dict]:
    html_path = path or DEFAULT_HTML
    soup = BeautifulSoup(html_path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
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
        open_price = num(tds[5].get_text(strip=True))
        close_price = num(tds[9].get_text(strip=True))
        if profit is None or lot is None or open_price is None or close_price is None:
            continue
        trades.append(
            {
                "ticket": tds[0].get_text(strip=True),
                "open": ot,
                "close": ct,
                "type": typ,
                "lot": lot,
                "open_price": open_price,
                "close_price": close_price,
                "profit": profit,
                "dur_sec": max(0, int((ct - ot).total_seconds())),
            }
        )
    trades.sort(key=lambda x: (x["open"], x["ticket"]))
    return trades


def profit_at_time_linear(trade: dict, t: datetime) -> float:
    dur = max((trade["close"] - trade["open"]).total_seconds(), 1.0)
    elapsed = (t - trade["open"]).total_seconds()
    if elapsed <= 0:
        return 0.0
    if elapsed >= dur:
        return trade["profit"]
    return trade["profit"] * (elapsed / dur)
