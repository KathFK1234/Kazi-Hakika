"""Wait until the database answers: python -m app.wait_db

Postgres on Railway may be asleep (Serverless) when the web service starts:
the first connection wakes it, and it takes a few seconds to accept logins.
app.prepare (scripts/start-web.sh) runs this before the migrations, so a cold database
delays the start instead of failing it. Reads MIGRATIONS_DATABASE_URL (or
DATABASE_URL); never prints either.
"""

import logging
import os
import sys
import time
from collections.abc import Callable

import psycopg

log = logging.getLogger("kazi.wait_db")
WAIT_SECONDS = 90.0
PAUSE_SECONDS = 2.0


def wait_for(
    url: str,
    *,
    seconds: float = WAIT_SECONDS,
    connect: Callable[..., psycopg.Connection] = psycopg.connect,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """True once a connection opens; False if none did within `seconds`."""
    # psycopg wants a libpq URL, without SQLAlchemy's +psycopg driver name.
    plain = url.replace("postgresql+psycopg://", "postgresql://", 1)
    deadline = clock() + seconds
    while True:
        try:
            connect(plain, connect_timeout=5).close()
            return True
        except psycopg.OperationalError:
            if clock() + PAUSE_SECONDS > deadline:
                return False
            sleep(PAUSE_SECONDS)


def main() -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(levelname)s %(message)s")
    url = os.environ.get("MIGRATIONS_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        log.info("wait for database: no URL set, skipped")
        return 0
    started = time.monotonic()
    if not wait_for(url, seconds=WAIT_SECONDS):
        log.error("wait for database: no answer in %d s", WAIT_SECONDS)
        return 1
    log.info("wait for database: answered after %.1f s", time.monotonic() - started)
    return 0


if __name__ == "__main__":
    sys.exit(main())
