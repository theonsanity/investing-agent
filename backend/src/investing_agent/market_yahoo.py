"""Free market-data adapter: OpenFIGI (ISIN → ticker), Yahoo Finance (prices, earnings
dates) and ECB reference rates (USD → EUR). Unofficial for Yahoo: may break or rate-limit.

Results are cached per instance, including "this source has no data" answers; lookups that
failed on the network are not cached, so they retry next time.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import time
from collections.abc import Sequence
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree
from datetime import date, datetime, timedelta
from decimal import Decimal

import requests
import yfinance as yf  # type: ignore[import-untyped]

from investing_agent.market import (DividendEvent, EarningsEvent, Fundamentals, Listing, NewsItem, Release,
                                    Series, close_on_or_before)
from investing_agent.sec import Edgar

log = logging.getLogger(__name__)
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
OPENFIGI = "https://api.openfigi.com/v3/mapping"
ECB_USD = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?format=csvdata"
ECB_RATES = {"USD": ECB_USD, "CAD": ECB_USD.replace("D.USD.EUR", "D.CAD.EUR")}
# Receipts OpenFIGI maps to no listing Yahoo prices: SK Hynix GDR (Frankfurt, EUR) and
# NVIDIA CDR (Toronto, CAD; one receipt is a fraction of a share, so NVDA's price won't do).
FIXED_TICKERS = {"US78392B1070": ("HY9H.F",), "CA67080A1093": ("NVDA.TO",)}
NEARLY_COMPLETE = 0.9  # share of the longest history a US listing needs to be preferred
XETRA_COMPOSITE = "GR"  # OpenFIGI's German composite code; Yahoo lists it as <ticker>.DE
FIGI_BATCH = 10  # jobs per OpenFIGI request without an API key
FIGI_PAUSE = 2.5  # seconds between requests: the free tier allows 25 a minute
DIVIDEND_CURRENCY = {"HK": "HKD", "L": "GBp", "SW": "CHF", "T": "JPY", "AS": "EUR", "PA": "EUR",
                     "MI": "EUR", "MC": "EUR", "CO": "DKK", "ST": "SEK", "OL": "NOK"}
STOCK_TYPES = {"Common Stock", "Depositary Receipt"}  # OpenFIGI securityType2


class YahooMarket:
    def __init__(self, history_start: date = date(2021, 1, 1), edgar: Edgar | None = None) -> None:
        """`edgar` finds US companies' earnings press releases; without it there are none."""
        self.start = history_start
        self.edgar = edgar
        self._ticker_cache: dict[str, tuple[str, ...]] = {}
        self._history_cache: dict[str, dict[date, Decimal]] = {}
        self._earnings_cache: dict[str, list[EarningsEvent]] = {}
        self._sector_cache: dict[str, str] = {}
        self._fundamentals_cache: dict[str, Fundamentals | None] = {}
        self._fx: dict[str, dict[date, Decimal]] = {}

    def _figi(self, isins: Sequence[str]) -> list[list[dict[str, str]]] | None:
        """OpenFIGI's listings for each ISIN (in order); None if the lookup failed."""
        response = None
        for _ in range(10):  # free tier: 25 requests a minute, answers 429 beyond that
            try:
                response = requests.post(OPENFIGI, timeout=30, json=[
                    {"idType": "ID_ISIN", "idValue": isin} for isin in isins])
            except requests.RequestException as error:
                log.warning("OpenFIGI lookup for %s failed: %s", isins[0], error)
                return None
            if response.status_code != 429:
                break
            time.sleep(7)  # ten tries span the one-minute window
        if response is None or not response.ok:
            return None
        return [entry.get("data", []) for entry in response.json()]

    def _tickers(self, isin: str) -> tuple[str, ...] | None:
        """German listing (EUR) and US listing (USD), whichever exist; None if the lookup
        failed (network or rate limit), so callers don't cache a false "no data"."""
        if isin in FIXED_TICKERS:
            return FIXED_TICKERS[isin]
        if isin in self._ticker_cache:
            return self._ticker_cache[isin]
        found = self._figi([isin])
        if found is None:
            return None
        self._ticker_cache[isin] = _listing_tickers(found[0])
        return self._ticker_cache[isin]

    def describe(self, isins: Sequence[str]) -> dict[str, Listing]:
        result: dict[str, Listing] = {}
        for start in range(0, len(isins), FIGI_BATCH):
            batch = isins[start:start + FIGI_BATCH]
            found = self._figi(batch)
            if found is None:
                break
            for isin, data in zip(batch, found):
                stock = any(d.get("securityType2") in STOCK_TYPES and d.get("marketSector")
                            == "Equity" for d in data)
                result[isin] = Listing(data[0].get("name", isin) if data else isin, stock,
                                       _listing_tickers(data))
            time.sleep(FIGI_PAUSE)
        return result

    def remember(self, isin: str, tickers: tuple[str, ...]) -> None:
        self._ticker_cache[isin] = tickers

    def market_cap(self, isin: str) -> Decimal | None:
        """From the US listing when there is one (Yahoo knows its share count best),
        converted at the latest ECB rate; otherwise from the German listing in EUR."""
        for ticker in (self._tickers(isin) or ())[::-1]:
            try:
                info = yf.Ticker(ticker).fast_info
                cap, currency = _decimal(info["marketCap"]), info["currency"]
            except Exception as error:  # noqa: BLE001 - yfinance raises many kinds
                log.warning("Yahoo market cap for %s failed: %s", ticker, error)
                continue
            if cap is None or cap <= 0:
                continue
            if currency == "EUR":
                return cap
            fx = self._per_eur("USD")
            if currency == "USD" and fx:
                return cap / fx[max(fx)]
        return None

    def live_prices(self, isins: Sequence[str]) -> dict[str, Decimal]:
        """Yahoo's latest trade per ISIN, in EUR at the latest ECB rate. The listing is the
        receipt's own, a US company's US line, otherwise the Xetra line. Unknown tickers are
        looked up in OpenFIGI batches first: one lookup per ISIN would take minutes."""
        unknown = [i for i in isins if i not in FIXED_TICKERS and i not in self._ticker_cache]
        if unknown:
            for isin, listing in self.describe(unknown).items():
                self._ticker_cache[isin] = listing.tickers
        prices: dict[str, Decimal] = {}
        for isin in isins:
            symbol = _live_symbol(isin, FIXED_TICKERS.get(isin) or self._ticker_cache.get(isin, ()))
            if symbol is None:
                continue
            try:
                info = yf.Ticker(symbol).fast_info
                price, currency = _decimal(info["lastPrice"]), info["currency"]
            except Exception as error:  # noqa: BLE001 - yfinance raises many kinds
                log.warning("Yahoo live price for %s failed: %s", symbol, error)
                continue
            if price is None or price <= 0:
                continue
            if currency == "EUR":
                prices[isin] = price
            elif currency in ECB_RATES and (fx := self._per_eur(currency)):
                prices[isin] = price / fx[max(fx)]
        return prices

    def forget(self, isin: str) -> None:
        for cache in (self._ticker_cache, self._history_cache, self._earnings_cache,
                      self._sector_cache, self._fundamentals_cache):
            cache.pop(isin, None)

    def per_eur(self, currency: str) -> Decimal | None:
        if currency == "EUR":
            return Decimal(1)
        fx = self._per_eur(currency) if currency in ECB_RATES else {}
        return fx[max(fx)] if fx else None

    def _per_eur(self, currency: str) -> dict[date, Decimal]:
        if currency not in self._fx:
            try:
                text = requests.get(ECB_RATES[currency], timeout=30).text
            except requests.RequestException as error:
                log.warning("ECB rates unavailable: %s", error)
                return {}
            self._fx[currency] = {date.fromisoformat(r["TIME_PERIOD"]): Decimal(r["OBS_VALUE"])
                                  for r in csv.DictReader(io.StringIO(text)) if r.get("OBS_VALUE")}
        return self._fx[currency]

    def _history(self, isin: str) -> dict[date, Decimal]:
        """The primary listing's closes in EUR, split-adjusted by Yahoo: the US listing for a
        US company when its history is nearly complete (Yahoo's German series have more days
        but can be a day behind), otherwise the longest. Foreign companies' and funds' US
        lines are thin over-the-counter quotes, so those stay on the longest listing."""
        if isin in self._history_cache:
            return self._history_cache[isin]
        tickers = self._tickers(isin)
        listings: dict[str, dict[date, Decimal]] = {}
        failed = tickers is None
        for ticker in tickers or ():
            try:
                frame = yf.Ticker(ticker).history(start=self.start.isoformat(),
                                                  auto_adjust=False)
            except Exception as error:  # noqa: BLE001 - yfinance raises many kinds
                log.warning("Yahoo history for %s failed: %s", ticker, error)
                failed = True
                continue
            if frame is not None and not frame.empty:
                listings[ticker] = {ts.date(): Decimal(str(round(float(c), 4)))
                                    for ts, c in frame["Close"].dropna().items()}
        best: dict[date, Decimal] = {}
        if listings:
            ticker = _primary_listing(isin, listings)
            best = listings[ticker]
            currency = _currency(ticker)
            if currency != "EUR":
                fx = self._per_eur(currency)
                best = {d: p / rate for d, p in best.items()
                        if (rate := close_on_or_before(fx, d)) is not None}
        if best or not failed:
            self._history_cache[isin] = best
        return best

    def daily_closes(self, isin: str, start: date, end: date) -> dict[date, Decimal]:
        return {d: p for d, p in self._history(isin).items() if start <= d <= end}

    def earnings_dates(self, isin: str) -> list[date]:
        return [e.when.date() for e in self.earnings_events(isin)]

    def earnings_events(self, isin: str) -> list[EarningsEvent]:
        """Past and announced reports with EPS estimate and result; the US listing knows them
        best. Times come in New York time and are stored as UTC."""
        if isin not in self._earnings_cache:
            tickers = self._tickers(isin)
            if tickers is None:
                return []
            found: list[EarningsEvent] = []
            for ticker in tickers[::-1]:
                try:
                    frame = yf.Ticker(ticker).get_earnings_dates(limit=40)
                except Exception:  # noqa: BLE001 - Yahoo raises for listings without reports
                    continue
                if frame is not None and not frame.empty:
                    found = sorted((EarningsEvent(
                        ts.tz_convert("UTC").tz_localize(None).to_pydatetime(),
                        _decimal(row.get("EPS Estimate")), _decimal(row.get("Reported EPS")))
                        for ts, row in frame.iterrows()), key=lambda e: e.when)
                    break
            self._earnings_cache[isin] = found  # ETFs and many listings have none
        return self._earnings_cache[isin]

    def dividends(self, isin: str) -> list[DividendEvent]:
        """Paid dividends of the last year from the price history, and the next one from
        Yahoo's calendar (its amount is the last one paid: companies rarely announce early)."""
        for ticker in (self._tickers(isin) or ())[::-1]:
            try:
                symbol = yf.Ticker(ticker)
                paid = symbol.dividends  # None or empty for listings without dividends
                paid_items = list(paid.items()) if paid is not None else []
                upcoming = symbol.calendar
            except Exception:  # noqa: BLE001 - Yahoo raises for listings without data
                continue
            if not isinstance(upcoming, dict):  # None, or a table for some listings
                upcoming = {}
            year_ago = date.today() - timedelta(days=365)
            # Dividends are paid in the listing's currency; prices are converted, these not.
            currency = DIVIDEND_CURRENCY.get(ticker.rsplit(".", 1)[-1], _currency(ticker))
            found = {ts.date(): DividendEvent(ts.date(), None, _decimal(amount), currency)
                     for ts, amount in paid_items if ts.date() >= year_ago}
            ex, pay = upcoming.get("Ex-Dividend Date"), upcoming.get("Dividend Date")
            if isinstance(ex, date):
                last = found[max(found)].amount if found else None
                known = found.get(ex)
                found[ex] = DividendEvent(ex, pay if isinstance(pay, date) else None,
                                          known.amount if known else last, currency)
            if found:
                return [found[d] for d in sorted(found)]
        return []

    def sector(self, isin: str) -> str | None:
        if isin not in self._sector_cache:
            tickers = self._tickers(isin)
            if tickers is None:
                return None
            sector = ""
            for ticker in tickers[::-1]:
                try:
                    found = yf.Ticker(ticker).info.get("sector")
                except Exception:  # noqa: BLE001 - Yahoo has no profile for many listings
                    continue
                if found:
                    sector = str(found)
                    break
            self._sector_cache[isin] = sector
        return self._sector_cache[isin] or None

    def fundamentals(self, isin: str) -> Fundamentals | None:
        """Annual statements (4-5 years), estimates and ratios from Yahoo. The home listing has
        the fullest data: the US one for US companies, otherwise the German one first (a
        foreign company's US over-the-counter line often lacks dividends and targets)."""
        if isin in self._fundamentals_cache:
            return self._fundamentals_cache[isin]
        tickers = self._tickers(isin)
        if tickers is None:
            return None  # lookup failed: try again next time
        found = None
        for ticker in (tickers[::-1] if isin.startswith("US") else tickers):
            try:
                found = _yahoo_fundamentals(yf.Ticker(ticker))
            except Exception as error:  # noqa: BLE001 - yfinance raises many kinds
                log.warning("Yahoo fundamentals for %s failed: %s", ticker, error)
                return None
            if found is not None:
                break
        self._fundamentals_cache[isin] = found
        return found


    def news(self, isin: str) -> list[NewsItem]:
        """Recent Yahoo headlines from the primary listing; never cached (they age fast)."""
        for ticker in (self._tickers(isin) or ())[::-1]:
            try:
                raw = yf.Ticker(ticker).news or []
            except Exception as error:  # noqa: BLE001 - news is optional context
                log.warning("Yahoo news for %s failed: %s", ticker, error)
                continue
            items = [item for entry in raw if (item := _news_item(entry)) is not None]
            if items:
                return sorted(items, key=lambda n: n.published, reverse=True)
        company = self.fundamentals(isin)
        return _google_news(company.name) if company else []

    def earnings_release(self, isin: str, since: datetime) -> Release | None:
        us = tuple(t for t in self._tickers(isin) or () if _currency(t) == "USD")
        return self.edgar.earnings_release(us, since) if self.edgar and us else None


def _currency(ticker: str) -> str:
    """The currency of a Yahoo price, from the exchange suffix (US listings have none)."""
    if ticker.endswith((".DE", ".F")):
        return "EUR"
    return "CAD" if ticker.endswith(".TO") else "USD"


def _primary_listing(isin: str, listings: dict[str, dict[date, Decimal]]) -> str:
    longest = max(listings, key=lambda t: len(listings[t]))
    if isin.startswith("US"):
        for ticker, closes in listings.items():
            if _currency(ticker) == "USD" and len(closes) >= NEARLY_COMPLETE * len(listings[longest]):
                return ticker
    return longest


def _live_symbol(isin: str, tickers: Sequence[str]) -> str | None:
    if not tickers:
        return None
    us = [t for t in tickers if _currency(t) == "USD"]
    euro = [t for t in tickers if _currency(t) == "EUR"]
    if isin.startswith("US") and us:
        return us[0]
    return (euro or list(tickers))[0]


def _listing_tickers(data: list[dict[str, str]]) -> tuple[str, ...]:
    german = sorted({d["ticker"] + ".DE" for d in data if d.get("exchCode") == XETRA_COMPOSITE})
    us = sorted({d["ticker"].replace("/", "-") for d in data if d.get("exchCode") == "US"})
    return (*german[:1], *us[:1])


GOOGLE_NEWS = "https://news.google.com/rss/search"
LEGAL_SUFFIX = re.compile(r"[,.]?\s+(Inc|Corp|Corporation|Company|Co|Holdings?|Group|Ltd|Limited|"
                          r"plc|AG|SE|N\.V|S\.A|A/S|AB|Class [A-C])\b\.?", re.IGNORECASE)


def _google_news(company: str, days: int = 7) -> list[NewsItem]:
    """Headlines from Google News RSS (free, no key) when Yahoo has none."""
    name = LEGAL_SUFFIX.sub("", company).strip() or company
    try:
        response = requests.get(GOOGLE_NEWS, timeout=20, headers={"User-Agent": "Mozilla/5.0"},
                                params={"q": f'"{name}" stock when:{days}d', "hl": "en-US",
                                        "gl": "US", "ceid": "US:en"})
        items = ElementTree.fromstring(response.text).findall(".//item")
    except (requests.RequestException, ElementTree.ParseError) as error:
        log.warning("Google News for %s failed: %s", name, error)
        return []
    news = []
    for item in items[:30]:
        title, when = item.findtext("title"), item.findtext("pubDate")
        if title and when:
            news.append(NewsItem(parsedate_to_datetime(when).replace(tzinfo=None), title,
                                 item.findtext("source") or "", ""))
    return sorted(news, key=lambda n: n.published, reverse=True)


def _news_item(entry: dict[str, object]) -> NewsItem | None:
    content = entry.get("content") if isinstance(entry.get("content"), dict) else entry
    assert isinstance(content, dict)
    title = content.get("title")
    when = content.get("pubDate") or content.get("providerPublishTime")
    if not title or not when:
        return None
    published = (datetime.fromtimestamp(when) if isinstance(when, (int, float))
                 else datetime.fromisoformat(str(when).replace("Z", "+00:00")).replace(tzinfo=None))
    provider = content.get("provider")
    publisher = (provider.get("displayName") if isinstance(provider, dict)
                 else content.get("publisher")) or ""
    return NewsItem(published, str(title), str(publisher), str(content.get("summary") or ""))


STATEMENT_ROWS = {
    "revenue": ("income_stmt", "Total Revenue"),
    "eps": ("income_stmt", "Diluted EPS"),
    "net_income": ("income_stmt", "Net Income"),
    "operating_income": ("income_stmt", "Operating Income"),
    "ebitda": ("income_stmt", "EBITDA"),
    "interest_expense": ("income_stmt", "Interest Expense"),
    "total_debt": ("balance_sheet", "Total Debt"),
    "cash": ("balance_sheet", "Cash And Cash Equivalents"),
    "current_assets": ("balance_sheet", "Current Assets"),
    "current_liabilities": ("balance_sheet", "Current Liabilities"),
    "equity": ("balance_sheet", "Stockholders Equity"),
    "invested_capital": ("balance_sheet", "Invested Capital"),
    "shares": ("balance_sheet", "Ordinary Shares Number"),
    "free_cash_flow": ("cashflow", "Free Cash Flow"),
    "operating_cash_flow": ("cashflow", "Operating Cash Flow"),
    "dividends_paid": ("cashflow", "Cash Dividends Paid"),
}


def _decimal(value: object) -> Decimal | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if number != number else Decimal(str(number))  # NaN check


def _quarter_revenue(frame: object) -> Decimal | None:
    try:
        return _decimal(frame.loc["0q", "avg"])  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - missing estimates
        return None


def _estimate_growth(frame: object) -> Decimal | None:
    try:
        return _decimal(frame.loc["+1y", "growth"])  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - missing estimates
        return None


def _yahoo_fundamentals(ticker: yf.Ticker) -> Fundamentals | None:
    info = ticker.info or {}
    if info.get("quoteType") not in (None, "EQUITY"):
        return None  # ETFs and funds have no company statements
    income = ticker.income_stmt
    if income is None or income.empty:
        return None
    statements = {"income_stmt": income, "balance_sheet": ticker.balance_sheet,
                  "cashflow": ticker.cashflow}
    dates = sorted(income.columns)
    years = [d.year for d in dates]
    annual: dict[str, Series] = {}
    for metric, (statement, row) in STATEMENT_ROWS.items():
        frame = statements[statement]
        values: Series = []
        for d in dates:
            value = (_decimal(frame.at[row, d])
                     if frame is not None and row in frame.index and d in frame.columns else None)
            values.append(abs(value) if value is not None and metric in
                          ("dividends_paid", "interest_expense") else value)
        annual[metric] = values

    price = _decimal(info.get("currentPrice") or info.get("regularMarketPrice"))
    pe = _decimal(info.get("trailingPE"))
    # Year-end P/E from prices and annual EPS. EPS is in the reporting currency, prices in
    # the trading currency; today's P/E gives the conversion, assumed constant over the years.
    pe_history: Series = []
    eps = annual["eps"]
    if price and pe and eps and eps[-1] and eps[-1] > 0:
        to_trading = price / (pe * eps[-1])
        history = ticker.history(period="6y", auto_adjust=False)["Close"]
        for d, e in zip(dates, eps):
            before = history[history.index.tz_localize(None) <= d] if len(history) else history
            year_end = _decimal(before.iloc[-1]) if len(before) else None
            pe_history.append(year_end / (e * to_trading) if year_end and e and e > 0 else None)

    dividends = ticker.dividends
    this_year = date.today().year
    per_year: dict[int, Decimal] = {}
    for when, amount in dividends.items():
        if when.year < this_year:  # the current year is still incomplete
            per_year[when.year] = per_year.get(when.year, Decimal(0)) + Decimal(str(amount))
    rate = _decimal(info.get("dividendRate"))

    return Fundamentals(
        name=str(info.get("longName") or info.get("shortName") or ticker.ticker),
        sector=info.get("sector"),
        years=years, annual=annual, price=price, pe=pe, pe_history=pe_history,
        peg=_decimal(info.get("trailingPegRatio") or info.get("pegRatio")),
        ev_ebitda=_decimal(info.get("enterpriseToEbitda")),
        target_price=_decimal(info.get("targetMeanPrice")),
        revenue_growth_next=_estimate_growth(ticker.revenue_estimate),
        eps_growth_next=_estimate_growth(ticker.earnings_estimate),
        dividend_yield=rate / price if rate and price else None,
        dividends_per_share=dict(sorted(per_year.items())[-6:]),
        revenue_estimate_quarter=_quarter_revenue(ticker.revenue_estimate),
        industry=info.get("industry"), country=info.get("country"),
    )
