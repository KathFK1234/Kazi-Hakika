"""The coaching rules (rules.md): one source for the MCP prompt and server
instructions, the context pack and the download."""

from functools import lru_cache
from pathlib import Path

RULES_FILE = Path(__file__).with_name("rules.md")


@lru_cache
def coaching_rules() -> str:
    return RULES_FILE.read_text(encoding="utf-8").strip()
