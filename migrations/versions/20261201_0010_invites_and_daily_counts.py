"""Invite codes and daily counts (Phase 4.3 and 4.4)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01 20:30:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "kazi_app"
# The SHA-256 of the code a sign-up presented: that one row can be used before
# anyone is signed in.
PRESENTED_HASH = "NULLIF(current_setting('app.token_hash', true), '')"


def _times() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "invites",
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("max_uses", sa.SmallInteger(), nullable=False),
        sa.Column("used_count", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        *_times(),
        sa.CheckConstraint("max_uses BETWEEN 1 AND 50", name=op.f("ck_invites_max_uses_range")),
        sa.CheckConstraint(
            "used_count BETWEEN 0 AND max_uses", name=op.f("ck_invites_used_count_range")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invites")),
        sa.UniqueConstraint("code_hash", name=op.f("uq_invites_code_hash")),
    )
    op.execute(f"GRANT SELECT, INSERT ON invites TO {APP_ROLE}")
    # How many a code lets in, and which code it is, never change.
    op.execute(f"GRANT UPDATE (used_count, expires_at, updated_at) ON invites TO {APP_ROLE}")
    op.execute("ALTER TABLE invites ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE invites FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY invites_admin ON invites USING (kh_is_admin()) WITH CHECK (kh_is_admin())"
    )
    op.execute(
        f"CREATE POLICY invites_presented ON invites FOR SELECT "
        f"USING (code_hash = {PRESENTED_HASH})"
    )
    op.execute(
        f"CREATE POLICY invites_use ON invites FOR UPDATE "
        f"USING (code_hash = {PRESENTED_HASH}) WITH CHECK (code_hash = {PRESENTED_HASH})"
    )

    # Totals only: nothing here says who, or could.
    op.create_table(
        "daily_counts",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("count", sa.Integer(), server_default="0", nullable=False),
        *_times(),
        sa.CheckConstraint("count >= 0", name=op.f("ck_daily_counts_count_nonnegative")),
        sa.CheckConstraint("name ~ '^[a-z_:]+$'", name=op.f("ck_daily_counts_name_format")),
        sa.PrimaryKeyConstraint("day", "name", name=op.f("pk_daily_counts")),
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON daily_counts TO {APP_ROLE}")


def downgrade() -> None:
    op.drop_table("daily_counts")
    op.drop_table("invites")
