"""Rules for a date and for a link, the same wherever someone sends one: on
the site's forms, through its API and through the connector's tools."""

import re
from datetime import date
from typing import Annotated

from pydantic import BeforeValidator


def _as_written(value: object) -> object:
    """Only YYYY-MM-DD: a number would be read as seconds since 1970."""
    if type(value) is date:  # already read, by the model this one is filled from
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return value
    raise ValueError("Use a date like 2026-01-31.")


Day = Annotated[date, BeforeValidator(_as_written)]


def in_one_piece(url: str) -> bool:
    """No space, line break or character that can't be seen. Each program that
    opens such a link cuts or mends it in its own way, so what we checked need
    not be what opens."""
    return url.isprintable() and " " not in url


def whole_link(value: str) -> str:
    """Trimmed. What else it must be is up to the form it's on."""
    value = value.strip()
    if not in_one_piece(value):
        raise ValueError("That has a space or a hidden character in it. Paste only the link.")
    return value
