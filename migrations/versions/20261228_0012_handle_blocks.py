"""Keep a deleted account's handle from others for 12 months

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-28 12:30:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "kazi_app"
# The code of the handle being chosen or given up: the one row a request sees.
PRESENTED = "code = NULLIF(current_setting('app.handle_code', true), '')"


def upgrade() -> None:
    # Only the trigger below sets it: kazi_app may write listed columns of
    # users, and this isn't one of them.
    op.add_column(
        "users",
        sa.Column("handle_shown", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.execute(
        "UPDATE users SET handle_shown = true WHERE id IN "
        "(SELECT posted_by FROM board_roles WHERE approved_at IS NOT NULL)"
    )
    # Posts are deleted later, by their poster or by age: whether one was ever
    # up has to be kept when it goes up.
    op.execute(
        """
        CREATE FUNCTION kh_handle_shown() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            UPDATE users SET handle_shown = true WHERE id = NEW.posted_by AND NOT handle_shown;
            RETURN NULL;
        END
        $$
        """
    )
    op.execute("REVOKE EXECUTE ON FUNCTION kh_handle_shown() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER board_roles_handle_shown "
        "AFTER INSERT OR UPDATE OF approved_at, status ON board_roles FOR EACH ROW "
        "WHEN (NEW.posted_by IS NOT NULL AND NEW.approved_at IS NOT NULL "
        "AND NEW.status IN ('verified', 'unverified')) EXECUTE FUNCTION kh_handle_shown()"
    )

    op.create_table(
        "handle_blocks",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("until", sa.Date(), nullable=False),
        sa.CheckConstraint("code ~ '^[0-9a-f]{64}$'", name=op.f("ck_handle_blocks_code_format")),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_handle_blocks")),
    )
    op.create_index(op.f("ix_handle_blocks_until"), "handle_blocks", ["until"])
    op.execute(f"GRANT SELECT, INSERT, DELETE ON handle_blocks TO {APP_ROLE}")
    op.execute("ALTER TABLE handle_blocks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE handle_blocks FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY handle_blocks_read ON handle_blocks FOR SELECT "
        f"USING ({PRESENTED} OR kh_is_job())"
    )
    op.execute(
        "CREATE POLICY handle_blocks_add ON handle_blocks FOR INSERT "
        f"WITH CHECK ({PRESENTED} AND until <= current_date + interval '12 months')"
    )
    # Nobody can lift a block early.
    op.execute(
        "CREATE POLICY handle_blocks_remove ON handle_blocks FOR DELETE "
        f"USING (until <= current_date AND ({PRESENTED} OR kh_is_job()))"
    )


def downgrade() -> None:
    op.drop_table("handle_blocks")
    op.execute("DROP TRIGGER board_roles_handle_shown ON board_roles")
    op.execute("DROP FUNCTION kh_handle_shown()")
    op.drop_column("users", "handle_shown")
