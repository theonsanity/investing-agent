from investing_agent.mail import Email, text


def test_the_email_links_to_its_screen_when_the_app_address_is_known() -> None:
    email = Email("Portfolio rules: 🔴 1 breach", "R1 NVDA too big", screen="rules")
    assert text(email, "https://example.cloudfront.net/") == (
        "R1 NVDA too big\n\nOpen in the app: https://example.cloudfront.net/#rules")
    assert text(email, None) == "R1 NVDA too big"
