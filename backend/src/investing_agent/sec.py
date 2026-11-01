"""SEC EDGAR: the earnings press release that US companies file within minutes of publishing
it (form 8-K, Item 2.02, exhibit 99.1). Foreign issuers file a 6-K, without item codes.
EDGAR asks for a User-Agent with a contact email and at most 10 requests a second."""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime

import requests

from investing_agent.market import Release

log = logging.getLogger(__name__)
TICKERS = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FILING = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/"
EXHIBIT_99 = re.compile(r"(ex|exhibit|dex)[-_]?99", re.IGNORECASE)


class Edgar:
    def __init__(self, contact_email: str) -> None:
        self.headers = {"User-Agent": f"investing-agent {contact_email}"}
        self._ciks: dict[str, int] = {}

    def _get(self, url: str) -> requests.Response | None:
        try:
            response = requests.get(url, headers=self.headers, timeout=30)
        except requests.RequestException as error:
            log.warning("SEC request %s failed: %s", url, error)
            return None
        return response if response.ok else None

    def cik(self, ticker: str) -> int | None:
        if not self._ciks:
            response = self._get(TICKERS)
            if response is None:
                return None
            self._ciks = {row["ticker"]: row["cik_str"] for row in response.json().values()}
        return self._ciks.get(ticker)

    def earnings_release(self, tickers: tuple[str, ...], since: datetime) -> Release | None:
        """The newest earnings filing accepted since `since` (UTC) by the company behind any
        of the US tickers, with its press release as plain text."""
        cik = next((c for c in map(self.cik, tickers) if c is not None), None)
        if cik is None:
            return None
        response = self._get(SUBMISSIONS.format(cik=cik))
        if response is None:
            return None
        recent = response.json()["filings"]["recent"]
        for form, items, accepted, accession, primary in zip(
                recent["form"], recent["items"], recent["acceptanceDateTime"],
                recent["accessionNumber"], recent["primaryDocument"]):
            when = datetime.fromisoformat(accepted.replace("Z", "+00:00")).replace(tzinfo=None)
            if when < since:
                break  # newest first
            if (form == "8-K" and "2.02" in items) or form == "6-K":
                return self._release(cik, accession, primary, form, when)
        return None

    def _release(self, cik: int, accession: str, primary: str, form: str,
                 when: datetime) -> Release | None:
        folder = FILING.format(cik=cik, folder=accession.replace("-", ""))
        index = self._get(folder + "index.json")
        names = [item["name"] for item in index.json()["directory"]["item"]] if index else []
        exhibits = sorted(n for n in names if EXHIBIT_99.search(n) and n.endswith(".htm"))
        document = exhibits[0] if exhibits else primary
        page = self._get(folder + document)
        if page is None:
            return None
        return Release(when, f"SEC {form}", folder + document, text(page.text))


def text(page: str) -> str:
    """HTML to readable plain text: tags dropped, entities decoded, whitespace squeezed."""
    page = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page)
    page = re.sub(r"(?i)<(br|/p|/div|/tr|/h\d|/li)\b[^>]*>", "\n", page)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page))
    lines = (re.sub(r"[ \t\xa0]+", " ", line).strip() for line in page.splitlines())
    return "\n".join(line for line in lines if line)
