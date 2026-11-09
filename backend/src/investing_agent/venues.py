"""What Scalable Capital can trade, by ISIN (Phase 4 universe). Scalable routes nearly every
order to gettex, which publishes no instrument list, only delayed pre-trade quote files
(every 15 minutes, kept for about a day, so they exist on trading days only). Xetra's daily
list adds the instrument type that gettex lacks.

Shares = Xetra shares + every non-German ISIN quoted on gettex, minus the funds and notes
Xetra knows and bonds (XS). German ISINs on gettex are almost all certificates; German shares
of any size are on Xetra. The identifier lookup sorts out the rest (funds, warrants)."""

from __future__ import annotations

import csv
import gzip
import io
import logging
from datetime import UTC, datetime, timedelta

import requests

log = logging.getLogger(__name__)
XETRA = ("https://www.cashmarket.deutsche-boerse.com/resource/blob/1528/"
         "d8efea12d8240b569a3cfba0b1a581b7/data/t7-xetr-allTradableInstruments.csv")
GETTEX = "https://erdk.bayerische-boerse.de:8000/delayed-data/MUNC-MUND/pretrade/pretrade.{stamp}.{mic}.csv.gz"
LOOK_BACK = timedelta(hours=36)


class ScalableVenues:
    def tradable(self) -> set[str] | None:
        xetra = _xetra()
        quoted = _gettex()
        if xetra is None or quoted is None:
            return None
        return shares(*xetra, quoted)


def shares(xetra_shares: set[str], xetra_funds: set[str], quoted: set[str]) -> set[str]:
    return xetra_shares | {i for i in quoted
                           if not i.startswith(("DE", "XS")) and i not in xetra_funds}


def _xetra() -> tuple[set[str], set[str]] | None:
    try:
        response = requests.get(XETRA, timeout=60)
        response.raise_for_status()
    except requests.RequestException as error:
        log.warning("Xetra instrument list unavailable: %s", error)
        return None
    lines = response.content.decode("utf-8", errors="replace").splitlines()[2:]
    stocks: set[str] = set()
    funds: set[str] = set()
    for row in csv.DictReader(lines, delimiter=";"):
        if row.get("Instrument Status") != "Active":
            continue
        (stocks if row.get("Instrument Type") == "CS" else funds).add(row["ISIN"])
    return stocks, funds


def _gettex() -> set[str] | None:
    """ISINs in the newest pair of pre-trade quote files (regulated market and Freiverkehr)."""
    now = datetime.now(UTC).replace(second=0, microsecond=0, tzinfo=None)
    moment = now.replace(minute=now.minute - now.minute % 15) + timedelta(hours=2)
    while moment > now - LOOK_BACK:
        stamp = moment.strftime("%Y%m%d.%H.%M")
        urls = [GETTEX.format(stamp=stamp, mic=mic) for mic in ("munc", "mund")]
        try:
            if requests.head(urls[0], timeout=20).ok:
                return _isins(urls[0]) | _isins(urls[1])
        except requests.RequestException as error:
            log.warning("gettex file %s unavailable: %s", stamp, error)
            return None
        moment -= timedelta(minutes=15)
    log.warning("no gettex quote file in the last %s", LOOK_BACK)
    return None


def _isins(url: str) -> set[str]:
    found: set[str] = set()
    with requests.get(url, stream=True, timeout=300) as response:
        response.raise_for_status()
        with gzip.GzipFile(fileobj=response.raw) as unpacked:
            for line in io.TextIOWrapper(unpacked, encoding="ascii", errors="replace"):
                found.add(line[:12])
    return found
