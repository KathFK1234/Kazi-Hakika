"""Run the verification rules with their network lookups, inside the caps.

Used by board posts and the public checker. Outbound lookups are limited to
20 an hour per person (or per IP for the anonymous checker) and 600 an hour
for the whole service; past either cap the checks still run, with the
network facts marked unknown, so nobody is refused a check.
"""

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import NeaAgency
from app.services import lookups
from app.services.lookups import Fetcher
from app.services.ratelimit import Limit, RateLimiter
from app.services.verify import (
    Ad,
    Check,
    Link,
    Lookups,
    Verdict,
    evaluate,
    needs_domain_lookup,
    parse_link,
)
from app.services.verify import verdict as verdict_of

OUTBOUND_PER_ACTOR = Limit("outbound", 20, 3600)
OUTBOUND_ALL = Limit("outbound-all", 600, 3600)
# Words in an uploaded NEA list's status that mean "not licensed", wherever
# they stand: "Not licensed", "Licence expired", "Suspended until 2027".
_UNLICENSED = re.compile(
    r"\b(?:not|no(?!\s*[.:#]|\s*\d)|non|un(?:licen|regist)\w*|revo\w*|suspend\w*|suspension"
    r"|expired|laps\w*"
    r"|de-?regist\w*|de-?list\w*|inactive|invalid|cancel\w*|withdrawn|terminat\w*|blacklist\w*"
    r"|banned|closed|pending|refused|rejected|denied)\b"
)

# Lookups hold a request thread for up to ~10 s. With one worker and ~40
# threads, a burst could stall every other request, so at most this many
# run at once; past it, checks run without lookups (like the hourly cap).
MAX_CONCURRENT_LOOKUPS = 8
_lookup_slots = threading.BoundedSemaphore(MAX_CONCURRENT_LOOKUPS)
# One link-check thread per slot, so a check never waits in a queue.
_link_pool = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_LOOKUPS, thread_name_prefix="linkcheck")


@dataclass(frozen=True)
class CheckRun:
    checks: list[Check]
    verdict: Verdict
    # Why the network lookups were skipped, if they were: this person's hourly
    # cap ("limit"), or too many going on overall ("busy").
    paused: Literal["limit", "busy"] | None

    @property
    def lookups_paused(self) -> bool:
        return self.paused is not None


def is_licensed(status: str) -> bool:
    return _UNLICENSED.search(status.lower()) is None


def nea_keys(db: Session) -> frozenset[str]:
    rows = db.execute(select(NeaAgency.name_key, NeaAgency.licence_status)).all()
    return frozenset(key for key, status in rows if is_licensed(status))


def run_checks(
    db: Session,
    fetcher: Fetcher,
    limiter: RateLimiter,
    actor: str,
    ad: Ad,
    today: date,
    *,
    open_link: bool = True,
) -> CheckRun:
    facts, paused = _facts(db, fetcher, limiter, actor, ad.url, open_link=open_link)
    if not open_link:
        facts = replace(facts, link_held=True)
    keys = nea_keys(db)
    # Read-only from here: give the connection back, so the caller can count
    # or use another session without holding two connections at once.
    db.rollback()
    checks = evaluate(ad, facts, today, keys)
    return CheckRun(checks, verdict_of(c.result for c in checks), paused)


def _facts(
    db: Session,
    fetcher: Fetcher,
    limiter: RateLimiter,
    actor: str,
    url: str | None,
    *,
    open_link: bool = True,
) -> tuple[Lookups, Literal["limit", "busy"] | None]:
    """What the network says about a link, or why it wasn't asked."""
    link = parse_link(url) if url else None
    if link is None or not url:
        return Lookups(), None
    if not _lookup_slots.acquire(blocking=False):
        return Lookups(), "busy"
    try:
        if not limiter.hit(OUTBOUND_PER_ACTOR, actor):
            return Lookups(), "limit"
        if not limiter.hit(OUTBOUND_ALL, "all"):
            return Lookups(), "busy"
        return _look_up(db, fetcher, link, url if open_link else None), None
    finally:
        _lookup_slots.release()


@dataclass(frozen=True)
class Recheck:
    """What an edited post's checks need, asked for before its row is locked."""

    facts: Lookups
    keys: frozenset[str]
    paused: Literal["limit", "busy"] | None


def look_again(
    db: Session, fetcher: Fetcher, limiter: RateLimiter, actor: str, before: Ad, now: Ad
) -> Recheck:
    """Only a new link is looked up: a new company name changes nothing out there."""
    new_link = now.url if now.url != before.url else None
    facts, paused = _facts(db, fetcher, limiter, actor, new_link)
    keys = nea_keys(db)
    db.rollback()
    return Recheck(facts, keys, paused)


def _look_up(db: Session, fetcher: Fetcher, link: Link, url: str | None) -> Lookups:
    # The link check and the RDAP lookup run side by side: one 5 s wait, not two.
    pending = _link_pool.submit(fetcher.link_opens, url) if url else None
    domain = needs_domain_lookup(link)
    registered_on = lookups.domain_facts(db, fetcher, domain) if domain else None
    db.rollback()  # as in domain_facts: no connection held while waiting
    try:
        link_ok = pending.result(timeout=lookups.TIMEOUT_SECONDS + 1) if pending else None
    except FutureTimeout:
        link_ok = None
    return Lookups(registered_on=registered_on, link_ok=link_ok)
