"""Outgoing email. Production sends through Amazon SES; tests record what would be sent.

Every email goes out twice in one message: the plain text the builders write, and an HTML
version made from that text in the app's look (a newspaper page: ink on newsprint, hairline
rules, one orange button). The builders keep a few plain-text habits, and the HTML reads them:

- a line in CAPITALS on its own is a section head (TODAY'S BIG MOVES);
- a line at the left margin starts an item; 🔴 🟡 🟢 ⏳ at its start colour its edge;
- lines indented by two spaces are the item's details, "  - " ones its headlines;
- lines indented "   → " are the options under a rule finding;
- a short one-line paragraph that ends in a full stop is a note; the last one is the footer.
"""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Email:
    subject: str
    body: str
    screen: str = "today"  # the app screen the email's link opens (#rules, #holdings, …)


def text(email: Email, app_url: str | None) -> str:
    """The body as sent: with a one-click link to the screen when the app's address is known."""
    if not app_url:
        return email.body
    return f"{email.body}\n\nOpen in the app: {app_url.rstrip('/')}/#{email.screen}"


# The colours of DESIGN.md (day theme: most mail apps force light backgrounds anyway).
GROUND, INK, GREY, RULE, SHADE = "#eceeec", "#121416", "#474c52", "#c3c7c5", "#e2e5e3"
ORANGE, RED, GREEN, AMBER = "#f08a24", "#b3261e", "#146c2e", "#c99a1c"
SERIF = "'Source Serif 4', 'Iowan Old Style', Georgia, 'Times New Roman', serif"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Helvetica Neue', Arial, sans-serif"

KICKER = {"rules": "Portfolio rules", "today": "Opportunities", "calendar": "Evening briefing",
          "holdings": "Holdings"}
EDGE = {"🔴": RED, "🟡": AMBER, "🟢": GREEN, "⏳": GREY}


def _is_head(line: str) -> bool:
    return (not line.startswith((" ", *EDGE)) and len(line) > 3 and line == line.upper()
            and any(c.isalpha() for c in line) and ":" not in line)


def _label(detail: str) -> str:
    """'EPS expected: 1.20' → the label in semibold, the rest as it is."""
    found = re.match(r"([^:]{2,60}): (.+)", detail)
    if not found:
        return html.escape(detail)
    return (f'<span style="color:{INK};font-weight:600">{html.escape(found[1])}:</span> '
            f"{html.escape(found[2])}")


def _item(lines: list[str]) -> str:
    head, rest = lines[0], lines[1:]
    edge = next((c for mark, c in EDGE.items() if head.startswith(mark)), RULE)
    out = [f'<div style="font-family:{SANS};font-size:15px;line-height:1.4;font-weight:600;'
           f'color:{INK}">{html.escape(head)}</div>']
    bullets = [x[4:] for x in rest if x.startswith("  - ")]
    for x in rest:
        if x.startswith("   → "):
            out.append(f'<div style="font-family:{SANS};font-size:14px;line-height:1.45;'
                       f'color:{INK};padding:3px 0 0 2px"><span style="color:{ORANGE};'
                       f'font-weight:700">→</span>&nbsp; {html.escape(x[5:])}</div>')
        elif not x.startswith("  - "):
            out.append(f'<div style="font-family:{SANS};font-size:14px;line-height:1.45;'
                       f'color:{GREY};padding-top:3px">{_label(x.strip())}</div>')
    if bullets:
        out.append(f'<ul style="margin:6px 0 0;padding-left:18px;font-family:{SANS};'
                   f'font-size:13px;line-height:1.45;color:{GREY}">'
                   + "".join(f'<li style="margin:0 0 2px">{html.escape(b)}</li>' for b in bullets)
                   + "</ul>")
    return (f'<tr><td style="padding:12px 0 12px 12px;border-left:3px solid {edge};'
            f'border-bottom:1px solid {RULE}">{"".join(out)}</td></tr>'
            f'<tr><td style="height:6px;line-height:6px;font-size:0">&nbsp;</td></tr>')


def _section(title: str) -> str:
    return (f'<tr><td style="padding:22px 0 8px;border-bottom:2px solid {INK};font-family:{SANS};'
            f'font-size:11px;font-weight:600;letter-spacing:0.08em;color:{INK}">'
            f"{html.escape(title.upper())}</td></tr>"
            f'<tr><td style="height:8px;line-height:8px;font-size:0">&nbsp;</td></tr>')


def _note(line: str) -> str:
    return (f'<tr><td style="padding:10px 0 4px;font-family:{SANS};font-size:13px;'
            f'line-height:1.45;color:{GREY}">{html.escape(line)}</td></tr>')


def _blocks(body: str) -> list[list[str]]:
    """The body as paragraphs, a section head always on its own."""
    blocks: list[list[str]] = [[]]
    for line in body.split("\n"):
        if not line.strip():
            blocks.append([])
        elif _is_head(line) or line.rstrip(":") == "Cleared":
            blocks += [[line], []]
        else:
            blocks[-1].append(line)
    return [b for b in blocks if b]


def page(email: Email, app_url: str | None) -> str:
    """The HTML version: a masthead, the subject as headline, sections of items, the footer."""
    blocks = _blocks(email.body)
    footer = blocks.pop() if blocks and len(blocks[-1]) == 1 and len(blocks) > 1 else []
    rows: list[str] = []
    for b in blocks:
        if len(b) == 1 and (_is_head(b[0]) or b[0] == "Cleared:"):
            rows.append(_section(b[0].rstrip(":")))
        elif len(b) == 1 and b[0].endswith(".") and not b[0].startswith(tuple(EDGE)):
            rows.append(_note(b[0]))
        else:
            items: list[list[str]] = []
            for line in b:
                if line.startswith(" ") and items:
                    items[-1].append(line)
                else:
                    items.append([line])
            rows += [_item(i) for i in items]
    button = ""
    if app_url:
        link = html.escape(f"{app_url.rstrip('/')}/#{email.screen}", quote=True)
        button = (f'<tr><td style="padding:24px 0 4px"><a href="{link}" style="display:inline-block;'
                  f"background:{ORANGE};color:{INK};font-family:{SANS};font-size:14px;"
                  f'font-weight:600;text-decoration:none;padding:9px 18px;border-radius:3px">'
                  f"Open in the app →</a></td></tr>")
    end = (f'<tr><td style="padding:22px 0 0;border-top:1px solid {RULE};font-family:{SANS};'
           f'font-size:12px;line-height:1.45;color:{GREY}">{html.escape(footer[0])}</td></tr>'
           if footer else "")
    kicker = KICKER.get(email.screen, "")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{html.escape(email.subject)}</title></head>
<body style="margin:0;padding:0;background:{GROUND}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{GROUND}">
<tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:640px">
<tr><td style="padding:0 0 8px;border-bottom:3px double {INK};font-family:{SERIF};font-size:24px;
font-weight:600;letter-spacing:0.08em;font-variant:small-caps;color:{INK}">Investing Agent</td></tr>
<tr><td style="padding:16px 0 0;font-family:{SANS};font-size:11px;font-weight:600;
letter-spacing:0.08em;text-transform:uppercase;color:{ORANGE}">{html.escape(kicker)}</td></tr>
<tr><td style="padding:6px 0 4px;font-family:{SERIF};font-size:28px;line-height:1.15;
font-weight:600;color:{INK}">{html.escape(email.subject)}</td></tr>
{"".join(rows)}{button}{end}
</table></td></tr></table></body></html>"""


class EmailSender(Protocol):
    def send(self, email: Email) -> None: ...


class LogSender:
    """Until SES is set up: write emails to the log instead of sending them."""

    def __init__(self, app_url: str | None = None) -> None:
        self.app_url = app_url

    def send(self, email: Email) -> None:
        log.info("email: %s\n%s", email.subject, text(email, self.app_url))


class SesSender:
    """Amazon SES. In the SES sandbox both addresses must be verified identities."""

    def __init__(self, sender: str, recipient: str, app_url: str | None = None,
                 region: str = "eu-central-1") -> None:
        import boto3  # type: ignore[import-untyped]

        self.client = boto3.client("sesv2", region_name=region)
        self.sender, self.recipient, self.app_url = sender, recipient, app_url

    def send(self, email: Email) -> None:
        self.client.send_email(
            FromEmailAddress=self.sender,
            Destination={"ToAddresses": [self.recipient]},
            Content={"Simple": {"Subject": {"Data": email.subject, "Charset": "UTF-8"},
                                "Body": {"Text": {"Data": text(email, self.app_url), "Charset": "UTF-8"},
                                         "Html": {"Data": page(email, self.app_url),
                                                  "Charset": "UTF-8"}}}},
        )
