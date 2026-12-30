"""The rule for a date, the same wherever someone sends one: on the site's
forms, through its API and through the connector's tools."""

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
