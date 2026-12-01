"""The coaching rules (rules.md): one source for the MCP prompt and server
instructions, the context pack and the download."""

from functools import lru_cache
from pathlib import Path

RULES_FILE = Path(__file__).with_name("rules.md")
# Rule 10 is about Dira, so it is told only where Dira exists.
DIRA_RULE = "\n10. "


@lru_cache
def coaching_rules(dira: bool) -> str:
    rules = RULES_FILE.read_text(encoding="utf-8").strip()
    return rules if dira else rules.partition(DIRA_RULE)[0]
