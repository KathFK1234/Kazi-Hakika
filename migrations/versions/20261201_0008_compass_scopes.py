"""Two more permissions for connected apps: compass:read and compass:write (3b.10)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-01 10:00:00

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAME = "ck_oauth_grants_scopes_valid"
OLD = "'tracker:read', 'tracker:write', 'board:write'"
COMPASS = "'compass:read', 'compass:write'"


def _check(scopes: str) -> None:
    op.drop_constraint(op.f(NAME), "oauth_grants", type_="check")
    op.create_check_constraint(
        op.f(NAME),
        "oauth_grants",
        f"cardinality(scopes) >= 1 AND scopes <@ ARRAY[{scopes}]::varchar[]",
    )


def upgrade() -> None:
    _check(f"{OLD}, {COMPASS}")


def downgrade() -> None:
    # The old schema can't hold these: whoever allowed them connects again.
    for table in ("oauth_codes", "oauth_grants"):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DELETE FROM {table} WHERE scopes && ARRAY[{COMPASS}]::varchar[]")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    _check(OLD)
