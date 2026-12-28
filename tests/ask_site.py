"""The whole site with the chat on, for the browser tests (web/e2e): a
throwaway database, a few roles, and no request to any other site.

    TEST_ADMIN_DATABASE_URL=... python -m tests.ask_site 8123
"""

import sys

import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import make_engine
from app.main import create_app
from tests.conftest import database_urls, make_settings
from tests.factories import make_board_role
from tests.test_board import fake_fetcher

ROLES = (
    ("Data Analyst", "https://jobs.acme.example/roles/42"),
    ("Remote Support Agent", "https://jobs.acme.example/roles/43"),
)


def main(port: int) -> None:
    databases = database_urls.__wrapped__()  # type: ignore[attr-defined]
    owner_url, app_url = next(databases)
    try:
        owner = create_engine(owner_url)
        for title, url in ROLES:
            make_board_role(owner, None, title=title, url=url)
        owner.dispose()
        origin = f"http://localhost:{port}"
        settings = make_settings(database_url=app_url, base_url=origin, assistant_enabled=True)
        app = create_app(settings)
        app.state.sessionmaker = sessionmaker(bind=make_engine(settings), expire_on_commit=False)
        app.state.fetcher = fake_fetcher()
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        next(databases, None)


if __name__ == "__main__":
    main(int(sys.argv[1]))
