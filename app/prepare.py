"""Get the database ready for the web service: python -m app.prepare

Run by scripts/start-web.sh before the server, as the database owner, on every
start and every wake from sleep, with someone waiting for the page. So the
steps share one process: each used to be its own, and on half a CPU loading
Python and the same libraries again took longer than the work.

1. app.wait_db: wait for a database that is asleep.
2. Migrations, up to the newest.
3. app.app_role: kazi_app's login password.
4. app.admins: admin rights from ADMIN_EMAILS.
5. app.relink: today's list of hiring platforms, for the roles already posted.

The first step to fail stops the start, but for the last, which only logs it.
Without MIGRATIONS_DATABASE_URL only the wait runs. The server is a separate
process that never sees that URL.
"""

import logging
import os
import sys
from pathlib import Path

from app import admins, app_role, relink, wait_db

ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"


def migrate() -> None:
    # Here, not at the top: a start with no owner URL doesn't need it.
    from alembic import command
    from alembic.config import Config

    config = Config(ALEMBIC_INI)
    # Keep this process's logging: alembic.ini's would silence the steps after.
    config.attributes["keep_logging"] = True
    command.upgrade(config, "head")


def main() -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(levelname)s %(message)s")
    if failed := wait_db.main():
        return failed
    if not os.environ.get("MIGRATIONS_DATABASE_URL"):
        return 0
    migrate()
    if failed := app_role.main() or admins.main():
        return failed
    relink.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
