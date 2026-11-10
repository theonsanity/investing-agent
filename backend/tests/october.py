"""The spec's 9 Oct 2026 portfolio (total €77,469), rebuilt from its published figures.

NVDA €7,431 (share + CDR); memory MU 5,510 + SK Hynix 2,160 + SIMO 1,888 + WDC 1,061;
ai_infra ≈ 53% with the semiconductor ETF; China ≈ 9.5%; 53 single stocks.
Stocks without SWS numbers, and fillers named S01…S21, make up the rest.
"""

from datetime import date
from decimal import Decimal

from investing_agent.book import Book, Line, Position, RatingNote, Sws, Trade
from investing_agent.roles import Signal
from investing_agent.inputs import Profile

AS_OF = date(2026, 10, 9)

AI = [("NVDA", "gpu", "US", 7431), ("MU", "memory", "US", 5510),
      ("000660.KS", "memory", "KR", 2160), ("SIMO", "memory", "TW", 1888),
      ("WDC", "memory", "US", 1061), ("TSM", "foundry", "TW", 3000),
      ("AVGO", "asic", "US", 2500), ("MRVL", "asic", "US", 1500), ("AMD", "gpu", "US", 1200),
      ("CLS", "servers", "CA", 1500), ("LRCX", "equipment", "US", 1200),
      ("VRT", "power_cool", "US", 1100), ("ANET", "networking", "US", 1300),
      ("APH", "connectors", "US", 900), ("CIEN", "optical", "US", 1000),
      ("GLW", "optical", "US", 900), ("ADI", "analog", "US", 900),
      ("STRL", "dc_build", "US", 800), ("CRWV", "gpu_cloud", "US", 400),
      ("AL2SI", "servers", "FR", 300)]
CHINA = [("0700.HK", "china_tech", 2200), ("BABA", "china_tech", 1500),
         ("1810.HK", "china_tech", 1000), ("0939.HK", "china_fin", 800),
         ("1211.HK", "china_ev", 700), ("XPEV", "china_ev", 600), ("LI", "china_ev", 560)]
OTHER = [("MELI", "ecommerce", "UY", 600), ("NVO", "pharma", "DK", 900),
         ("RHM", "defense", "DE", 1200), ("CEG", "power", "US", 1000),
         ("ORCL", "ai_cloud", "US", 1500)]
SEMIS_ETF, WORLD_ETF = 4510, 8000
FILLERS = [735] * 20 + [1149]


def position(ticker: str, value: int, etf: bool = False, cost: int | None = None) -> Position:
    return Position(ticker, ticker, etf, (Line(f"ISIN-{ticker}", Decimal(1), Decimal(value)),),
                    Decimal(value if cost is None else cost))


def october(**changes: object) -> Book:
    positions = [position(t, v) for t, _, _, v in AI if t != "NVDA"]
    positions.append(Position("NVDA", "NVIDIA", False,
                              (Line("US67066G1040", Decimal(40), Decimal(150)),
                               Line("CA67080A1093", Decimal(1), Decimal(1431))), Decimal(7431)))
    positions += [position(t, v) for t, _, v in CHINA]
    positions += [position(t, v) for t, _, _, v in OTHER]
    positions += [position(f"S{n:02d}", v) for n, v in enumerate(FILLERS, start=1)]
    positions += [position("SEMI-ETF", SEMIS_ETF, etf=True),
                  position("WORLD-ETF", WORLD_ETF, etf=True)]
    profiles = {t: Profile(theme="ai_infra", sub=sub, country=country,
                           speculative=t in ("CRWV", "AL2SI")) for t, sub, country, _ in AI}
    profiles |= {t: Profile(theme=theme, sub=theme, country="CN") for t, theme, _ in CHINA}
    profiles |= {t: Profile(theme=theme, sub=theme, country=c) for t, theme, c, _ in OTHER}
    profiles |= {f"S{n:02d}": Profile(theme=f"t{n:02d}", sub=f"t{n:02d}", country="US")
                 for n in range(1, len(FILLERS) + 1)}
    profiles["LIN"] = Profile(theme="industrial_gases", sub="industrial_gases", country="US")
    sws = {
        "NVDA": Sws(date(2026, 10, 1), Decimal(25), Decimal("26.7"), Decimal(6)),
        "MELI": Sws(date(2026, 10, 1), Decimal(10), Decimal(25), Decimal(4)),
        "LIN": Sws(date(2026, 10, 1), Decimal(5), Decimal(8), Decimal(3)),
        "NVO": Sws(date(2026, 9, 3), Decimal(30), Decimal(-2), Decimal(5)),
    }
    trades = (
        Trade(date(2026, 3, 2), "MELI", "buy", Decimal(300)),
        Trade(date(2026, 6, 1), "MELI", "buy", Decimal(300)),
        Trade(date(2026, 8, 11), "SMCI", "buy", Decimal(500)),
        Trade(date(2026, 8, 13), "SMCI", "sell", Decimal(520), emptied=True),
        Trade(date(2026, 9, 21), "NVO", "buy", Decimal(300)),
        Trade(date(2026, 9, 22), "LI", "buy", Decimal(200)),
    )
    ratings: dict[str, tuple[RatingNote, ...]] = {
        "NVO": (RatingNote(date(2026, 9, 3), "Sell", "Thesis reversed, negative fwd growth"),),
        "LI": (RatingNote(date(2026, 9, 3), "Sell", ""),),
        "MRVL": (RatingNote(date(2026, 9, 3), "Strong Buy", ""),),
    }
    book = Book(AS_OF, tuple(sorted(positions, key=lambda p: p.ticker)), profiles,
                {"SEMI-ETF": {"ai_infra": Decimal(1)}}, sws, ratings, trades,
                earnings={"MELI": (date(2026, 5, 7), date(2026, 8, 6))},
                roles={"NVDA": "Growth", "MELI": "Growth", "LIN": "Steady", "NVO": "Value",
                       "CRWV": "Speculative", "AL2SI": "Speculative"},
                signals={"MELI": Signal("fair", Decimal(10), False),
                         "LIN": Signal("fair", Decimal(5), False)},
                drawdown=Decimal(-3), priced_at="closing prices of 2026-10-09")
    from dataclasses import replace
    return replace(book, **changes)  # type: ignore[arg-type]
