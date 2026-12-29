"""A moderator's confirmation of a role: the reason in public, who only for moderators

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-29 16:30:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "kazi_app"
CURRENT_USER_ID = "NULLIF(current_setting('app.user_id', true), '')::uuid"


def upgrade() -> None:
    op.add_column("board_roles", sa.Column("confirmed_reason", sa.String(length=300), nullable=True))
    op.create_check_constraint(
        op.f("ck_board_roles_confirmed_reason_length"),
        "board_roles",
        "char_length(confirmed_reason) >= 10",
    )
    # Only a moderator confirms, whatever the code does: posters may insert
    # their own rows and the daily job may update any. And a confirmation is of
    # one link and company, as they were looked at: it ends when either changes,
    # and when the role is flagged, whoever or whatever makes the change.
    op.execute(
        """
        CREATE FUNCTION kh_board_confirmation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
        BEGIN
            IF NEW.confirmed_reason IS NOT NULL
               AND (TG_OP = 'INSERT' OR NEW.confirmed_reason IS DISTINCT FROM OLD.confirmed_reason)
               AND NOT kh_is_admin()
            THEN
                RAISE EXCEPTION 'only a moderator confirms a role'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF NEW.status = 'flagged' OR (TG_OP = 'UPDATE' AND
               (NEW.job_url, NEW.company_name) IS DISTINCT FROM (OLD.job_url, OLD.company_name))
            THEN
                NEW.confirmed_reason := NULL;
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute("REVOKE EXECUTE ON FUNCTION kh_board_confirmation() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER board_roles_confirmation BEFORE INSERT OR UPDATE ON board_roles "
        "FOR EACH ROW EXECUTE FUNCTION kh_board_confirmation()"
    )

    # Who and when, apart from board_roles: everyone can read those rows.
    op.create_table(
        "board_confirmations",
        sa.Column("board_role_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=300), nullable=False),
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
            name=op.f("fk_board_confirmations_board_role_id_board_roles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"],
            ["users.id"],
            name=op.f("fk_board_confirmations_confirmed_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_board_confirmations")),
    )
    op.create_index(
        "ix_board_confirmations_role_created_at",
        "board_confirmations",
        ["board_role_id", "created_at"],
    )
    op.create_index(
        op.f("ix_board_confirmations_confirmed_by"), "board_confirmations", ["confirmed_by"]
    )
    op.execute(f"GRANT SELECT, INSERT ON board_confirmations TO {APP_ROLE}")
    op.execute("ALTER TABLE board_confirmations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE board_confirmations FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY board_confirmations_read ON board_confirmations FOR SELECT "
        f"USING (confirmed_by = {CURRENT_USER_ID} OR kh_is_admin())"
    )
    op.execute(
        "CREATE POLICY board_confirmations_note ON board_confirmations FOR INSERT "
        f"WITH CHECK (kh_is_admin() AND confirmed_by = {CURRENT_USER_ID})"
    )


def downgrade() -> None:
    op.drop_table("board_confirmations")
    op.execute("DROP TRIGGER board_roles_confirmation ON board_roles")
    op.execute("DROP FUNCTION kh_board_confirmation()")
    # Without the confirmation, what the checks flagged is off the board again.
    op.execute(
        "UPDATE board_roles SET status = 'flagged', approved_at = NULL "
        "WHERE confirmed_reason IS NOT NULL AND status IN ('verified', 'unverified') "
        """AND checks @> '[{"result": "flag"}]'"""
    )
    op.drop_constraint(op.f("ck_board_roles_confirmed_reason_length"), "board_roles", type_="check")
    op.drop_column("board_roles", "confirmed_reason")
