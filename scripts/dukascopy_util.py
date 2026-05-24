"""Dukascopy chart API helpers (SSL workaround for Windows Python)."""
from __future__ import annotations

import logging
import random
import string
import time
from datetime import datetime
from typing import Iterator

import pandas as pd
import requests
import urllib3
from dukascopy_python import (
    INTERVAL_MIN_1,
    OFFER_SIDE_BID,
    _get_dataframe_columns_for_timeunit,
    _interval_units,
)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

_PATCHED = False
BASE_URL = "https://freeserv.dukascopy.com/2.0/index.php"
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
    ),
    "Referer": "https://freeserv.dukascopy.com/2.0/",
}


def patch_requests_ssl() -> None:
    global _PATCHED
    if _PATCHED:
        return
    original_get = requests.get

    def patched_get(url, *args, **kwargs):
        kwargs["verify"] = False
        return original_get(url, *args, **kwargs)

    requests.get = patched_get
    _PATCHED = True


def _fetch_page(
    instrument: str,
    interval: str,
    offer_side: str,
    last_update: int,
    limit: int = 30_000,
) -> list[list[float]]:
    patch_requests_ssl()
    jsonp = f"_callbacks____{''.join(random.choices(string.ascii_letters + string.digits, k=9))}"
    params = {
        "path": "chart/json3",
        "splits": "true",
        "stocks": "true",
        "time_direction": "N",
        "jsonp": jsonp,
        "last_update": str(int(last_update)),
        "offer_side": offer_side,
        "instrument": instrument,
        "interval": interval,
        "limit": str(int(limit)),
    }
    response = requests.get(BASE_URL, headers=DEFAULT_HEADERS, params=params, timeout=120)
    response.raise_for_status()
    text = response.text.removeprefix(f"{jsonp}(").removesuffix(");")
    rows = __import__("json").loads(text)
    return [row for row in rows if row is not None]


def stream_bars(
    instrument: str,
    interval: str,
    offer_side: str,
    start: datetime,
    end: datetime,
    max_retries: int = 7,
    limit: int = 30_000,
    logger: logging.Logger | None = None,
) -> Iterator[list[float]]:
    log = logger or logging.getLogger(__name__)
    cursor = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    first = True
    retries = 0

    while True:
        try:
            batch = _fetch_page(instrument, interval, offer_side, cursor, limit=limit)
            if not batch:
                break
            if not first and batch[0][0] == cursor:
                batch = batch[1:]
            if not batch:
                break
            for row in batch:
                ts = row[0]
                if ts > end_ms:
                    return
                yield row
                cursor = ts
            log.info("  cursor %s", datetime.utcfromtimestamp(cursor / 1000).strftime("%Y-%m-%d %H:%M"))
            first = False
            retries = 0
        except Exception as exc:
            retries += 1
            if retries > max_retries:
                raise RuntimeError(f"Dukascopy fetch failed at {cursor}: {exc}") from exc
            log.warning("retry %s/%s: %s", retries, max_retries, exc)
            time.sleep(min(2 ** retries, 10))


def fetch_dataframe(
    instrument: str,
    interval: str,
    offer_side: str,
    start: datetime,
    end: datetime,
    logger: logging.Logger | None = None,
) -> pd.DataFrame:
    time_unit = _interval_units[interval]
    columns = _get_dataframe_columns_for_timeunit(time_unit)
    rows = list(stream_bars(instrument, interval, offer_side, start, end, logger=logger))
    if not rows:
        return pd.DataFrame(columns=columns)
    df = pd.DataFrame(rows, columns=columns)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df.set_index("timestamp").sort_index()


def fetch_m1(
    start: datetime,
    end: datetime,
    instrument: str = "XAU/USD",
    logger: logging.Logger | None = None,
) -> pd.DataFrame:
    return fetch_dataframe(instrument, INTERVAL_MIN_1, OFFER_SIDE_BID, start, end, logger=logger)
