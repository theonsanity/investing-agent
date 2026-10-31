"""Free market-data adapter: OpenFIGI (ISIN → ticker), Yahoo Finance (prices, earnings
dates) and ECB reference rates (USD → EUR). Unofficial for Yahoo: may break or rate-limit.

Results are cached per instance; failed or empty lookups are not, so they retry next time.
"""

from __future__ import annotations

import csv
import io
import logging
import time
from datetime import date
from decimal import Decimal

import requests
import yfinance as yf  # type: ignore[import-untyped]

from investing_agent.market import close_on_or_before

log = logging.getLogger(__name__)
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
OPENFIGI = "https://api.openfigi.com/v3/mapping"
ECB_USD = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?format=csvdata"
XETRA_COMPOSITE = "GR"  # OpenFIGI's German composite code; Yahoo lists it as <ticker>.DE


class YahooMarket:
    def __init__(self, history_start: date = date(2021, 1, 1)) -> None:
        self.start = history_start
        self._ticker_cache: dict[str, tuple[str, ...]] = {}
        self._history_cache: dict[str, dict[date, Decimal]] = {}
        self._earnings_cache: dict[str, list[date]] = {}
        self._sector_cache: dict[str, str] = {}
        self._fx: dict[date, Decimal] = {}

    def _tickers(self, isin: str) -> tuple[str, ...]:
        """German listing (EUR) and US listing (USD), whichever exist."""
        if isin in self._ticker_cache:
            return self._ticker_cache[isin]
        response = None
        for attempt in range(4):  # free tier: 25 requests a minute, answers 429 beyond that
            try:
                response = requests.post(OPENFIGI, timeout=30,
                                         json=[{"idType": "ID_ISIN", "idValue": isin}])
            except requests.RequestException as error:
                log.warning("OpenFIGI lookup for %s failed: %s", isin, error)
                return ()
            if response.status_code != 429:
                break
            time.sleep(3 * (attempt + 1))
        if response is None or not response.ok:
            return ()
        data = response.json()[0].get("data", [])
        german = sorted({d["ticker"] + ".DE" for d in data
                         if d.get("exchCode") == XETRA_COMPOSITE})
        us = sorted({d["ticker"].replace("/", "-") for d in data if d.get("exchCode") == "US"})
        tickers = (*german[:1], *us[:1])
        if tickers:
            self._ticker_cache[isin] = tickers
        return tickers

    def _usd_per_eur(self) -> dict[date, Decimal]:
        if not self._fx:
            try:
                text = requests.get(ECB_USD, timeout=30).text
            except requests.RequestException as error:
                log.warning("ECB rates unavailable: %s", error)
                return {}
            self._fx = {date.fromisoformat(r["TIME_PERIOD"]): Decimal(r["OBS_VALUE"])
                        for r in csv.DictReader(io.StringIO(text)) if r.get("OBS_VALUE")}
        return self._fx

    def _history(self, isin: str) -> dict[date, Decimal]:
        """The listing with the longest history, in EUR. Yahoo's German (.DE) series are
        often only weeks long, so the US listing usually wins (spec: signals use the
        primary listing). Closes are split-adjusted by Yahoo."""
        if isin in self._history_cache:
            return self._history_cache[isin]
        best: dict[date, Decimal] = {}
        for ticker in self._tickers(isin):
            try:
                frame = yf.Ticker(ticker).history(start=self.start.isoformat(),
                                                  auto_adjust=False)
            except Exception as error:  # noqa: BLE001 - yfinance raises many kinds
                log.warning("Yahoo history for %s failed: %s", ticker, error)
                continue
            if frame is None or frame.empty or len(frame) <= len(best):
                continue
            closes = {ts.date(): Decimal(str(round(float(c), 4)))
                      for ts, c in frame["Close"].items()}
            if not ticker.endswith(".DE"):
                fx = self._usd_per_eur()
                closes = {d: p / rate for d, p in closes.items()
                          if (rate := close_on_or_before(fx, d)) is not None}
            best = closes
        if best:
            self._history_cache[isin] = best
        return best

    def daily_closes(self, isin: str, start: date, end: date) -> dict[date, Decimal]:
        return {d: p for d, p in self._history(isin).items() if start <= d <= end}

    def earnings_dates(self, isin: str) -> list[date]:
        """Past and announced report dates; the US listing knows them best."""
        if isin not in self._earnings_cache:
            for ticker in self._tickers(isin)[::-1]:
                try:
                    frame = yf.Ticker(ticker).get_earnings_dates(limit=40)
                except Exception:  # noqa: BLE001 - no earnings for many listings
                    continue
                if frame is not None and not frame.empty:
                    self._earnings_cache[isin] = sorted({ts.date() for ts in frame.index})
                    break
        return self._earnings_cache.get(isin, [])

    def sector(self, isin: str) -> str | None:
        if isin not in self._sector_cache:
            for ticker in self._tickers(isin)[::-1]:
                try:
                    found = yf.Ticker(ticker).info.get("sector")
                except Exception:  # noqa: BLE001 - Yahoo has no profile for many listings
                    continue
                if found:
                    self._sector_cache[isin] = str(found)
                    break
        return self._sector_cache.get(isin)
