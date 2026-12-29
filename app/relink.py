"""Put today's list of hiring platforms to the roles already on the board.

Run by app.prepare on every start, so a platform added to app.services.verify
counts for older roles from the deploy that adds it, without anyone posting
them again. Nothing is looked up and no ad text is needed. It writes only what
changed, so every later start changes nothing. A failure is logged and never
stops the start: the old results are still true to what was known.
"""

import logging
import os

import psycopg
from psycopg.types.json import Jsonb

from app.services.verify import label_for, relink, still_stands

log = logging.getLogger("kazi.relink")
VISIBLE = ("verified", "unverified")


def apply(owner_url: str) -> int:
    """How many roles changed."""
    plain = owner_url.replace("postgresql+psycopg://", "postgresql://", 1)
    changed = 0
    with psycopg.connect(plain) as conn:
        rows = conn.execute(
            "SELECT id, job_url, company_name, status, checks, confirmed_reason IS NOT NULL "
            "FROM board_roles "
            "WHERE archived_at IS NULL"
        ).fetchall()
        for role_id, url, company, status, checks, confirmed in rows:
            fresh = relink(checks, url, company)
            if fresh == checks:
                continue
            # Hidden and flagged roles keep their label, as in the daily job.
            label = label_for(checks, fresh, confirmed) if status in VISIBLE else status
            # Only if nobody changed the role in between; the next start sees to it.
            changed += conn.execute(
                "UPDATE board_roles SET checks = %s, status = %s, updated_at = now(), "
                "confirmed_reason = CASE WHEN %s THEN confirmed_reason END "
                "WHERE id = %s AND checks = %s AND status = %s AND job_url = %s "
                "AND company_name = %s",
                (
                    Jsonb(fresh),
                    label,
                    still_stands(checks, fresh),
                    role_id,
                    Jsonb(checks),
                    status,
                    url,
                    company,
                ),
            ).rowcount
    return changed


def main() -> None:
    owner_url = os.environ.get("MIGRATIONS_DATABASE_URL")
    if not owner_url:
        return
    try:
        changed = apply(owner_url)
    except psycopg.Error as exc:
        log.warning("relink: database error (SQLSTATE %s), roles left as they were", exc.sqlstate)
        return
    except Exception as exc:
        # One odd row must not keep the whole site from starting.
        log.warning("relink: %s, roles left as they were", type(exc).__name__)
        return
    log.info("relink: %d roles changed", changed)
