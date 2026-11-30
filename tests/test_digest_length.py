from datetime import date

import pytest

from app.services.digest import MAX_ITEMS, DigestItem, digest_message
from app.services.email_templates import Brand

TODAY = date(2026, 11, 30)


@pytest.mark.parametrize(
    ("found", "subject", "listed", "more"),
    [
        (1, "1 deadline coming up: K", 1, False),
        (MAX_ITEMS, "20 deadlines coming up: K", MAX_ITEMS, False),
        (MAX_ITEMS + 1, "20+ deadlines coming up: K", MAX_ITEMS, True),
    ],
)
def test_a_cut_list_says_there_is_more(found: int, subject: str, listed: int, more: bool) -> None:
    items = [DigestItem(f"Role {i}", "Acme", "saved", TODAY) for i in range(found)]
    message = digest_message(Brand("K", "t", "https://k.example"), "a@b.c", "h", items, TODAY)
    assert message.subject == subject
    assert message.text.count(" at Acme ") == message.html.count("</strong> at Acme ") == listed
    assert ("and more" in message.text) is ("and more" in message.html) is more
