"""The whole site with the chat on, for the browser tests (web/e2e): a
throwaway database, a few roles and people, and no request to any other site.

    TEST_ADMIN_DATABASE_URL=... python -m tests.ask_site 8123 [connector]
"""

import signal
import sys
from datetime import timedelta

import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.db import make_engine
from app.main import create_app
from app.services.digest import today_eat
from app.services.email import EmailMessage, Mailer
from app.services.ratelimit import RateLimiter
from tests.conftest import database_urls, make_settings
from tests.factories import make_board_role
from tests.helpers import signup
from tests.test_board import fake_fetcher

ROLES = (
    ("Data Analyst", "https://jobs.acme.example/roles/42"),
    ("Remote Support Agent", "https://jobs.acme.example/roles/43"),
)
# For the evaluation's questions (web/eval/questions.ts): title, company, link,
# location, remote, days until the deadline, status.
EVAL_ROLES = (
    (
        "Backend Engineer",
        "Savanna Pay",
        "https://jobs.savanna.example/7",
        "Nairobi",
        False,
        5,
        "verified",
    ),
    (
        "Junior Python Developer",
        "Mto Labs",
        "https://jobs.mto.example/12",
        None,
        True,
        20,
        "verified",
    ),
    (
        "QA Tester",
        "Kilele Soft",
        "https://jobs.kilele.example/3",
        "Mombasa",
        False,
        3,
        "unverified",
    ),
)

# <handle>@example.com, with tests.helpers.PASSWORD; one per test that writes. Test files run
# side by side, and a test starts by emptying its person's tracker, so no two
# files may share one (web/src/test/e2ePeople.test.ts checks).
PEOPLE = (
    *("asha", "brian", "chebet", "dalmas", "esther", "fatuma", "gakii", "hamisi"),
    *("imani", "juma", "kamau", "lulu", "mumbi", "njeri", "otieno"),
    *("pendo", "rehema", "subira", "tatu", "umi", "wambui", "yusuf", "zawadi"),
    *("amani", "baraka", "dafina", "farida", "jabali", "kendi", "malaika", "neema"),
)


def main(port: int, *, connector: bool = False) -> None:
    # A plain `kill` ends Python before the clean-up below: leave as Ctrl+C does.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    databases = database_urls.__wrapped__()  # type: ignore[attr-defined]
    owner_url, app_url = next(databases)
    try:
        owner = create_engine(owner_url)
        for title, url in ROLES:
            make_board_role(owner, None, title=title, url=url)
        for title, company, url, location, remote, days, status in EVAL_ROLES:
            deadline = today_eat() + timedelta(days=days)
            role = make_board_role(
                owner, None, title=title, url=url, deadline=deadline, status=status
            )
            with owner.begin() as c:
                c.execute(
                    text(
                        "UPDATE board_roles SET company_name=:c, location=:l, remote=:r WHERE id=:i"
                    ),
                    {"c": company, "l": location, "r": remote, "i": role},
                )
        owner.dispose()
        origin = f"http://localhost:{port}"
        settings = make_settings(
            database_url=app_url,
            base_url=origin,
            assistant_enabled=True,
            assistant_tracker_enabled=True,
            connector_enabled=connector,
        )
        app = create_app(settings)
        app.state.sessionmaker = sessionmaker(bind=make_engine(settings), expire_on_commit=False)
        app.state.fetcher = fake_fetcher()
        outbox: list[EmailMessage] = []
        app.state.mailer = Mailer(app.state.sessionmaker, settings, outbox.append)
        with TestClient(app, base_url=origin) as http:
            for handle in PEOPLE:
                signup(http, outbox, handle)
                app.state.limiter = RateLimiter()  # they all come from one address
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        next(databases, None)


if __name__ == "__main__":
    main(int(sys.argv[1]), connector="connector" in sys.argv[2:])
