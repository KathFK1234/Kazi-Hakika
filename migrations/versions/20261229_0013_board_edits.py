"""Who edited a role on the board, and when; when a moderator withdrew one

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-29 12:30:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "kazi_app"
CURRENT_USER_ID = "NULLIF(current_setting('app.user_id', true), '')::uuid"


def upgrade() -> None:
    # Tells a post a moderator took down from one that three reports hid.
    op.add_column(
        "board_roles", sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        "UPDATE board_roles SET withdrawn_at = updated_at "
        "WHERE status = 'hidden' AND report_count < 3"
    )

    # Its own table, not columns on board_roles: everyone can read those rows.
    op.create_table(
        "board_edits",
        sa.Column("board_role_id", sa.Uuid(), nullable=False),
        sa.Column("edited_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["board_role_id"],
            ["board_roles.id"],
            name=op.f("fk_board_edits_board_role_id_board_roles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["edited_by"],
            ["users.id"],
            name=op.f("fk_board_edits_edited_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_board_edits")),
    )
    op.create_index(
        "ix_board_edits_role_created_at", "board_edits", ["board_role_id", "created_at"]
    )
    op.create_index(op.f("ix_board_edits_edited_by"), "board_edits", ["edited_by"])
    op.execute(f"GRANT SELECT, INSERT ON board_edits TO {APP_ROLE}")
    op.execute("ALTER TABLE board_edits ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE board_edits FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY board_edits_read ON board_edits FOR SELECT "
        f"USING (edited_by = {CURRENT_USER_ID} OR kh_is_admin())"
    )
    op.execute(
        "CREATE POLICY board_edits_note ON board_edits FOR INSERT "
        f"WITH CHECK (kh_is_admin() AND edited_by = {CURRENT_USER_ID})"
    )


def downgrade() -> None:
    op.drop_table("board_edits")
    op.drop_column("board_roles", "withdrawn_at")
