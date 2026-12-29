"""Reports about the company behind a board role

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-29 15:30:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "kazi_app"
CURRENT_USER_ID = "NULLIF(current_setting('app.user_id', true), '')::uuid"
# As /privacy says. The daily job sees, and so deletes, only these.
RUN_OUT = "(kh_is_job() AND created_at < now() - interval '180 days')"


def upgrade() -> None:
    op.create_table(
        "company_reports",
        sa.Column("company_key", sa.String(length=200), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("reported_by", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "reason IN ('fee', 'fake', 'expired', 'duplicate', 'other')",
            name=op.f("ck_company_reports_reason_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["reported_by"],
            ["users.id"],
            name=op.f("fk_company_reports_reported_by_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_reports")),
        sa.UniqueConstraint("company_key", "reported_by", name="uq_company_reports_key_reporter"),
    )
    op.create_index(op.f("ix_company_reports_reported_by"), "company_reports", ["reported_by"])

    # As for reports: the reporter and admins only, and never changed.
    op.execute(f"GRANT SELECT, INSERT, DELETE ON company_reports TO {APP_ROLE}")
    op.execute("ALTER TABLE company_reports ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE company_reports FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY company_reports_read ON company_reports FOR SELECT "
        f"USING (reported_by = {CURRENT_USER_ID} OR kh_is_admin() OR {RUN_OUT})"
    )
    op.execute(
        "CREATE POLICY company_reports_file ON company_reports FOR INSERT "
        f"WITH CHECK (reported_by = {CURRENT_USER_ID})"
    )
    op.execute(
        "CREATE POLICY company_reports_clear ON company_reports FOR DELETE "
        f"USING (kh_is_admin() OR {RUN_OUT})"
    )


def downgrade() -> None:
    op.drop_table("company_reports")
