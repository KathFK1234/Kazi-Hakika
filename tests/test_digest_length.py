import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.services.digest import MAX_ITEMS, DigestItem, digest_message, today_eat
from app.services.email import EmailMessage
from app.services.email_templates import Brand
from tests.factories import make_application
from tests.helpers import signed_in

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


@pytest.mark.parametrize(("due", "more"), [(MAX_ITEMS, False), (MAX_ITEMS + 1, True)])
def test_the_preview_says_there_is_more_as_the_email_does(
    client: TestClient, outbox: list[EmailMessage], owner_engine: Engine, due: int, more: bool
) -> None:
    me = signed_in(client, outbox, "busy")
    user = uuid.UUID(me.get("/api/auth/me").json()["id"])
    for i in range(due):
        make_application(owner_engine, user, f"Role {i}", today_eat())
    preview = me.get("/api/account/digest-preview").json()
    assert (len(preview["items"]), preview["more"]) == (MAX_ITEMS, more)
