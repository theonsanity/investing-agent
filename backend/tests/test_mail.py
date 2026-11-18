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
