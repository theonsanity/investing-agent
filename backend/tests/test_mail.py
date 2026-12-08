from investing_agent.mail import Email, text


def test_the_email_links_to_its_screen_when_the_app_address_is_known() -> None:
    email = Email("Portfolio rules: 🔴 1 breach", "R1 NVDA too big", screen="rules")
    assert text(email, "https://example.cloudfront.net/") == (
        "R1 NVDA too big\n\nOpen in the app: https://example.cloudfront.net/#rules")
    assert text(email, None) == "R1 NVDA too big"


def test_a_rule_email_lists_the_options_under_each_finding() -> None:
    from investing_agent.live import email
    from investing_agent.rules import OPTIONS_NOTE, Finding

    found = Finding("R2", "BREACH", "MU", "MU is 11.0% of the portfolio: trim €300 to get back to 8%",
                    options=("Trim MU by about €300 (≈ 3 shares) to get back to 8%",
                             "Or add new money elsewhere"))
    body = email([found], [], None).body
    assert body.splitlines()[:3] == [
        "🔴 R2 Single-name cap: MU is 11.0% of the portfolio: trim €300 to get back to 8%",
        "   → Trim MU by about €300 (≈ 3 shares) to get back to 8%",
        "   → Or add new money elsewhere"]
    assert OPTIONS_NOTE in body


def test_the_html_version_turns_the_text_into_sections_items_and_a_footer() -> None:
    from investing_agent.mail import page

    email = Email("Tomorrow: Fed decision", "MARKET EVENTS\nFed decision, 20:00 Berlin\n"
                  "  EPS expected: 1.42\n  - Rate cut <likely> (Reuters)\n\nHistory, not a forecast.",
                  screen="calendar")
    found = page(email, "https://example.cloudfront.net/")
    assert ">MARKET EVENTS</td>" in found
    assert ">Fed decision, 20:00 Berlin</div>" in found
    assert "EPS expected:</span> 1.42" in found
    assert "<li" in found and "Rate cut &lt;likely&gt; (Reuters)" in found  # escaped
    assert 'href="https://example.cloudfront.net/#calendar"' in found
    assert found.index("Open in the app") < found.index("History, not a forecast.")
    assert "Open in the app" not in page(email, None)


def test_a_status_line_in_capitals_is_an_item_not_a_section_head() -> None:
    from investing_agent.mail import RED, page

    found = page(Email("Rules", "🔴 R7 ASML\n\nFooter."), None)
    assert f"border-left:3px solid {RED}" in found and ">🔴 R7 ASML</div>" in found
