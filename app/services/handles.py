"""Public handles.

A new account gets a placeholder and its owner chooses a handle only after
confirming the email. Sign-up therefore never says whether a handle is taken,
which together with sign-up's "check your email" answer would have told
anyone whether an email address has an account here."""

import re
import secrets

HANDLE_RE = re.compile(r"^[a-z0-9_-]{3,30}$")
RESERVED_HANDLES = frozenset(
    {"admin", "administrator", "support", "help", "kazi", "kazihakika", "kazi-hakika",
     "deleted-user", "moderator", "staff", "system", "root", "null", "anonymous", "api"}
)  # fmt: skip
_PLACEHOLDER_RE = re.compile(r"^new-[0-9a-f]{10}$")


def new_placeholder() -> str:
    return f"new-{secrets.token_hex(5)}"


def is_placeholder(handle: str) -> bool:
    return _PLACEHOLDER_RE.fullmatch(handle) is not None


def check_handle(value: str) -> str:
    """A handle someone may choose, in the form it is kept (lower case)."""
    value = value.strip().lower()
    if not HANDLE_RE.fullmatch(value):
        raise ValueError("Handle: 3 to 30 letters, numbers, - or _.")
    if value in RESERVED_HANDLES or is_placeholder(value):
        raise ValueError("That handle is reserved. Please pick another.")
    return value


def hello(handle: str) -> str:
    """The first line of an email: never the placeholder."""
    return "Hi," if is_placeholder(handle) else f"Hi {handle},"
