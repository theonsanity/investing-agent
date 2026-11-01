"""Layer 3: the AI analyst (Claude on Amazon Bedrock) reads what changed and says whether
it breaks the thesis. It explains and flags; it never overrides the scores, and when it is
unavailable or declines, alerts still go out without it."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel, Field

from investing_agent.market import NewsItem

log = logging.getLogger(__name__)

# Claude Opus 5.5 through the EU inference profile: requests stay in EU regions.
# (The Messages-API Bedrock endpoint did not serve this account in eu-central-1.)
MODEL = "eu.anthropic.claude-opus-5-5"


@dataclass(frozen=True)
class MoveContext:
    name: str
    isin: str
    move: Decimal  # % since the reference
    reference: str  # "from your buy price" | "since the previous close"
    price: Decimal
    shares: Decimal
    score: str  # e.g. "24/30, passes the quality gate, downtrend"
    headlines: list[NewsItem] = field(default_factory=list)


class MoveView(BaseModel):
    why: str = Field(description="Why the stock moved, in one or two sentences, from the headlines; "
                                 "say plainly if the headlines don't explain it.")
    thesis: Literal["intact", "weakened", "broken", "unclear"]
    action: Literal["hold", "add", "trim", "sell"]
    reason: str = Field(description="One sentence: why that action.")
    risk: str = Field(description="One sentence: what would prove this view wrong.")


@dataclass(frozen=True)
class PreviewContext:
    name: str
    isin: str
    when: datetime  # local (CET) time of the report
    expectations: str  # e.g. "EPS 1.80, revenue 96.6 bn"
    last_quarter: str  # e.g. "EPS 1.50 vs 1.60 expected (miss)"
    score: str
    headlines: list[NewsItem] = field(default_factory=list)


class PreviewView(BaseModel):
    watch: list[str] = Field(max_length=3, description="The 2-3 numbers or statements in this "
                             "report that matter most for the investment thesis, each one short.")


@dataclass(frozen=True)
class ResultsContext:
    name: str
    isin: str
    expected: str  # e.g. "EPS 4.72, revenue 96.6 bn"
    reported: str  # e.g. "EPS 4.89 vs 4.72 expected (beat)", or "not in the data yet"
    release: str  # press release text (trimmed), or "" when only numbers are known
    score: str
    headlines: list[NewsItem] = field(default_factory=list)


class ResultsView(BaseModel):
    summary: str = Field(description="Two or three sentences: what happened in the quarter.")
    revenue: Literal["beat", "miss", "in line", "unknown"]
    guidance: Literal["raised", "maintained", "cut", "not given"]
    miss: Literal["no miss", "temporary", "guidance cut", "thesis-breaking"] = Field(
        description="If results or guidance disappointed: temporary (one-off, timing, currency), "
                    "a guidance cut, or thesis-breaking; otherwise 'no miss'.")
    thesis: Literal["intact", "weakened", "broken", "unclear"]
    action: Literal["hold", "add", "trim", "sell"]
    reason: str = Field(description="One sentence: why that action.")
    risk: str = Field(description="One sentence: what would prove this view wrong.")


class WeeklyView(BaseModel):
    summary: str = Field(description="Two or three sentences: the week's big picture for this "
                                     "portfolio, in plain words.")
    focus: list[str] = Field(max_length=3, description="Up to three things worth a look this "
                                                       "weekend, most important first.")


class Analyst(Protocol):
    def explain_move(self, context: MoveContext) -> MoveView | None: ...

    def preview(self, context: PreviewContext) -> PreviewView | None: ...

    def results(self, context: ResultsContext) -> ResultsView | None: ...

    def weekly(self, briefing: str) -> WeeklyView | None: ...


SYSTEM = """You are a careful equity analyst writing for one private investor in Germany who \
makes every decision himself; you never trade. Be concrete and brief. Base explanations on the \
headlines provided; if they don't explain a move, say so instead of guessing. A big price move \
alone is not a reason to sell a fundamentally strong company; weigh the score and the news. \
Default to "hold" unless the evidence points clearly elsewhere."""


def _move_prompt(c: MoveContext) -> str:
    news = "\n".join(f"- {n.published:%Y-%m-%d %H:%M} {n.publisher}: {n.title}. {n.summary}"
                     for n in c.headlines[:12]) or "- (no recent headlines found)"
    return (f"{c.name} ({c.isin}) moved {c.move:+.1f}% {c.reference}; it closed at "
            f"{c.price:.2f} EUR. The investor holds {c.shares:f} shares.\n"
            f"Fundamentals and trend: {c.score}.\nRecent headlines:\n{news}\n\n"
            "Explain the move and suggest what to consider.")


def _preview_prompt(c: PreviewContext) -> str:
    news = "\n".join(f"- {n.published:%Y-%m-%d} {n.publisher}: {n.title}" for n in c.headlines[:10]) \
        or "- (no recent headlines found)"
    return (f"{c.name} ({c.isin}) reports earnings on {c.when:%a %d %b %Y}. Analysts expect "
            f"{c.expectations}. Last quarter: {c.last_quarter}. Fundamentals and trend: {c.score}.\n"
            f"Recent headlines:\n{news}\n\nWhat should the investor watch in this report?")


def _results_prompt(c: ResultsContext) -> str:
    news = "\n".join(f"- {n.published:%Y-%m-%d %H:%M} {n.publisher}: {n.title}"
                     for n in c.headlines[:10]) or "- (no recent headlines found)"
    release = (f"Press release:\n<release>\n{c.release}\n</release>" if c.release
               else "The press release isn't available; judge from the numbers and headlines.")
    return (f"{c.name} ({c.isin}) just reported quarterly results. Analysts expected "
            f"{c.expected}. Reported per the data source: {c.reported}. "
            f"Fundamentals and trend before the report: {c.score}.\n{release}\n"
            f"Recent headlines:\n{news}\n\nReview the quarter for the investor.")


View = TypeVar("View", MoveView, PreviewView, ResultsView, WeeklyView)


class BedrockAnalyst:
    """Claude Opus 5.5 on Amazon Bedrock (InvokeModel, EU inference profile)."""

    def __init__(self, region: str = "eu-central-1", model: str = MODEL) -> None:
        from anthropic import AnthropicBedrock

        self.client = AnthropicBedrock(aws_region=region)
        self.model = model

    def explain_move(self, context: MoveContext) -> MoveView | None:
        return self._ask(_move_prompt(context), MoveView, context.isin)

    def preview(self, context: PreviewContext) -> PreviewView | None:
        return self._ask(_preview_prompt(context), PreviewView, context.isin)

    def results(self, context: ResultsContext) -> ResultsView | None:
        # The one that matters most: a decision may follow, so think a little more.
        return self._ask(_results_prompt(context), ResultsView, context.isin, effort="medium")

    def weekly(self, briefing: str) -> WeeklyView | None:
        return self._ask("This week's briefing for the investor's portfolio:\n\n"
                         f"{briefing}\n\nSummarise the week and say what deserves a look.",
                         WeeklyView, "the weekly briefing")

    def _ask(self, prompt: str, shape: type[View], isin: str,
             effort: Literal["low", "medium"] = "low") -> View | None:
        import anthropic

        try:
            response = self.client.messages.parse(
                model=self.model, max_tokens=8000, system=SYSTEM,
                output_config={"effort": effort},
                messages=[{"role": "user", "content": prompt}], output_format=shape)
        except anthropic.APIError as error:
            log.warning("analyst unavailable for %s: %s", isin, error)
            return None
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            log.warning("analyst gave no view for %s: %s", isin, response.stop_reason)
            return None
        result: View = response.parsed_output
        return result
