"""Changes made from the chat, so a repeated call changes nothing (Phase 5)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-28 11:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "kazi_app"
CURRENT_USER_ID = "NULLIF(current_setting('app.user_id', true), '')::uuid"
TABLE = "assistant_writes"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("call_hash", sa.String(length=64), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f(f"fk_{TABLE}_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "key_hash", name=op.f(f"pk_{TABLE}")),
    )
    # The row keeps its owner when the application is deleted: only
    # application_id is cleared (Postgres 15+ column list).
    op.execute(
        f"ALTER TABLE {TABLE} ADD CONSTRAINT fk_{TABLE}_application_owner "
        "FOREIGN KEY (application_id, user_id) REFERENCES applications (id, user_id) "
        "ON DELETE SET NULL (application_id)"
    )
    for column in ("application_id", "created_at"):
        op.create_index(op.f(f"ix_{TABLE}_{column}"), TABLE, [column])

    # Of a row already there, only the application it made can be filled in.
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {TABLE} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (application_id) ON {TABLE} TO {APP_ROLE}")
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    mine = f"user_id = {CURRENT_USER_ID}"
    op.execute(f"CREATE POLICY {TABLE}_owner ON {TABLE} USING ({mine}) WITH CHECK ({mine})")
    # The daily job clears old rows, and needs to see them for that.
    op.execute(f"CREATE POLICY {TABLE}_job_read ON {TABLE} FOR SELECT USING (kh_is_job())")
    op.execute(f"CREATE POLICY {TABLE}_job_remove ON {TABLE} FOR DELETE USING (kh_is_job())")


def downgrade() -> None:
    # Policies, indexes and grants go with their table.
    op.drop_table(TABLE)
