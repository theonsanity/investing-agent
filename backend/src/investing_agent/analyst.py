"""Layer 3: the AI analyst (Claude on Amazon Bedrock) reads what changed and says whether
it breaks the thesis. It explains and flags; it never overrides the scores, and when it is
unavailable or declines, alerts still go out without it."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol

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


class Analyst(Protocol):
    def explain_move(self, context: MoveContext) -> MoveView | None: ...

    def preview(self, context: PreviewContext) -> PreviewView | None: ...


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


class BedrockAnalyst:
    """Claude Opus 5.5 on Amazon Bedrock (InvokeModel, EU inference profile)."""

    def __init__(self, region: str = "eu-central-1", model: str = MODEL) -> None:
        from anthropic import AnthropicBedrock

        self.client = AnthropicBedrock(aws_region=region)
        self.model = model

    def explain_move(self, context: MoveContext) -> MoveView | None:
        import anthropic

        try:
            response = self.client.messages.parse(
                model=self.model,
                max_tokens=4000,
                system=SYSTEM,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": _move_prompt(context)}],
                output_format=MoveView,
            )
        except anthropic.APIError as error:
            log.warning("analyst unavailable for %s: %s", context.isin, error)
            return None
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            log.warning("analyst gave no view for %s: %s", context.isin, response.stop_reason)
            return None
        view: MoveView = response.parsed_output
        return view

    def preview(self, context: PreviewContext) -> PreviewView | None:
        return self._ask(_preview_prompt(context), PreviewView, context.isin)

    def _ask(self, prompt: str, shape: type[PreviewView], isin: str) -> PreviewView | None:
        import anthropic

        try:
            response = self.client.messages.parse(
                model=self.model, max_tokens=4000, system=SYSTEM,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": prompt}], output_format=shape)
        except anthropic.APIError as error:
            log.warning("analyst unavailable for %s: %s", isin, error)
            return None
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            log.warning("analyst gave no view for %s: %s", isin, response.stop_reason)
            return None
        result: PreviewView = response.parsed_output
        return result
