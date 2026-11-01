"""Runs the backtests on this computer: `python -m investing_agent.backtest_run [--publish]`.
Downloads are cached and resumable, so it can be stopped and run again. --publish stores the
results for the dashboard. Needs SEC_CONTACT_EMAIL, AWS credentials and the AURORA_* settings."""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import logging
import os
import random
import time
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

import requests
import sqlalchemy as sa
import yfinance as yf  # type: ignore[import-untyped]

from investing_agent import backtest as bt
from investing_agent.config import engine_from_env
from investing_agent.market_yahoo import ECB_USD
from investing_agent.sec import SUBMISSIONS, TICKERS
from investing_agent.store import backtests, instruments

log = logging.getLogger("backtest")
CACHE = Path.home() / ".cache" / "investing-agent" / "backtest"
FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
OLDER = "https://data.sec.gov/submissions/{name}"
BENCHMARK = "URTH"  # iShares MSCI World, since 2012
FIRST_DAY = date(2012, 2, 1)
BATCH, SEC_PAUSE, YAHOO_PAUSE = 100, 0.11, 3.0
SEEDS = 11  # which events fill the free slots is chance: run it several ways
PORTFOLIOS = (("dip", "strong"), ("dip", "weak"), ("dip_trend", "strong"),
              ("earnings_drop", "strong"), ("earnings_drop", "weak"), ("control", "strong"),
              ("control", "weak"))


def _read(path: Path) -> Any:
    with gzip.open(path, "rt") as file:
        return json.load(file)


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt") as file:
        json.dump(data, file)


def us_tickers() -> list[str]:
    """US listings of the tradable US stocks, as Yahoo spells them."""
    path = CACHE / "universe.json.gz"
    if not path.exists():
        c = instruments.c
        with engine_from_env().connect() as db:
            rows = db.execute(sa.select(c.tickers).where(c.listed, c.stock, c.isin.like("US%")))
            found = {t.replace("/", "-") for (tickers,) in rows for t in (tickers or "").split(",")
                     if t and not t.endswith(".DE")}
        _write(path, sorted(found))
    tickers: list[str] = _read(path)
    return tickers


def _sec(session: requests.Session, url: str) -> Any:
    time.sleep(SEC_PAUSE)
    response = session.get(url, timeout=60)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


def _results_filed(session: requests.Session, cik: int) -> list[str]:
    """When each earnings release (form 8-K, Item 2.02) reached the SEC, in UTC."""
    data = _sec(session, SUBMISSIONS.format(cik=cik))
    if data is None:
        return []
    pages = [data["filings"]["recent"]]
    pages += [_sec(session, OLDER.format(name=f["name"])) for f in data["filings"]["files"]
              if f["filingTo"] >= "2011"]
    return [accepted for page in pages if page
            for form, items, accepted in zip(page["form"], page["items"],
                                             page["acceptanceDateTime"])
            if form == "8-K" and "2.02" in items]


def collect_filings(tickers: list[str]) -> None:
    session = requests.Session()
    session.headers["User-Agent"] = f"investing-agent {os.environ['SEC_CONTACT_EMAIL']}"
    ciks = {row["ticker"]: row["cik_str"] for row in session.get(TICKERS, timeout=60).json().values()}
    concepts = {c for names in bt.CONCEPTS.values() for c in names}
    for n, ticker in enumerate(tickers):
        path = CACHE / "sec" / f"{ticker}.json.gz"
        if path.exists():
            continue
        cik = ciks.get(ticker)
        record: dict[str, Any] = {"facts": {}, "accepted": []}
        if cik is not None:
            try:
                facts = _sec(session, FACTS.format(cik=cik))
                for concept, entry in ((facts or {}).get("facts", {}).get("us-gaap", {})).items():
                    if concept in concepts:
                        rows = next(iter(entry["units"].values()))
                        record["facts"][concept] = [
                            {k: r[k] for k in ("start", "end", "val", "filed", "form") if k in r}
                            for r in rows if str(r.get("form", "")).startswith("10-K")]
                record["accepted"] = _results_filed(session, cik)
            except requests.RequestException as error:
                log.warning("SEC data for %s failed, will retry next run: %s", ticker, error)
                time.sleep(30)
                continue
        _write(path, record)
        if n % 100 == 0:
            log.info("filings: %d of %d", n, len(tickers))


def collect_prices(tickers: list[str]) -> None:
    todo = [t for t in tickers if not (CACHE / "prices" / f"{t}.json.gz").exists()]
    for start in range(0, len(todo), BATCH):
        batch = todo[start:start + BATCH]
        frame = yf.download(batch, start="2010-06-01", auto_adjust=True, actions=True,
                            group_by="ticker", progress=False, threads=False)
        got = 0
        for ticker in batch:
            try:
                data = frame[ticker].dropna(subset=["Close"])
            except KeyError:
                continue
            closes = {ts.date().isoformat(): float(c) for ts, c in data["Close"].items()}
            splits = {ts.date().isoformat(): float(s)
                      for ts, s in data.get("Stock Splits", data["Close"] * 0).items() if s > 0}
            got += bool(closes)
            _write(CACHE / "prices" / f"{ticker}.json.gz", {"closes": closes, "splits": splits})
        log.info("prices: %d of %d, %d in this batch", start + len(batch), len(todo), got)
        if not got:
            raise SystemExit("Yahoo returned nothing for a whole batch: rate limited? Run again later.")
        time.sleep(YAHOO_PAUSE)


def usd_per_eur() -> tuple[list[date], list[float]]:
    rows = csv.DictReader(io.StringIO(requests.get(ECB_USD, timeout=60).text))
    rates = sorted((date.fromisoformat(r["TIME_PERIOD"]), float(r["OBS_VALUE"]))
                   for r in rows if r.get("OBS_VALUE"))
    return [d for d, _ in rates], [v for _, v in rates]


def in_eur(closes: dict[str, float], fx: tuple[list[date], list[float]]) -> bt.Prices:
    found = {}
    for day, close in closes.items():
        d = date.fromisoformat(day)
        at = bisect_right(fx[0], d) - 1
        if at >= 0 and close > 0:  # Yahoo has a few zero closes
            found[d] = close / fx[1][at]
    return bt.Prices(found)


def run(tickers: list[str]) -> dict[str, Any]:
    fx = usd_per_eur()
    benchmark_data = _read(CACHE / "prices" / f"{BENCHMARK}.json.gz")
    benchmark = in_eur({d: c for d, c in benchmark_data["closes"].items()
                        if d >= FIRST_DAY.isoformat()}, fx)
    outcomes: dict[tuple[str, str], list[bt.Outcome]] = defaultdict(list)
    entries: dict[tuple[str, str], list[tuple[str, bt.Entry]]] = defaultdict(list)
    stocks: dict[str, bt.Prices] = {}
    counts = {"tickers": len(tickers), "with_filings": 0, "with_prices": 0, "with_events": 0}
    for n, ticker in enumerate(tickers):
        sec_path, price_path = (CACHE / "sec" / f"{ticker}.json.gz",
                                CACHE / "prices" / f"{ticker}.json.gz")
        if not sec_path.exists() or not price_path.exists():
            continue
        record, data = _read(sec_path), _read(price_path)
        counts["with_filings"] += bool(record["facts"])
        counts["with_prices"] += bool(data["closes"])
        if not record["facts"] or not data["closes"]:
            continue
        prices = in_eur(data["closes"], fx)
        splits = {date.fromisoformat(d): r for d, r in data["splits"].items() if r > 0}
        accepted = [datetime.fromisoformat(a.replace("Z", "+00:00")).replace(tzinfo=None)
                    for a in record["accepted"]]
        found = bt.dips(prices)
        kinds = {"dip": found,
                 "dip_trend": [t for d in found if (t := bt.after_trend_turns(prices, d))],
                 "earnings_drop": bt.earnings_drops(prices, accepted),
                 "control": bt.yearly(prices, FIRST_DAY)}
        used = False
        for kind, events in kinds.items():
            for entry in events:
                if entry.day < FIRST_DAY:
                    continue
                company = bt.known_at(record["facts"], entry.day, splits)
                group = bt.quality(company)
                if company is None or group is None:
                    continue
                cap = bt.market_cap(company, entry.price, entry.day, splits)
                if cap is None or cap < bt.MIN_CAP:
                    continue
                outcomes[kind, group].append(bt.outcome(entry, prices, benchmark))
                entries[kind, group].append((ticker, entry))
                used = True
        if used:
            stocks[ticker] = prices
            counts["with_events"] += 1
        if n % 200 == 0:
            log.info("scored %d of %d", n, len(tickers))

    portfolios: dict[str, Any] = {}
    for kind, group in PORTFOLIOS:
        runs = []
        for seed in range(SEEDS):
            shuffled = list(entries[kind, group])
            random.Random(seed).shuffle(shuffled)
            runs.append(bt.simulate(shuffled, stocks, benchmark))
        runs.sort(key=lambda r: r["cagr_after_tax"])
        portfolios[f"{kind}_{group}"] = runs[len(runs) // 2] | {
            "cagr_after_tax_range": [runs[0]["cagr_after_tax"], runs[-1]["cagr_after_tax"]]}
        log.info("portfolio %s %s done", kind, group)
    beliefs: dict[str, dict[str, Any]] = defaultdict(dict)
    for (kind, group), found_outcomes in sorted(outcomes.items()):
        beliefs[kind][group] = bt.summary(found_outcomes)
    return {"period": [benchmark.days[0].isoformat(), benchmark.days[-1].isoformat()],
            "universe": counts, "beliefs": beliefs, "portfolios": portfolios,
            "rules": {"dip": bt.DIP, "rearm": bt.REARM, "earnings_drop": bt.EARNINGS_DROP,
                      "strong_of_12": bt.STRONG, "weak_of_12": bt.WEAK, "min_known": bt.MIN_KNOWN,
                      "min_cap_eur": bt.MIN_CAP, "slots": bt.SLOTS, "fee": bt.FEE,
                      "spread": bt.SPREAD, "tax": bt.TAX, "seeds": SEEDS}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    tickers = us_tickers()
    log.info("%d US tickers", len(tickers))
    collect_filings(tickers)
    collect_prices([BENCHMARK, *tickers])
    results = run(tickers)
    (CACHE / "results.json").write_text(json.dumps(results, indent=1))
    log.info("results: %s", CACHE / "results.json")
    if args.publish:
        with engine_from_env().begin() as db:
            today = date.today()
            db.execute(backtests.delete().where(backtests.c.run_on == today))
            db.execute(backtests.insert().values(run_on=today, results=json.dumps(results)))
        log.info("published")


if __name__ == "__main__":
    main()
